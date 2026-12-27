"""Compare matching on-screen HUD samples. Counts probe flags, not overlap area."""
import argparse
import csv
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def columns(raw):
    fields = [v.strip() for v in raw.split(",")]
    if not all(fields) or len(set(fields)) != len(fields):
        raise ValueError("Supply distinct nonempty column names")
    return fields


def load(path, keys, match):
    frames = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source, strict=True)
        fields = rows.fieldnames or []
        required = {*keys, *match, "inside", "previousInside", "bridge"}
        if len(set(fields)) != len(fields) or not required.issubset(fields):
            raise ValueError(f"{path} needs unique headers including {sorted(required)}")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError(f"Wrong row width at {path} line {rows.line_num}")
            identity = tuple(row[k].strip() for k in keys)
            if not all(identity) or identity in frames:
                raise ValueError(f"Empty or duplicate frame identity {identity} in {path}")
            sample = tuple(Decimal(row[k]) for k in match)
            current, previous = int(row["inside"]), int(row["previousInside"])
            center = row["bridge"].strip().lower()
            if (not all(v.is_finite() for v in sample) or min(current, previous) < 0
                    or center not in {"true", "false", "0", "1"}):
                raise ValueError(f"Invalid probe values for {identity} in {path}")
            frames[identity] = (sample, center in {"true", "1"}, current > 0, current > 0 and previous > 0)
    if not frames:
        raise ValueError(f"No HUD samples in {path}")
    return frames


def compare(args):
    keys, match = columns(args.keys), columns(args.match)
    if not args.tolerance.is_finite() or args.tolerance < 0:
        raise ValueError("A finite nonnegative tolerance is required")
    a, b = [load(p, keys, match) for p in (args.before, args.after)]
    if a.keys() != b.keys():
        delta = a.keys() ^ b.keys()
        raise ValueError(f"{len(delta)} unmatched frame keys, e.g. {min(delta)}")
    for key, row in a.items():
        for field, x, y in zip(match, row[0], b[key][0]):
            if abs(x - y) > args.tolerance:
                raise ValueError(f"Different {field} for {key}: {x} vs {y}")

    def counts(index):
        removed = [k for k in a if a[k][index] and not b[k][index]]
        added = [k for k in a if not a[k][index] and b[k][index]]
        return dict(before=sum(r[index] for r in a.values()), after=sum(r[index] for r in b.values()),
                    cleared=len(removed), introduced=len(added),
                    examples_introduced=[dict(zip(keys, k)) for k in added[:5]])

    return dict(paired=len(a), matched_columns=match, tolerance=str(args.tolerance),
                center=counts(1), current_vertex_hits=counts(2), both_steps=counts(3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--keys", default="width,seed,fast,frame")
    parser.add_argument("--match", default="clock,x,y", help="Numeric columns that must match")
    parser.add_argument("--tolerance", type=Decimal, default=Decimal(0), help="Absolute tolerance on match columns")
    try:
        print(json.dumps(compare(parser.parse_args()), ensure_ascii=False, indent=2))
    except (ValueError, OSError, csv.Error, InvalidOperation) as exc:
        parser.error(str(exc))
