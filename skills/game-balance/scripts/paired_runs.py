"""Compare one terminal outcome per matched key. Standard library, Python 3.10+."""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


def columns(raw):
    values = [x.strip() for x in raw.split(",")]
    if not all(values) or len(values) != len(set(values)):
        raise ValueError("Supply a nonempty, unique list of column names")
    return values


def load(path, keys, outcome, terminals, intermediate):
    by_key = {}
    seen = set()
    failed = []
    started = set()
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source)
        fields = rows.fieldnames or []
        if len(set(fields)) != len(fields) or not set(keys + [outcome]) <= set(fields):
            raise ValueError(f"{path} needs distinct columns {keys + [outcome]}")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError(f"{path} row {rows.line_num} has the wrong width")
            key = tuple(row[k].strip() for k in keys)
            status = row[outcome].strip()
            if not all(key) or not status:
                raise ValueError(f"{path} row {rows.line_num} has an empty key or status")
            if status == "start" and status in intermediate:
                if key in started or key in by_key:
                    raise ValueError(f"{path} another start for {key}. Check event order or include a run ID in --keys")
                started.add(key)
            seen.add(key)
            if status in intermediate:
                continue
            if status not in terminals:
                raise ValueError(f"{path} row {rows.line_num} unknown outcome {status!r}")
            if key in by_key:
                raise ValueError(f"{path} duplicate terminal for {key}. Add run/attempt to --keys")
            by_key[key] = status
            if status in ("error", "timeout"):
                failed.append(key)
    if not seen:
        raise ValueError(f"{path} has no rows")
    return by_key, seen, sorted(failed)


def detail(keys):
    return {"count": len(keys), "examples": sorted(keys)[:5]}


def run(opts):
    keys = columns(opts.keys)
    groups = columns(opts.group) if opts.group else []
    if not set(groups) <= set(keys) or opts.result in keys:
        raise ValueError("--group must be a subset of --keys and result must not be a key")
    terminals = set(columns(opts.terminals))
    intermediate = set(columns(opts.ignore)) if opts.ignore else set()
    if opts.win not in terminals or terminals & intermediate or {"error", "timeout"} & intermediate:
        raise ValueError("Check --win, --terminals and --ignore")
    a, sa, fa = load(opts.a, keys, opts.result, terminals, intermediate)
    b, sb, fb = load(opts.b, keys, opts.result, terminals, intermediate)
    missing = {"only_a": detail(sa-sb), "only_b": detail(sb-sa),
               "unfinished_a": detail(sa-a.keys()), "unfinished_b": detail(sb-b.keys()),
               "errors_a": detail(fa), "errors_b": detail(fb)}
    matched = sorted((a.keys() & b.keys()) - set(fa) - set(fb))
    buckets = {}
    for k in matched:
        g = tuple(k[keys.index(name)] for name in groups)
        buckets.setdefault(g, []).append(k)
    report = []
    for g, subset in sorted(buckets.items()):
        totals = Counter((a[k] == opts.win, b[k] == opts.win) for k in subset)
        wins_a, wins_b = sum(a[k] == opts.win for k in subset), sum(b[k] == opts.win for k in subset)
        report.append({"group": dict(zip(groups, g)), "pairs": len(subset),
            "a": dict(Counter(a[k] for k in subset)), "b": dict(Counter(b[k] for k in subset)),
            "both_win": totals[True, True], "only_a_wins": totals[True, False],
            "only_b_wins": totals[False, True], "neither_wins": totals[False, False],
            "win_delta_b_minus_a_pp": round(100*(wins_b-wins_a)/len(subset), 3),
            "b_only_examples": [k for k in subset if b[k] == opts.win and a[k] != opts.win][:5]})
    complete = bool(matched) and not any(m["count"] for m in missing.values())
    print(json.dumps({"keys": keys, "complete": complete, "diagnostics": missing,
                      "paired_only": report}, ensure_ascii=False, indent=2))
    return 0 if complete else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--keys", default="seed,mode,role")
    p.add_argument("--group", default="")
    p.add_argument("--result", default="result")
    p.add_argument("--win", default="won")
    p.add_argument("--terminals", default="won,lost,retired,error,timeout")
    p.add_argument("--ignore", default="start,port,victory,defeat,shop,yard,event,signal,service")
    try:
        sys.exit(run(p.parse_args()))
    except (ValueError, OSError, csv.Error) as err:
        p.error(str(err))
