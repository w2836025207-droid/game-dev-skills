"""Replay paired integer loot rolls, one CSV row per victory. Python 3.10+."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def names(text):
    result = [v.strip() for v in text.split(",")]
    if not all(result) or len(set(result)) != len(result):
        raise ValueError("Column names must be distinct and nonempty")
    return result


def rate(n, total):
    return round(100 * n / total, 3) if total else None


def summary(rows):
    n = len(rows)
    trials = sum(r[0] for r in rows)

    def totals(column):
        winners = sum(r[column] > 0 for r in rows)
        items = sum(r[column] for r in rows)
        return dict(victories_with_drop=winners, per_victory_pct=rate(winners, n),
                    items=items, per_eligible_pct=rate(items, trials),
                    multiple_drops=sum(r[column] > 1 for r in rows))

    return dict(victories=n, eligible_targets=trials,
                eligible_victories=sum(r[0] > 0 for r in rows),
                before=totals(1), after=totals(2),
                fewer=sum(a > b for _, a, b in rows),
                more=sum(a < b for _, a, b in rows))


def analyze(args):
    keys, group = names(args.keys), names(args.group)
    if not 0 <= args.before <= 100 or not 0 <= args.after <= 100:
        raise ValueError("Expected percentage thresholds from 0 through 100")
    bonus = {}
    for spec in args.bonus:
        role, raw = spec.rsplit("=", 1)
        role = role.strip()
        if not role or role in bonus:
            raise ValueError("Expected a unique role for each bonus")
        bonus[role] = int(raw)
        if any(not 0 <= t + bonus[role] <= 100 for t in (args.before, args.after)):
            raise ValueError(f"Invalid effective threshold for {role}")

    seen, roles = set(), set()
    records, groups = [], defaultdict(list)
    with args.csv.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        header = reader.fieldnames or []
        required = {*keys, *group, "eligible", "rolls"}
        if bonus:
            required.add("role")
        observed = {"oldCuts", "newCuts"}
        compare = not args.simulate_only
        if compare:
            required.update(observed)
        if not all(header) or len(header) != len(set(header)) or not required.issubset(header):
            raise ValueError(f"Need unique headers including {sorted(required)}")
        for row in reader:
            line = reader.line_num
            if None in row or None in row.values():
                raise ValueError(f"Row {line} has the wrong width")
            row = {k: v.strip() for k, v in row.items()}
            key = tuple(row[k] for k in keys)
            label = tuple(row[k] for k in group)
            if not all(key + label) or key in seen:
                raise ValueError(f"Blank key/group or duplicate battle at row {line}: {key}")
            seen.add(key)
            role = row.get("role", "")
            if bonus and not role:
                raise ValueError(f"Missing role at row {line}")
            roles.add(role)
            count = int(row["eligible"])
            rolls = [int(v) for v in row["rolls"].split("|")] if row["rolls"] else []
            if len(rolls) != count or any(not 0 <= r < 100 for r in rolls):
                raise ValueError(f"Expected {count} rolls in 0..99 at row {line}")
            if "enemy" in row and count > int(row["enemy"]):
                raise ValueError(f"More eligible targets than enemies at row {line}")
            delta = bonus.get(role, 0)
            results = tuple(sum(r < base + delta for r in rolls) for base in (args.before, args.after))
            if compare and results != (int(row["oldCuts"]), int(row["newCuts"])):
                raise ValueError(f"Actual drops differ from paired rolls at row {line} {key}, expected {results}")
            record = (count, *results)
            records.append(record)
            groups[label].append(record)
    if not records:
        raise ValueError("No victories supplied")
    if set(bonus) - roles:
        raise ValueError(f"Unknown role in --bonus: {sorted(set(bonus) - roles)}")
    return dict(base_pct=[args.before, args.after], bonus_points=bonus, checked_observed=compare,
                overall=summary(records), groups=[dict(group=dict(zip(group, label)), **summary(rows))
                for label, rows in sorted(groups.items())])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--before", type=int, required=True)
    parser.add_argument("--after", type=int, required=True)
    parser.add_argument("--keys", default="seed,mode,role,node,attempt")
    parser.add_argument("--group", default="role")
    parser.add_argument("--bonus", action="append", default=[], metavar="ROLE=POINTS")
    parser.add_argument("--simulate-only", action="store_true", help="Ignore recorded oldCuts/newCuts")
    try:
        print(json.dumps(analyze(parser.parse_args()), ensure_ascii=False, indent=2))
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
