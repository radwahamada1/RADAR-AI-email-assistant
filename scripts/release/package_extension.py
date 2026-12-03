#!/usr/bin/env python3
"""Zip a verified production build of the extension for the Chrome Web Store.

    cd apps/extension
    VITE_RADAR_API_ORIGIN=https://api.example.com npm run build   # verifies the build
    python3 ../../scripts/release/package_extension.py dist

Deterministic: sorted entries, fixed timestamps, no source maps, no hidden files. Refuses a
development build (loopback origin) and prints the SHA-256 of the archive.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def main(dist: Path) -> int:
    manifest_path = dist / "manifest.json"
    if not manifest_path.is_file():
        print(f"error: {manifest_path} not found; run the production build first", file=sys.stderr)
        return 1
    manifest = json.loads(manifest_path.read_text())
    hosts = manifest.get("host_permissions", [])
    if any("127.0.0.1" in h or "localhost" in h or h.startswith("http:") for h in hosts):
        print("error: development build (loopback/http backend); refusing", file=sys.stderr)
        return 1
    files = sorted(
        p
        for p in dist.rglob("*")
        if p.is_file() and not p.name.startswith(".") and not p.name.endswith(".map")
    )
    out = dist.parent / f"radar-extension-{manifest['version']}.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(dist).as_posix(), FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"{out}  ({len(files)} files, {out.stat().st_size // 1024} KB)\nsha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve()))
