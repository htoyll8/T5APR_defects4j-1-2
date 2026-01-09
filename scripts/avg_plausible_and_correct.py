#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from typing import Any, Dict, Tuple


def safe_pct(num: float, denom: float) -> float:
    return 0.0 if denom == 0 else 100.0 * (num / denom)


def parse_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            s = raw.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError as e:
                raise SystemExit(f"JSON parse error in {path} line {line_no}: {e}") from e
            if not isinstance(obj, dict):
                continue
            yield line_no, obj


def get_num(x: Any, default: float = 0.0) -> float:
    if isinstance(x, (int, float)):
        return float(x)
    return default


def summarize(path: Path) -> Tuple[float, float, int]:
    """
    Returns:
      (avg_percent_plausible, avg_percent_correct, n_records)
    where:
      percent_plausible for a record = 100 * num_plausible / num_samples
      percent_correct for a record = record["percent_correct"] (if present)
    """
    n = 0
    sum_plaus_pct = 0.0
    sum_correct_pct = 0.0

    for line_no, rec in parse_jsonl(path):
        num_samples = get_num(rec.get("num_samples"), default=0.0)
        num_plausible = get_num(rec.get("num_plausible"), default=0.0)

        plaus_pct = safe_pct(num_plausible, num_samples)

        # Prefer the field if it exists; otherwise fall back to (num_identical/num_samples)*100
        if "percent_correct" in rec and isinstance(rec["percent_correct"], (int, float)):
            correct_pct = float(rec["percent_correct"])
        else:
            num_identical = get_num(rec.get("num_identical"), default=0.0)
            correct_pct = safe_pct(num_identical, num_samples)

        sum_plaus_pct += plaus_pct
        sum_correct_pct += correct_pct
        n += 1

    avg_plaus = 0.0 if n == 0 else (sum_plaus_pct / n)
    avg_correct = 0.0 if n == 0 else (sum_correct_pct / n)
    return avg_plaus, avg_correct, n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jsonl_path", type=Path, help="Path to JSONL file (one JSON object per line)")
    args = ap.parse_args()

    avg_plaus, avg_correct, n = summarize(args.jsonl_path)

    print(f"records: {n}")
    print(f"avg_percent_plausible: {avg_plaus:.6f}")
    print(f"avg_percent_correct:   {avg_correct:.6f}")


if __name__ == "__main__":
    main()
