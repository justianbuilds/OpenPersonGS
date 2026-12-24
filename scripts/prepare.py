#!/usr/bin/env python3
"""Freeze version-pinned QA scripts and offline viewer templates into a fresh project tool directory."""
import argparse
import hashlib
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ["gaussian_ply.py", "camera_check.py", "sweep.py", "check_release.py", "release_proof.py"]
TEMPLATE = [
    "app.js", "build.py", "pack.mjs", "template.html", "viewer.css",
    "verify.mjs", "review-utils.mjs", "overview.py", "overview.js",
    "overview.html", "overview.css", "verify-overview.mjs",
    "package.json", "package-lock.json", ".gitignore",
]


def prepare(dest):
    src = [ROOT / "scripts" / f for f in TOOLS] + [ROOT / "viewer" / f for f in TEMPLATE]
    if not all(f.is_file() and not f.is_symlink() for f in src):
        missing = [str(f) for f in src if not f.is_file()]
        raise ValueError(f"Missing workflow assets: {missing}")
    dest.mkdir(parents=True, mode=0o700, exist_ok=False)
    rows = []
    for f in src:
        path = dest / f.name
        shutil.copyfile(f, path)
        rows.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + f.name)
    (dest / "tools.sha256").write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path, help="Unused destination directory inside your project")
    path = p.parse_args().dest.expanduser().resolve()
    try:
        prepare(path)
    except (ValueError, OSError) as exc:
        p.exit(2, f"Tool freeze failed: {exc}\n")
    print(path)
