"""Read a local game tree and SHA256SUMS, optionally compare ZIP contents without extracting."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import sys
import zipfile


def name(text):
    if (not text or "\\" in text or ":" in text or
            PurePosixPath(text).is_absolute() or PureWindowsPath(text).drive or
            any(p in ("", ".", "..") for p in text.split("/"))):
        raise ValueError(f"unsafe or ambiguous relative path: {text!r}")
    return text


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def insert(table, path, value):
    if path in table:
        raise ValueError(f"duplicate path: {path}")
    table[path] = value


def fail(error):
    raise error


def directory(root):
    result = {}
    if not root.is_dir():
        raise ValueError("expected a directory")
    for parent, folders, files in os.walk(root, followlinks=False, onerror=fail):
        for entry in folders + files:
            item = Path(parent) / entry
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                raise ValueError(f"links and reparse points are not ordinary package files: {item}")
            if not item.resolve().is_relative_to(root):
                raise ValueError(f"path escapes root: {item}")
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"not an ordinary file: {item}")
            with item.open("rb") as f:
                insert(result, name(item.relative_to(root).as_posix()), digest(f))
    return result


def manifest(root, filename):
    result = {}
    lines = (root / filename).read_text(encoding="utf-8-sig").splitlines()
    for number, line in enumerate(lines, 1):
        if not line:
            continue
        m = re.fullmatch(r"([0-9a-fA-F]{64})  (.+)", line)
        if not m:
            raise ValueError(f"invalid checksum line {number}")
        insert(result, name(m[2]), m[1].lower())
    if not result or filename in result:
        raise ValueError("empty manifest or manifest hashes itself")
    return result


def archive(path, prefix, sizes):
    result = {}
    prefix = name(prefix.rstrip("/")) + "/" if prefix else ""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            raw = info.filename
            name(raw[:-1] if info.is_dir() else raw)
            kind = stat.S_IFMT(info.external_attr >> 16)
            if kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG):
                raise ValueError(f"unexpected ZIP file type: {raw}")
            if info.is_dir():
                continue
            if not raw.startswith(prefix):
                raise ValueError(f"unexpected ZIP path: {raw}")
            key = name(raw[len(prefix):])
            if key not in sizes or sizes[key] != info.file_size:
                insert(result, key, "different size or extra entry")
                continue
            with z.open(info) as stream:
                insert(result, key, digest(stream))
    return result


def compare(expected, actual):
    return {"missing": sorted(expected.keys()-actual.keys()),
            "extra": sorted(actual.keys()-expected.keys()),
            "changed": sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])}


def run(args):
    root = Path(args.folder).resolve(strict=True)
    disk = directory(root)
    key = name(args.manifest)
    if key not in disk:
        raise ValueError(f"missing checksum manifest: {key}")
    expected = manifest(root, key)
    results = {"manifest_vs_directory": compare(expected, {k:v for k,v in disk.items() if k != key})}
    report = {"files": len(disk), "listed": len(expected), "differences": results}
    if args.zip:
        sizes = {k:(root/k).stat().st_size for k in disk}
        results["directory_vs_zip"] = compare(disk, archive(args.zip, args.zip_prefix, sizes))
        with Path(args.zip).open("rb") as stream:
            report["zip_sha256"] = digest(stream)
    elif args.zip_prefix:
        raise ValueError("--zip-prefix requires --zip")
    report["ok"] = not any(any(v.values()) for v in results.values())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder")
    parser.add_argument("--manifest", default="SHA256SUMS.txt")
    parser.add_argument("--zip")
    parser.add_argument("--zip-prefix", default="")
    try:
        sys.exit(run(parser.parse_args()))
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as err:
        parser.error(str(err))
