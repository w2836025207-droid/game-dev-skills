"""Read ordered, positive frame durations in milliseconds. Nearest-rank quantiles."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path


def measure(source, field, group, budget, index=None):
    data, peaks, current, previous = {}, {}, 0, None
    last_index = None
    with Path(source).open(encoding="utf-8-sig", newline="") as fp:
        records = csv.DictReader(fp)
        header = records.fieldnames or []
        required = [k for k in (field, group, index) if k]
        if len(header) != len(set(header)) or not set(required) <= set(header) or len(required) != len(set(required)):
            raise ValueError("check frame duration, index and grouping columns")
        for row in records:
            if None in row or None in row.values():
                raise ValueError(f"row {records.line_num}: inconsistent column count")
            if index:
                value = int(row[index])
                if last_index is not None and value != last_index + 1:
                    raise ValueError(f"non-contiguous frame index at row {records.line_num}")
                last_index = value
            tag = row[group].strip() if group else "all"
            ms = float(row[field])
            if not tag or not math.isfinite(ms) or ms <= 0:
                raise ValueError(f"invalid duration or group at row {records.line_num}")
            data.setdefault(tag, []).append(ms)
            current = (current+1 if tag == previous else 1) if ms > budget else 0
            peaks[tag] = max(peaks.get(tag, 0), current)
            previous = tag
    if not data:
        raise ValueError("no frames")
    result = {}
    for k, a in data.items():
        n = len(a)
        a.sort()
        out = {f"p{q}_ms": a[math.ceil(n*q/100)-1] for q in (50, 95, 99)}
        out.update(frames=n, mean_fps=round(1000*n/math.fsum(a), 3), max_ms=a[-1],
                   over_budget=sum(v > budget for v in a), longest_streak_frames=peaks[k],
                   budget_ms=budget, under_100_frames=n < 100)
        result[k] = out
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--ms", default="frame_ms")
    parser.add_argument("--group")
    parser.add_argument("--index", help="globally consecutive presentation index column")
    parser.add_argument("--budget", type=float, required=True)
    args = parser.parse_args()
    try:
        if not math.isfinite(args.budget) or args.budget <= 0:
            raise ValueError("expected a positive budget in milliseconds")
        print(json.dumps(measure(args.file, args.ms, args.group, args.budget, args.index),
                         ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, csv.Error, OverflowError) as err:
        parser.error(str(err))
