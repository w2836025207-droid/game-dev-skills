"""Check a local video against half-open frame intervals. Requires ffprobe on PATH."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys


def inspect(path):
    if not path.is_file():
        raise ValueError(f"expected local file: {path}")
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-count_frames",
           "-show_entries", "stream=codec_type,width,height,avg_frame_rate,nb_read_frames,duration",
           "-of", "json", "-i", str(path.resolve())]
    p = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=600,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode or p.stderr.strip():
        raise ValueError("ffprobe failed: " + p.stderr.decode("utf-8", "replace")[:500])
    streams = json.loads(p.stdout)["streams"]
    video = [s for s in streams if s.get("codec_type") == "video"]
    if len(video) != 1:
        raise ValueError("expected exactly one video stream")
    return video[0], sum(s.get("codec_type") == "audio" for s in streams)


def check(args):
    v, audio = inspect(Path(args.video))
    size = int(v["nb_read_frames"])
    fps = Fraction(v["avg_frame_rate"])
    if size <= 0 or fps <= 0:
        raise ValueError("missing decoded frames or rate")
    if args.fps and Fraction(args.fps) != fps:
        raise ValueError(f"average frame rate mismatch: {fps}")
    data = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or type(data.get("frames")) is not int or data["frames"] != size:
        raise ValueError(f"plan.frames must equal decoded count {size}")
    if not isinstance(data.get("chapters"), list) or not data["chapters"]:
        raise ValueError("need at least one chapter")
    end = 0
    for i, item in enumerate(data["chapters"]):
        if not isinstance(item, dict):
            raise ValueError(f"invalid chapter {i+1}")
        a, b = item.get("fromFrame"), item.get("toFrame")
        if type(a) is not int or type(b) is not int or a != end or not a < b <= size:
            raise ValueError(f"chapter {i+1}: need start {end} and end in ({end},{size}]")
        end = b
    if end != size:
        raise ValueError(f"uncovered tail after frame {end}")
    duration = Fraction(v["duration"]) if v.get("duration") not in (None,"N/A") else None
    if args.seconds:
        target = Fraction(args.seconds)
        if target <= 0 or duration is None or abs(duration-target)*fps > Fraction(1,2) or abs(size-target*fps)>Fraction(1,2):
            raise ValueError("video duration or frame count differs by more than half a frame, or duration unavailable")
    print(json.dumps(dict(frames=size, avg_rate=str(fps), seconds=float(duration) if duration else None,
          width=v["width"], height=v["height"], chapters=len(data["chapters"]), audio_streams=audio)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video")
    parser.add_argument("plan")
    parser.add_argument("--fps", help="target average fps, e.g. 30000/1001")
    parser.add_argument("--seconds", help="target seconds, half-frame tolerance")
    try:
        check(parser.parse_args())
    except (OSError, ValueError, KeyError, ZeroDivisionError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
