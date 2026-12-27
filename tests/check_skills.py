"""Validate the local game skill set and exercise its read-only tools on isolated samples."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills"
USER = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex") / "skills"
SKILLS = ("game-production gameplay-design game-architecture game-combat game-economy game-levels "
          "game-ui game-art game-vfx game-audio game-balance game-performance game-qa game-release game-demo").split()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def tree(p):
    return {str(f.relative_to(p).as_posix()): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(p.rglob("*")) if f.is_file() and "__pycache__" not in f.parts}


def python(script, *args, code=0):
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *map(str, args)], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8", timeout=180, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    require(result.returncode == code, f"{script.name}: exit {result.returncode} instead of {code}\n"
            + (result.stderr or result.stdout)[-700:])
    return result.stdout


def verify(root):
    info = {}
    for name in SKILLS:
        folder = root / name
        document = (folder/"SKILL.md").read_text(encoding="utf-8")
        validator = USER / ".system/skill-creator/scripts/quick_validate.py"
        result = python(validator, folder) if validator.is_file() else "not installed"
        head = yaml.safe_load(document.split("---", 2)[1])
        require(head["name"] == name and head["description"].strip(), name)
        metadata = yaml.safe_load((folder/"agents/openai.yaml").read_text(encoding="utf-8"))
        ui = metadata["interface"]
        require(ui["display_name"] and 25 <= len(ui["short_description"]) <= 64, name+" UI")
        require("$"+name+" " in ui["default_prompt"], name+" invocation")
        require(metadata.get("policy", {}).get("allow_implicit_invocation", True), name+" invocation policy")
        paths = set(re.findall(r"\]\(([^)]+)\)", document))
        inventory = tree(folder)
        require(set(inventory) == paths | {"SKILL.md", "agents/openai.yaml"}, name+" resource links")
        for f in paths:
            require((folder/f).resolve().is_relative_to(folder.resolve()), name+" resource outside folder")
            if f.endswith(".csv"):
                with (folder/f).open(encoding="utf-8-sig", newline="") as inp:
                    labels = next(csv.reader(inp))
                    require(len(set(labels)) == len(labels) and all(labels), name+" template")
        require(inventory == tree(SOURCE/name), name+" installation differs")
        info[name] = dict(validator=result.strip(), display=ui["display_name"], files=inventory)
    return info


def exercise(root):
    results = {}
    with tempfile.TemporaryDirectory(prefix="skill-cases-") as temp:
        folder = Path(temp)

        def run(skill, script, *args, code=0):
            raw = python(root/skill/"scripts"/script, *args, code=code)
            return json.loads(raw) if code in (0, 1) else None

        def sample(key, value):
            require(bool(value), key)
            results[key] = True

        route = folder / "branches.json"
        plan = {"nodes": [
            dict(id="start", layer=0, kind="fight", next=["risky","rest"]),
            dict(id="rest", layer=1, kind="yard", next=["end"]),
            dict(id="risky", layer=1, kind="fight", next=["end"]),
            dict(id="end", layer=2, kind="boss", next=[])]}
        route.write_text(json.dumps(plan), encoding="utf8")
        def chart(*args, code=0):
            return run("game-levels", "routes.py", route, *args, code=code)
        sample("diamond_two_paths", chart("--finish","boss")[0]["paths"] == 2)
        bypass = chart("--must-pass","yard",code=1)[0]
        sample("witness_bypass", bypass["bypass_paths"] == 1 and bypass["example_bypass"] == ["start","risky","end"])
        plan['nodes'][2]['next'] = []
        route.write_text(json.dumps(plan), encoding="utf8")
        sample("premature_end", "risky" in chart(code=1)[0]["no_exit"])
        plan["nodes"][2]["next"] = ["start"]
        route.write_text(json.dumps(plan), encoding="utf8")
        sample("back_edge_rejected", chart(code=2) is None)

        a, b = folder/"基线.csv", folder/"候选.csv"
        header = "seed,mode,role,result\n"
        a.write_text(header+"1,s,x,start\n1,s,x,won\n2,s,x,lost\n", encoding="utf-8-sig")
        b.write_text(header+"2,s,x,won\n1,s,x,lost\n", encoding="utf8")
        def paired(code=0):
            return run("game-balance","paired_runs.py",a,b,code=code)
        pair = paired()["paired_only"][0]
        sample("paired_by_key_not_order",pair["only_a_wins"]==1 and pair["only_b_wins"]==1 and pair["both_win"]==0)
        b.write_text(header+"1,s,x,won\n2,s,x,start\n",encoding="utf8")
        sample("incomplete",paired(1)["diagnostics"]["unfinished_b"]["count"]==1)
        b.write_text(header+"2,s,x,timeout\n1,s,x,lost\n",encoding="utf8")
        sample("timeout_not_loss",paired(1)["paired_only"][0]["pairs"]==1)
        b.write_text(header+"1,s,x,won\n1,s,x,lost\n",encoding="utf8")
        sample("duplicate_end_rejected",paired(2) is None)

        frames = folder/"frames.csv"
        def times(text, code=0):
            frames.write_text("frame,scene,ms\n"+text,encoding="utf8")
            return run("game-performance","frame_stats.py",frames,"--ms","ms","--index","frame",
                       "--group","scene","--budget",16,code=code)
        stats = times("0,x,8\n1,x,16\n2,x,17\n3,x,24\n4,y,19\n5,x,20\n")
        sample("tail_and_group_boundaries",stats["x"]["over_budget"]==3 and stats["x"]["p95_ms"]==24
               and stats["x"]["longest_streak_frames"]==2 and stats["x"]["mean_fps"]==58.824)
        sample("sparse_rejected",times("0,x,10\n2,x,30\n",2) is None)
        sample("nonfinite_rejected",times("0,x,NaN\n",2) is None)

        player = folder/"版本"
        player.mkdir()
        main = player/"部件.bin"
        main.write_bytes(b"one")
        manifest = player/"SHA256SUMS.txt"
        manifest.write_text(hashlib.sha256(b"one").hexdigest()+"  部件.bin\n",encoding="utf8")
        package = folder/"test.zip"
        with zipfile.ZipFile(package,"w") as z:
            for f in player.iterdir():
                z.write(f,"试玩/"+f.name)
        def compare(code=0):
            return run("game-release","check_package.py",player,"--zip",package,"--zip-prefix","试玩",code=code)
        sample("utf8_zip_root",compare()["ok"])
        main.write_bytes(b"two")
        sample("changed_bytes",compare(1)["differences"]["directory_vs_zip"]["changed"]==["部件.bin"])
        main.write_bytes(b"one")
        (player/"temp.sav").write_bytes(b"test")
        sample("unexpected_save",compare(1)["differences"]["manifest_vs_directory"]["extra"]==["temp.sav"])
        manifest.write_text("0"*64+"  ../outside\n",encoding="utf8")
        sample("bad_manifest_path",compare(2) is None)

        a.write_text(header+"1,s,x,won\n1,s,x,start\n", encoding="utf8")
        sample("restart_after_result", paired(2) is None)
        a.write_text(header+"1,s,x,start\n1,s,x,start\n1,s,x,won\n", encoding="utf8")
        sample("reused_run_key", paired(2) is None)

        drops = folder/"战后.csv"
        labels = "seed,mode,role,node,attempt,enemy,eligible,rolls,oldCuts,newCuts\n"
        first = "1,a,scout,p,1,2,2,44|45,2,1\n"
        blank = "1,a,scout,q,1,2,0,,0,0\n"
        boosted = "1,a,salvage,p,1,2,2,64|65,2,1\n"
        def rewards(data, *flags, code=0, header=labels):
            drops.write_text(header+data, encoding="utf-8-sig")
            return run("game-balance", "drop_rates.py", drops, "--before", 65, "--after", 45,
                       *flags, code=code)
        checked = rewards(first+blank+boosted, "--bonus", "salvage=20")
        overall = checked["overall"]
        sample("drop_boundaries_and_boost",
               checked["checked_observed"] and overall["before"]["items"]==4
               and overall["after"]["items"]==2 and overall["fewer"]==2 and overall["more"]==0)
        sample("drop_distinct_denominators",
               overall["eligible_victories"]==2 and overall["eligible_targets"]==4
               and overall["before"]["multiple_drops"]==2
               and overall["after"]["per_victory_pct"]==66.667 and overall["after"]["per_eligible_pct"]==50)
        sample("no_trials_no_rate", rewards(blank)["overall"]["after"]["per_eligible_pct"] is None)
        sample("reject_wrong_observation", rewards(boosted, code=2) is None)
        sample("reject_renamed_columns", rewards(first, header=labels.lower(), code=2) is None)
        sample("simulate_explicitly", not rewards(first.split(",2,1\n")[0]+"\n", "--simulate-only",
               header=labels.split(",oldCuts")[0]+"\n")["checked_observed"])
        sample("reject_extra_roll", rewards(first.replace("44|45","44|45|3"), code=2) is None)
        sample("reject_invalid_roll", rewards(first.replace("44|45","44|100"), code=2) is None)
        sample("reject_reused_battle", rewards(first+first, code=2) is None)
        sample("reject_unknown_bonus", rewards(first,"--bonus","misspelled=20",code=2) is None)

        old, new = folder/"旧.csv", folder/"新.csv"
        hud_fields = "width,seed,fast,frame,clock,x,y,bridge,inside,previousInside\n"
        f1 = "720,3,1,1,0.3,100,200,False,5,1\n"
        f2 = "720,3,1,2,0.5,101,203,0,0,0\n"
        f3 = "720,3,1,3,0.6,104,208,1,0,1\n"
        old.write_text(hud_fields+f1+f2+f3, encoding="utf8")
        def overlap(data, *flags, code=0):
            new.write_text(hud_fields+data, encoding="utf-8-sig")
            return run("game-ui", "hud_overlap.py", old, new, *flags, code=code)
        check = overlap(f3.replace(",1,0,1\n",",0,0,1\n")+f2.replace(",0,0,0\n",",0,1,1\n")
                        +f1.replace("5,1\n","0,1\n"))
        sample("hud_frame_identity", check["paired"]==3 and check["center"]["cleared"]==1 and
               check["current_vertex_hits"]["before"]==1 and check["both_steps"]["cleared"]==1
               and check["both_steps"]["introduced"]==1 and check["both_steps"]["examples_introduced"][0]["frame"]=="2")
        sample("hud_missing_frame", overlap(f1+f2,code=2) is None)
        sample("hud_duplicate_frame", overlap(f1+f2+f3+f1,code=2) is None)
        sample("hud_drift", overlap(f1.replace("0.3","0.4")+f2+f3,code=2) is None)
        sample("hud_tolerance_boundary", overlap(f1.replace("0.3","0.4")+f2+f3,"--tolerance","0.1")["paired"]==3)
        sample("hud_invalid_coordinate", overlap(f1.replace("100","NaN")+f2+f3,code=2) is None)
        sample("hud_invalid_count", overlap(f1.replace("5,1\n","-1,1\n")+f2+f3,code=2) is None)

    return results

def check_download(info):
    expected = {name+"/"+path: digest for name, entry in info.items()
                for path,digest in entry["files"].items()}
    with zipfile.ZipFile(ROOT/"downloads/game-dev-skills.zip") as archive:
        require(sorted(archive.namelist()) == sorted(expected), "ZIP file list")
        for name, digest in expected.items():
            require(hashlib.sha256(archive.read(name)).hexdigest() == digest, "ZIP differs: "+name)
    return len(expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed",action="store_true",help="compare user copies to repository")
    args = parser.parse_args()
    selected = USER if args.installed else SOURCE
    verified = verify(selected)
    print(json.dumps(dict(skills=verified, archive_files=check_download(verified), tests=exercise(selected)),
                     indent=2,ensure_ascii=False))
