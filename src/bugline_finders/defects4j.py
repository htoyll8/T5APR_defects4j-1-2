"""Finding the buggy lines in Defects4J dataset by comparing buggy and correct versions"""

import os
import csv
import contextlib
import difflib
import json
import re
import shlex
import shutil
import subprocess
import threading
from dataclasses import asdict, dataclass
from subprocess import TimeoutExpired, CalledProcessError
from pathlib import Path
from typing import Iterable

import joblib
import pygments
from joblib import Parallel, delayed
from pygments.lexers import JavaLexer
from pygments.token import Comment, String
from tqdm import tqdm
from tree_sitter import Language, Parser
from unidiff import PatchSet

from ..configs import (
    d4j_bin,
    d4j_gen_dir,
    d4j_tmp_dir,
    d4j_version,
    tree_sitter_lib,
)

Language.build_library(
    str(tree_sitter_lib / "build/my-languages.so"),
    [
        str(tree_sitter_lib / "vendor/tree-sitter-python"),
        str(tree_sitter_lib / "vendor/tree-sitter-java"),
        str(tree_sitter_lib / "vendor/tree-sitter-javascript"),
        str(tree_sitter_lib / "vendor/tree-sitter-c"),
    ],
)

JAVA_LANGUAGE = Language(str(tree_sitter_lib / "build/my-languages.so"), "java")
parser = Parser()
parser.set_language(JAVA_LANGUAGE)
query = JAVA_LANGUAGE.query(
    """(method_declaration) @method-dec
    """
)

java_lexer = JavaLexer(stripnl=False)

# Resolve Defects4J home directory
if "DEFECTS4J_HOME" in os.environ:
    D4J_HOME = Path(os.environ["DEFECTS4J_HOME"])
else:
    d4j_bin = shutil.which("defects4j")
    if not d4j_bin:
        raise RuntimeError("Defects4J not found. Set DEFECTS4J_HOME or add defects4j to PATH.")
    # defects4j is at <D4J_HOME>/framework/bin/defects4j
    D4J_HOME = Path(d4j_bin).resolve().parents[2]

D4J_HOME = D4J_HOME.resolve()
D4J_SCRIPT = (D4J_HOME / "framework" / "bin" / "defects4j").resolve()

if not D4J_SCRIPT.exists():
    raise FileNotFoundError(f"defects4j script not found at {D4J_SCRIPT}")


@dataclass
class DiffHunk:
    """Class to keep hunk data"""

    source_path: str
    removed_lines: str
    added_lines: str
    removed_line_numbers_range: tuple[int, int]
    added_line_numbers_range: tuple[int, int]
    source_context: str = ""


@contextlib.contextmanager
def tqdm_joblib(tqdm_object):
    """Context manager to patch joblib to report into tqdm progress bar given as argument"""

    def tqdm_print_progress(self):
        if self.n_completed_tasks > tqdm_object.n:
            n_completed = self.n_completed_tasks - tqdm_object.n
            tqdm_object.update(n=n_completed)

    original_print_progress = joblib.parallel.Parallel.print_progress
    joblib.parallel.Parallel.print_progress = tqdm_print_progress

    try:
        yield tqdm_object
    finally:
        joblib.parallel.Parallel.print_progress = original_print_progress
        tqdm_object.close()


def check_java_version():
    try:
        java_version_string = subprocess.run(
            ["java", "-version"], capture_output=True, text=True, check=True
        ).stderr
    except subprocess.CalledProcessError as e:
        print("Can't find `java`")
        raise e

    pattern = r'"(\d+\.\d+).*"'
    java_version = re.search(pattern, java_version_string).groups()[0]

    # if d4j_version == "1.4":
    if d4j_version in {"1.2", "1.4"}:
        assert java_version == "1.7", "Wrong Java version, needs Java 7"
    elif d4j_version == "2.0":
        assert java_version == "1.8", "Wrong Java version, needs Java 8"


def get_context(file_path: Path, line_number: int) -> str:
    with open(file_path, "rb") as file:
        content = file.read()

    tree = parser.parse(content)

    captures = query.captures(tree.root_node)

    for capture, _ in captures:
        # start_point and end_point are zero-based
        if capture.start_point[0] <= (line_number - 1) <= capture.end_point[0]:
            context = capture.text.decode()
            # splitlines and join are to handle Python's universal newlines
            # conversion on Windows to avoid getting \r\r\n
            return "\n".join(context.splitlines())
    else:
        return ""


def remove_comments(code: str) -> str:
    """Remove comments and keep the line numbers intact
    so we can replace patched lines in the original file.
    """

    lexed_code = pygments.lex(code, java_lexer)

    comment_stripped_code = []
    for ttype, tvalue in lexed_code:
        if ttype in Comment or ttype in String.Doc:
            # -1 is because there is a newline at the end of comment tokens
            comment_stripped_code.append("\n" * (len(tvalue.splitlines()) - 1))
        else:
            comment_stripped_code.append(tvalue)

    return "".join(comment_stripped_code)


