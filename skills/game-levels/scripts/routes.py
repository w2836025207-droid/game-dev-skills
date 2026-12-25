"""Read a complete layered DAG. Report path counts and a witness bypassing a required kind."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path


def check(chapter, finish, must_pass):
    if not isinstance(chapter, dict):
        raise ValueError("each chapter must be an object")
    items = chapter.get("nodes")
    if not isinstance(items, list) or not items:
        raise ValueError("a chapter needs a nonempty nodes list")
    graph = {}
    for node in items:
        if not isinstance(node, dict):
            raise ValueError("bad node")
        name = node.get("id")
        if not isinstance(name, str) or not name.strip() or name in graph:
            raise ValueError(f"missing or duplicate node: {name}")
        if type(node.get("layer")) is not int or not isinstance(node.get("kind"), str) or not node["kind"]:
            raise ValueError(f"{name}: expected integer layer and string kind")
        edges = node.get("next")
        if not isinstance(edges, list) or not all(isinstance(e, str) and e for e in edges):
            raise ValueError(f"{name}: next must be a list of node IDs")
        if len(set(edges)) != len(edges):
            raise ValueError(f"{name}: duplicate edge")
        graph[name] = node

    ordered = sorted(graph, key=lambda n: graph[n]["layer"])
    low, high = graph[ordered[0]]["layer"], graph[ordered[-1]]["layer"]
    starts = [k for k in ordered if graph[k]["layer"] == low]
    ends = [k for k in ordered if graph[k]["layer"] == high and
            (not finish or graph[k]["kind"] == finish)]
    ways = Counter(starts)
    skip = Counter()
    parent = {}
    bad = []
    for k in starts:
        if graph[k]["kind"] != must_pass:
            skip[k] = 1
            parent[k] = None
    for k in ordered:
        n = graph[k]
        if not n["next"] and k not in ends:
            bad.append(f"{k}: premature or wrong finish")
        for target in n["next"]:
            if target not in graph:
                raise ValueError(f"{k}: missing target {target}")
            dest = graph[target]
            if dest["layer"] != n["layer"] + 1:
                raise ValueError(f"{k} -> {target}: must advance exactly one layer")
            ways[target] += ways[k]
            if skip[k] and dest["kind"] != must_pass:
                skip[target] += skip[k]
                parent.setdefault(target, k)
    escape = set(ends)
    for name in reversed(ordered):
        if any(t in escape for t in graph[name]["next"]):
            escape.add(name)
    unreachable = [k for k in ordered if not ways[k]]
    trapped = [k for k in ordered if k not in escape]
    total = sum(ways[n] for n in ends)
    bypass = sum(skip[k] for k in ends) if must_pass else 0
    witness = []
    if bypass:
        k = next(e for e in ends if skip[e])
        while k is not None:
            witness.append(k)
            k = parent[k]
    return dict(ok=bool(total) and not (bad or trapped or unreachable or bypass),
                starts=starts, ends=ends, paths=total, unreachable=unreachable,
                no_exit=trapped, invalid_terminals=bad, required_kind=must_pass,
                bypass_paths=bypass, example_bypass=witness[::-1])


def main(args):
    data = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("expected an object with nodes, stages, or chart")
    chapters = data.get("stages", data.get("chart", [data]))
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("empty chapter list")
    reports = [check(ch, args.finish, args.must_pass) for ch in chapters]
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return 0 if all(ch["ok"] for ch in reports) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--finish")
    parser.add_argument("--must-pass")
    try:
        sys.exit(main(parser.parse_args()))
    except (ValueError, OSError) as err:
        parser.error(str(err))
