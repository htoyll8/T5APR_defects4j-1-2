# #!/usr/bin/env python3
# import re
# import json
# import argparse
# from pathlib import Path
# from typing import Any, Dict, List, Optional


# def _safe_get_list(obj: Dict[str, Any], key: str) -> List[Any]:
#     v = obj.get(key, [])
#     return v if isinstance(v, list) else []


# def safe_pct(num: int, denom: int) -> float:
#     return 0.0 if denom == 0 else 100.0 * num / denom


# def normalize_code(s: Optional[str]) -> Optional[str]:
#     if s is None:
#         return None
#     # Remove leading/trailing whitespace
#     s = s.strip()
#     # Normalize internal whitespace
#     s = re.sub(r"\s+", " ", s)
#     # Normalize trailing semicolon
#     if s.endswith(";"):
#         s = s[:-1].strip()
#     return s


# def extract_one_record(rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
#     patches = _safe_get_list(rec, "patches")
#     scores = _safe_get_list(rec, "scores")

#     if not patches or not scores:
#         return None

#     m = min(len(patches), len(scores))
#     patches = patches[:m]
#     scores = scores[:m]

#     plausible_indices = [i for i, s in enumerate(scores) if s == 1]
#     plausible_patches = [patches[i] for i in plausible_indices]

#     expected_fix = rec.get("expected_fix") or ""
#     norm_expected = normalize_code(expected_fix)

#     identical_indices = []
#     identical_patches = []

#     for i in plausible_indices:
#         if normalize_code(patches[i]) == norm_expected:
#             identical_indices.append(i)
#             identical_patches.append(patches[i])

#     percent_correct = safe_pct(len(identical_indices), len(plausible_indices))

#     out: Dict[str, Any] = {
#         "bug_id": rec.get("bug_id"),
#         "source_path": rec.get("source_path"),
#         "line_no": rec.get("line_no"),
#         "expected_fix": expected_fix,
#         "num_samples": m,
#         "num_plausible": len(plausible_indices),
#         "num_identical": len(identical_indices),
#         "percent_correct": percent_correct,
#         "plausible_indices": plausible_indices,
#         "plausible_patches": plausible_patches,
#         "identical_indices": identical_indices,
#         "identical_patches": identical_patches,
#     }

#     for k in ["buggy_line", "context_type", "model_name"]:
#         if k in rec:
#             out[k] = rec.get(k)

#     return out


# def main() -> None:
#     parser = argparse.ArgumentParser()
#     parser.add_argument(
#         "--in_path",
#         type=str,
#         required=True,
#         help="Input results JSONL (e.g., results/defects4J_results_....jsonl)",
#     )
#     parser.add_argument(
#         "--out_path",
#         type=str,
#         default=None,
#         help="Output JSONL path. Default: <in_path>.plausible.jsonl",
#     )
#     parser.add_argument(
#         "--keep_zero_plausible",
#         action="store_true",
#         help="If set, keep bugs even if num_plausible == 0 (still writes expected_fix).",
#     )
#     args = parser.parse_args()

#     in_path = Path(args.in_path)
#     if args.out_path is None:
#         out_path = in_path.with_suffix(in_path.suffix + ".plausible.jsonl")
#     else:
#         out_path = Path(args.out_path)

#     out_path.parent.mkdir(parents=True, exist_ok=True)

#     n_in = 0
#     n_out = 0
#     n_skipped = 0

#     with in_path.open("r", encoding="utf-8") as f_in, out_path.open("w", encoding="utf-8") as f_out:
#         for line in f_in:
#             line = line.strip()
#             if not line:
#                 continue
#             n_in += 1

#             try:
#                 rec = json.loads(line)
#             except json.JSONDecodeError:
#                 n_skipped += 1
#                 continue

#             extracted = extract_one_record(rec)
#             if extracted is None:
#                 n_skipped += 1
#                 continue

#             if (not args.keep_zero_plausible) and extracted["num_plausible"] == 0:
#                 continue

#             f_out.write(json.dumps(extracted, ensure_ascii=False) + "\n")
#             n_out += 1

#     print(f"Read: {n_in} lines")
#     print(f"Wrote: {n_out} lines -> {out_path}")
#     print(f"Skipped (bad/empty): {n_skipped}")


