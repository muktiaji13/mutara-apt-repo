#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds signed MutaraOS APT metadata (dists/stable & dists/jammy) and publishes ./site/."""

from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "packages.json"
POOL_DIR = ROOT / "pool"
SITE_DIR = ROOT / "site"


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return res.stdout


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    origin = manifest.get("apt_origin", "MutaraOS")
    label = manifest.get("apt_label", "Mutara Official APT Repository")
    codenames = manifest.get("apt_codenames", ["stable", "jammy"])
    components = manifest.get("apt_components", ["main"])
    arches = manifest.get("architectures", ["amd64"])

    if not POOL_DIR.exists():
        raise RuntimeError(f"Pool directory missing: {POOL_DIR}")

    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(POOL_DIR, SITE_DIR / "pool")

    gpg_env = os.environ.copy()
    gpg_home = gpg_env.get("GNUPGHOME", "").strip()
    if not gpg_home:
        raise RuntimeError("GNUPGHOME must point to the Mutara signing keyring directory.")

    key_fp = run(["gpg", "--list-secret-keys", "--with-colons"], env=gpg_env)
    fpr = ""
    for line in key_fp.splitlines():
        if line.startswith("fpr:"):
            fpr = line.split(":")[9]
            break
    if not fpr:
        raise RuntimeError("No secret GPG key found in GNUPGHOME.")

    keyring_out = SITE_DIR / "mutara-archive-keyring.gpg"
    subprocess.run(
        ["gpg", "--batch", "--yes", "--output", str(keyring_out), "--export", fpr],
        env=gpg_env,
        check=True,
    )
    shutil.copy2(keyring_out, ROOT / "mutara-archive-keyring.gpg")

    for codename in codenames:
        dist_root = SITE_DIR / "dists" / codename
        for comp in components:
            for arch in arches:
                bin_dir = dist_root / comp / f"binary-{arch}"
                bin_dir.mkdir(parents=True, exist_ok=True)
                packages_txt = run(
                    ["dpkg-scanpackages", "--multiversion", f"pool/{comp}", "/dev/null"],
                    cwd=SITE_DIR,
                )
                # Ensure zero forbidden branding ever enters Packages index
                if "aland" in packages_txt.lower():
                    raise RuntimeError("Forbidden reference detected in generated Packages index.")
                (bin_dir / "Packages").write_text(packages_txt, encoding="utf-8")
                with gzip.open(bin_dir / "Packages.gz", "wb") as gz:
                    gz.write(packages_txt.encode("utf-8"))

        rel_txt = run(
            [
                "apt-ftparchive",
                "-o", f"APT::FTPArchive::Release::Origin={origin}",
                "-o", f"APT::FTPArchive::Release::Label={label}",
                "-o", f"APT::FTPArchive::Release::Suite={codename}",
                "-o", f"APT::FTPArchive::Release::Codename={codename}",
                "-o", f"APT::FTPArchive::Release::Architectures={' '.join(arches)}",
                "-o", f"APT::FTPArchive::Release::Components={' '.join(components)}",
                "-o", "APT::FTPArchive::Release::Description=Official MutaraOS Jammy & Stable Software Packages",
                "release",
                str(dist_root.relative_to(SITE_DIR)),
            ],
            cwd=SITE_DIR,
        )
        release_path = dist_root / "Release"
        release_path.write_text(rel_txt, encoding="utf-8")

        inrelease_path = dist_root / "InRelease"
        release_gpg_path = dist_root / "Release.gpg"
        subprocess.run(
            [
                "gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
                "--passphrase", "", "--default-key", fpr,
                "--digest-algo", "SHA256", "--clearsign",
                "-o", str(inrelease_path), str(release_path),
            ],
            env=gpg_env,
            check=True,
        )
        subprocess.run(
            [
                "gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
                "--passphrase", "", "--default-key", fpr,
                "--digest-algo", "SHA256", "-abs",
                "-o", str(release_gpg_path), str(release_path),
            ],
            env=gpg_env,
            check=True,
        )

    for static_file in ("CNAME", "index.html", "install-repo.sh", "README.md"):
        src = ROOT / static_file
        if src.is_file():
            shutil.copy2(src, SITE_DIR / static_file)

    print(f"[build] Generated signed APT repository in {SITE_DIR} for codenames: {', '.join(codenames)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