# def get_diff_lines(
#     pid: int, fromfile: Path, tofile: Path, context_size: int = 0
# ) -> Iterable[str]:
#     with (
#         open(fromfile, encoding="cp1256") as source_file,
#         open(tofile, encoding="cp1256") as target_file,
#     ):
#         source = remove_comments(source_file.read())
#         target = remove_comments(target_file.read())

#     diff_lines = difflib.unified_diff(
#         source.splitlines(keepends=True),
#         target.splitlines(keepends=True),
#         fromfile=str(fromfile.relative_to(d4j_tmp_dir / f"{pid}/buggy")),
#         tofile=str(tofile.relative_to(d4j_tmp_dir / f"{pid}/fixed")),
#         n=context_size,
#     )

#     return diff_lines


def get_diff_lines(
    fromfile: Path,
    tofile: Path,
    *,
    buggy_root: Path,
    fixed_root: Path,
    context_size: int = 0,
) -> Iterable[str]:
    with (
        open(fromfile, encoding="utf-8", errors="replace") as source_file,
        open(tofile, encoding="utf-8", errors="replace") as target_file,
    ):
        source = remove_comments(source_file.read())
        target = remove_comments(target_file.read())

    diff_lines = difflib.unified_diff(
        source.splitlines(keepends=True),
        target.splitlines(keepends=True),
        fromfile=str(fromfile.relative_to(buggy_root)),
        tofile=str(tofile.relative_to(fixed_root)),
        n=context_size,
    )
    return diff_lines


def process_hunks(diff_lines: Iterable[str]) -> list[DiffHunk]:
    patch_set = PatchSet(diff_lines)

    # My diffs should only contain one file since I process each file separately
    assert len(patch_set) == 1
    patched_file = patch_set[0]

    diff_hunks = []

    for hunk in patched_file:
        hunk_source = "".join(x[1:] for x in hunk.source)
        hunk_target = "".join(x[1:] for x in hunk.target)

        # Ignore hunks where both source and target are empty
        if not (hunk_source.strip() or hunk_target.strip()):
            continue

        # Ignore if hunks only differ in trailing whitespaces
        if hunk_source.strip() == hunk_target.strip():
            continue

        diff_hunk = DiffHunk(
            patched_file.source_file,
            hunk_source,
            hunk_target,
            (hunk.source_start, hunk.source_length),
            (hunk.target_start, hunk.target_length),
        )
        diff_hunks.append(diff_hunk)

    return diff_hunks


def generate_data(bug_hunks: dict[str, list[DiffHunk]]) -> None:
    """Generates input data for model evaluation"""

    def prepare(hunk: str) -> str:
        lines_concat = " ".join([line.strip() for line in hunk.splitlines()])
        return lines_concat.strip()

    d4j_gen_dir.mkdir(parents=True, exist_ok=True)
    with (
        open(d4j_gen_dir / "Defects4J.jsonl", "w") as file,
        open(d4j_gen_dir / "rem.txt", "w") as remfile,
        open(d4j_gen_dir / "add.txt", "w") as addfile,
        open(d4j_gen_dir / "context.txt", "w") as ctxfile,
    ):
        for program, hunks in bug_hunks.items():
            file.write(json.dumps({program: [asdict(h) for h in hunks]}) + "\n")
            remfile.writelines(prepare(h.removed_lines) + "\n" for h in hunks)
            addfile.writelines(prepare(h.added_lines) + "\n" for h in hunks)
            ctxfile.writelines(prepare(h.source_context) + "\n" for h in hunks)


def get_file_path(dir_path: Path, class_name: str) -> Path:
    return dir_path / f"{class_name.replace('.', '/')}.java"


def run_d4j_cmd(cmd: str, *, timeout_sec: int = 600) -> str:
    args = ["perl", str(D4J_SCRIPT)] + cmd.split()
    try:
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout_sec,
        )
        return res.stdout.strip()
    except subprocess.TimeoutExpired as e:
        print(f"[TIMEOUT {timeout_sec}s] {' '.join(args)}: {e}")
        raise
    except subprocess.CalledProcessError as e:
        print(f"[FAIL] {' '.join(args)}")
        print("stdout:\n", e.stdout)
        print("stderr:\n", e.stderr)
        raise


def run_project_query(project_id: str, fields: str) -> str:
    cmd = f"query -p {project_id} -q {fields}"
    return run_d4j_cmd(cmd)


def checkout_source(
    project_id: str, bug_id: str, buggy: bool, checkout_dir: Path
) -> None:
    if checkout_dir.exists():
        shutil.rmtree(checkout_dir)
    checkout_dir.mkdir(parents=True, exist_ok=True)

    cmd = (
        f"checkout -p {project_id} -v {bug_id}{'b' if buggy else 'f'} -w {checkout_dir}"
    )
    # run_d4j_cmd(cmd)
    print(f"[{project_id}-{bug_id}{'b' if buggy else 'f'}] checkout -> {checkout_dir}", flush=True)
    run_d4j_cmd(cmd, timeout_sec=60)
    print(f"[{project_id}-{bug_id}{'b' if buggy else 'f'}] checkout done", flush=True)