# if __name__ == "__main__":
#     main()


#!/usr/bin/env python3
import re
import json
import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional


def _safe_get_list(obj: Dict[str, Any], key: str) -> List[Any]:
    v = obj.get(key, [])
    return v if isinstance(v, list) else []


def safe_pct(num: int, denom: int) -> float:
    return 0.0 if denom == 0 else 100.0 * num / denom


def normalize_code(s: Optional[str]) -> Optional[str]:
    if s is None:
        return None
    # Remove leading/trailing whitespace
    s = s.strip()
    # Normalize internal whitespace
    s = re.sub(r"\s+", " ", s)
    # Normalize trailing semicolon
    if s.endswith(";"):
        s = s[:-1].strip()
    return s


def extract_one_record(rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    patches = _safe_get_list(rec, "patches")
    scores = _safe_get_list(rec, "scores")

    if not patches or not scores:
        return None

    m = min(len(patches), len(scores))
    patches = patches[:m]
    scores = scores[:m]

    plausible_indices = [i for i, s in enumerate(scores) if s == 1]
    plausible_patches = [patches[i] for i in plausible_indices]

    expected_fix = rec.get("expected_fix") or ""
    norm_expected = normalize_code(expected_fix)

    identical_indices: List[int] = []
    identical_patches: List[str] = []

    for i in plausible_indices:
        if normalize_code(patches[i]) == norm_expected:
            identical_indices.append(i)
            identical_patches.append(patches[i])

    percent_correct = safe_pct(len(identical_indices), len(plausible_indices))

    out: Dict[str, Any] = {
        "bug_id": rec.get("bug_id"),
        "source_path": rec.get("source_path"),
        "line_no": rec.get("line_no"),
        "expected_fix": expected_fix,
        "num_samples": m,
        "num_plausible": len(plausible_indices),
        "num_identical": len(identical_indices),
        "percent_correct": percent_correct,
        "plausible_indices": plausible_indices,
        "plausible_patches": plausible_patches,
        "identical_indices": identical_indices,
        "identical_patches": identical_patches,
    }

    for k in ["buggy_line", "context_type", "model_name"]:
        if k in rec:
            out[k] = rec.get(k)

    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--in_path",
        type=str,
        required=True,
        help="Input results JSONL (e.g., results/defects4J_results_....jsonl)",
    )
    parser.add_argument(
        "--out_path",
        type=str,
        default=None,
        help="Output JSONL path. Default: <in_path>.plausible.jsonl",
    )
    parser.add_argument(
        "--keep_zero_plausible",
        action="store_true",
        help="If set, keep bugs even if num_plausible == 0 (still writes expected_fix).",
    )
    args = parser.parse_args()

    in_path = Path(args.in_path)
    if args.out_path is None:
        out_path = in_path.with_suffix(in_path.suffix + ".plausible.jsonl")
    else:
        out_path = Path(args.out_path)

    out_path.parent.mkdir(parents=True, exist_ok=True)

    n_in = 0
    n_out = 0
    n_skipped = 0

    # For average percent_correct across bugs (macro-average)
    total_percent = 0.0
    count_with_plausible = 0

    with in_path.open("r", encoding="utf-8") as f_in, out_path.open(
        "w", encoding="utf-8"
    ) as f_out:
        for line in f_in:
            line = line.strip()
            if not line:
                continue
            n_in += 1

            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                n_skipped += 1
                continue

            extracted = extract_one_record(rec)
            if extracted is None:
                n_skipped += 1
                continue

            if (not args.keep_zero_plausible) and extracted["num_plausible"] == 0:
                continue

            if extracted["num_plausible"] > 0:
                total_percent += float(extracted["percent_correct"])
                count_with_plausible += 1

            f_out.write(json.dumps(extracted, ensure_ascii=False) + "\n")
            n_out += 1

    avg_correct = (total_percent / count_with_plausible) if count_with_plausible > 0 else 0.0

    print(f"Read: {n_in} lines")
    print(f"Wrote: {n_out} lines -> {out_path}")
    print(f"Skipped (bad/empty): {n_skipped}")
    print(
        f"Average correct-to-plausible percentage: {avg_correct:.2f}% "
        f"(over {count_with_plausible} bugs with >=1 plausible patch)"
    )


if __name__ == "__main__":
    main()
