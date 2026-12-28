#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synchronizes MutaraOS Jammy-compatible .deb packages from GitHub Releases and pool-static/."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "packages.json"
POOL_DIR = ROOT / "pool"
STATIC_POOL_DIR = ROOT / "pool-static"
OUT_ROOT = ROOT / "site"
MAX_GLIBC = (2, 35)


def curl_get(url: str, dest: Path | None = None, headers: list[str] | None = None) -> bytes:
    cmd = ["curl", "-4fsSL", "--retry", "3", "--retry-delay", "2", "--max-time", "120"]
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        cmd.extend(["-H", f"Authorization: Bearer {token}"])
    for h in headers or []:
        cmd.extend(["-H", h])
    cmd.append(url)
    if dest is not None:
        cmd.extend(["-o", str(dest)])
        subprocess.run(cmd, check=True)
        return b""
    res = subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
    return res.stdout


def parse_checksums(raw: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            filename = parts[-1].lstrip("*./")
            if len(digest) == 64:
                mapping[filename] = digest
    return mapping


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_deb_hygiene_and_abi(deb_path: Path, expected_name: str) -> None:
    ctrl = subprocess.run(
        ["dpkg-deb", "-f", str(deb_path)],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    if re.search(r"aland|mukutist|theyogapratama", ctrl, re.IGNORECASE):
        raise RuntimeError(f"Blocked forbidden metadata in {deb_path.name}")

    pkg_name = ""
    for line in ctrl.splitlines():
        if line.startswith("Package:"):
            pkg_name = line.split(":", 1)[1].strip()
            break
    if pkg_name != expected_name:
        raise RuntimeError(
            f"Package name mismatch in {deb_path.name}: expected '{expected_name}', got '{pkg_name}'"
        )

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["dpkg-deb", "-x", str(deb_path), tmp], check=True)
        for root_dir, _, files in os.walk(tmp):
            for fname in files:
                fpath = Path(root_dir) / fname
                if fpath.is_symlink():
                    continue
                with fpath.open("rb") as fh:
                    if fh.read(4) != b"\x7fELF":
                        continue
                out = subprocess.run(
                    ["objdump", "-T", str(fpath)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    check=False,
                ).stdout
                for m in re.finditer(r"GLIBC_(\d+)\.(\d+)", out):
                    ver = (int(m.group(1)), int(m.group(2)))
                    if ver > MAX_GLIBC:
                        raise RuntimeError(
                            f"{deb_path.name} contains ELF {fpath.name} requiring GLIBC_{ver[0]}.{ver[1]} > {MAX_GLIBC[0]}.{MAX_GLIBC[1]}"
                        )
                if pkg_name.startswith("mutara-"):
                    strs = subprocess.run(
                        ["strings", str(fpath)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        check=False,
                    ).stdout
                    if "/home/" in strs:
                        raise RuntimeError(
                            f"{deb_path.name} ELF {fpath.name} contains leaked '/home/' build path"
                        )


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if POOL_DIR.exists():
        shutil.rmtree(POOL_DIR)
    POOL_DIR.mkdir(parents=True, exist_ok=True)

    synced: list[dict[str, str]] = []

    for pkg in manifest.get("packages", []):
        name = pkg["name"]
        repo = pkg["repo"]
        pattern = pkg["asset_pattern"]
        checksum_name = pkg.get("checksum_asset")

        api_url = f"https://api.github.com/repos/{repo}/releases?per_page=30"
        releases = json.loads(
            curl_get(api_url, headers=["Accept: application/vnd.github+json"]).decode("utf-8")
        )
        releases = [r for r in releases if not r.get("draft")]
        if not releases:
            raise RuntimeError(f"No published releases found in {repo}")

        prefix = f"lib{name[3]}" if name.startswith("lib") and len(name) > 3 else name[0]
        target_dir = POOL_DIR / "main" / prefix / name
        target_dir.mkdir(parents=True, exist_ok=True)

        selected = None
        last_err = None
        for rel in releases:
            assets = rel.get("assets", [])
            deb_asset = next((a for a in assets if fnmatch.fnmatch(a["name"], pattern)), None)
            if deb_asset is None:
                continue

            checksum_map: dict[str, str] = {}
            if checksum_name:
                cs_asset = next((a for a in assets if a["name"] == checksum_name), None)
                if cs_asset is not None:
                    cs_raw = curl_get(cs_asset["browser_download_url"]).decode("utf-8", errors="replace")
                    checksum_map = parse_checksums(cs_raw)

            dest_deb = target_dir / deb_asset["name"]
            print(f"[sync] Downloading {name} ({rel.get('tag_name')}): {deb_asset['name']}")
            curl_get(deb_asset["browser_download_url"], dest=dest_deb)

            actual_sha = sha256_file(dest_deb)
            if deb_asset["name"] in checksum_map:
                expected_sha = checksum_map[deb_asset["name"]]
                if actual_sha != expected_sha:
                    dest_deb.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"SHA256 mismatch for {deb_asset['name']}: expected {expected_sha}, got {actual_sha}"
                    )

            try:
                verify_deb_hygiene_and_abi(dest_deb, name)
                selected = (dest_deb, actual_sha)
                break
            except RuntimeError as exc:
                last_err = exc
                dest_deb.unlink(missing_ok=True)
                print(
                    f"[sync] Skipping {deb_asset['name']} ({rel.get('tag_name')}): {exc}; checking previous Jammy-compatible release..."
                )

        if selected is None:
            raise RuntimeError(
                f"No Jammy-compatible (GLIBC <= 2.35) release asset matching '{pattern}' in {repo}: {last_err}"
            )
        dest_deb, actual_sha = selected
        synced.append({"name": name, "file": dest_deb.name, "sha256": actual_sha, "source": repo})

    for spkg in manifest.get("static_packages", []):
        relpath = spkg["pool_relpath"]
        src_deb = STATIC_POOL_DIR / relpath
        if not src_deb.is_file():
            raise RuntimeError(f"Missing static .deb: {src_deb}")
        verify_deb_hygiene_and_abi(src_deb, spkg["name"])
        dest_deb = POOL_DIR / relpath
        dest_deb.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_deb, dest_deb)
        synced.append(
            {
                "name": spkg["name"],
                "file": dest_deb.name,
                "sha256": sha256_file(dest_deb),
                "source": "static",
            }
        )
        print(f"[sync] Copied static package {spkg['name']}: {dest_deb.name}")

    print(f"[sync] Verified {len(synced)} package(s) cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