def worker_func(project_id: str, bug_id: str) -> tuple[str, list[DiffHunk]]:
    """Worker function to process each project bugs"""

    pid = threading.get_ident()

    # buggy_checkout_dir = d4j_tmp_dir / f"{pid}/buggy"
    # fixed_checkout_dir = d4j_tmp_dir / f"{pid}/fixed"

    buggy_checkout_dir = d4j_tmp_dir / f"{project_id}_{bug_id}_buggy"
    fixed_checkout_dir = d4j_tmp_dir / f"{project_id}_{bug_id}_fixed"

    # Checkout buggy and fixed versions of the source code
    try:
        checkout_source(project_id, bug_id, True, buggy_checkout_dir)
        checkout_source(project_id, bug_id, False, fixed_checkout_dir)
    except (TimeoutExpired, CalledProcessError) as e:
        print(f"[SKIP] {project_id}-{bug_id}: checkout failed: {type(e).__name__}", flush=True)
        # cleanup partial checkouts to avoid poisoning future runs
        shutil.rmtree(buggy_checkout_dir, ignore_errors=True)
        shutil.rmtree(fixed_checkout_dir, ignore_errors=True)
        return bug_id, []

    source_dir_name = run_d4j_cmd(f"export -p dir.src.classes -w {buggy_checkout_dir}")
    modified_classes: list[str] = run_d4j_cmd(
        f"export -p classes.modified -w {buggy_checkout_dir}"
    ).splitlines()

    hunks: list[DiffHunk] = []

    for modified_class in modified_classes:
        buggy_file_path = get_file_path(
            buggy_checkout_dir / source_dir_name, modified_class
        )
        fixed_file_path = get_file_path(
            fixed_checkout_dir / source_dir_name, modified_class
        )

        # if source or target doesn't exist, patch needs creation or deletion of a file
        if buggy_file_path.exists() and fixed_file_path.exists():
            # diff_lines = list(get_diff_lines(pid, buggy_file_path, fixed_file_path))
            diff_lines = list(
                get_diff_lines(
                    buggy_file_path,
                    fixed_file_path,
                    buggy_root=buggy_checkout_dir,
                    fixed_root=fixed_checkout_dir,
                )
            )
            file_hunks = process_hunks(diff_lines)

            for hunk in file_hunks:
                line_number = hunk.removed_line_numbers_range[0]
                hunk.source_context = get_context(buggy_file_path, line_number)

            hunks += file_hunks

    return bug_id, hunks


def list_projects_and_bugs_d4j12(d4j_home: str) -> dict[str, list[str]]:
    projects_dir = Path(d4j_home) / "framework" / "projects"
    if not projects_dir.exists():
        raise FileNotFoundError(f"Could not find projects dir: {projects_dir}")

    projects: dict[str, list[str]] = {}

    for proj_dir in projects_dir.iterdir():
        if not proj_dir.is_dir():
            continue

        pid = proj_dir.name

        commit_db = proj_dir / "commit-db"
        if not commit_db.exists():
            # some non-project dirs exist; just skip
            continue

        bug_ids: list[str] = []
        with commit_db.open(newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                if not row:
                    continue
                first = row[0].strip()
                if first.isdigit():
                    bug_ids.append(first)

        # keep deterministic order + remove duplicates if any
        bug_ids = sorted(set(bug_ids), key=lambda x: int(x))

        if bug_ids:
            projects[pid] = bug_ids

    return projects


def main():
    check_java_version()

    n_jobs = 1
    bug_hunks: dict[str, list[DiffHunk]] = {}

    projects: dict[str, list[str]] = {}
    if d4j_version == "2.0":
        projects = {
            pid: run_d4j_cmd(f"bids -p {pid}").splitlines()
            for pid in run_d4j_cmd("pids").splitlines()
        }
    elif d4j_version == "1.2":
        projects = list_projects_and_bugs_d4j12(D4J_HOME)
        print(f"Projects: {projects}")

        # all_projects = list_projects_and_bugs_d4j12(D4J_HOME)

        # # DEBUG: only run Chart
        # projects = {
        #     # "Chart": all_projects["Chart"],
        #     "Time": all_projects["Time"]
        # }

        # print(f"Projects (debug): {projects}")
    else:
        projects = {
            "Closure": ["63", "93"],
            "Lang": ["2"],
            "Time": ["21"],
        }

    for project_id, bug_ids in projects.items():
        print(project_id)

        with tqdm_joblib(tqdm(total=len(bug_ids))):
            result = Parallel(n_jobs=n_jobs, backend="threading")(
                delayed(worker_func)(project_id, bug_id) for bug_id in bug_ids
            )

        for bug_id, hunks in result:
            bug_hunks[f"{project_id} {bug_id}"] = hunks

    generate_data(bug_hunks)

    print("Generating done! Cleaning temp...")
    # only delete directories in the form of `<int>/[buggy|fixed]`
    for directory in d4j_tmp_dir.iterdir():
        if directory.name.isdecimal():
            shutil.rmtree(directory)


if __name__ == "__main__":
    main()
