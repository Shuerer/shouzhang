#!/usr/bin/env python3
"""Create a local ZIP; never upload or publish."""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

from selfcheck import FORBIDDEN, check


def build(root, output, draft=False):
    root = Path(root).resolve(strict=True)
    output = Path(output).resolve()
    report = check(root)
    # The packager can omit harmless runtime caches; metadata errors still fail.
    substantive = [error for error in report["errors"]
                   if not error.startswith(("unsafe/cache/hidden path:", "credential/cache filename:"))]
    if substantive:
        raise ValueError("; ".join(substantive))
    manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest["publisher"]["id"] == "local-draft" and not draft:
        raise ValueError("Real publisher identity required; use --draft only for local review")
    if not draft and manifest["publisher"]["type"] != "fde":
        raise ValueError("Public submission requires the current FDE identity")
    if root == output or root in output.parents:
        raise ValueError("ZIP must be outside the skill directory")
    if output.exists():
        raise FileExistsError("Output already exists")
    buffer = io.BytesIO()
    names = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if path.is_symlink():
                raise ValueError("Symlinks forbidden")
            if any(p in FORBIDDEN or p.startswith(".") or ".." in p for p in relative.parts):
                continue
            if not path.is_file() or path.suffix.lower() in {".pyc", ".pem", ".key", ".p12"}:
                continue
            name = root.name + "/" + relative.as_posix()
            if name.lower() in names:
                raise ValueError("Duplicate canonical ZIP path")
            names.add(name.lower())
            data = path.read_bytes()
            if len(data) > 64 * 1024 * 1024:
                raise ValueError("File exceeds 64 MiB")
            archive.writestr(name, data)
        if len(names) > 2000:
            raise ValueError("ZIP entry limit exceeded")
    data = buffer.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        total = sum(item.file_size for item in archive.infolist())
        if total > 512 * 1024 * 1024:
            raise ValueError("ZIP expansion limit exceeded")
        for item in archive.infolist():
            if item.file_size // max(1, item.compress_size) > 200:
                raise ValueError("ZIP compression ratio limit exceeded")
        if archive.testzip():
            raise ValueError("ZIP integrity failure")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(data)
    return {"ok": True, "zip": str(output), "files": len(names),
            "draft": draft, "uploaded": False, "published": False,
            "warnings": report["warnings"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--draft", action="store_true")
    args = parser.parse_args()
    try:
        result = build(Path(__file__).resolve().parents[1], args.out, args.draft)
    except Exception as exc:
        result = {"ok": False, "message": str(exc)}
    print(json.dumps(result, ensure_ascii=True))
    sys.exit(0 if result["ok"] else 1)
