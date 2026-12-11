#!/usr/bin/env python3
"""Build a signed apt repository from .deb files.

    build-repo.py OUTPUT_DIR PACKAGE.deb... [--key FINGERPRINT]

Writes OUTPUT_DIR/pool/... and OUTPUT_DIR/dists/stable/..., the layout apt
expects for

    deb [signed-by=...] <url> stable main

With --key, signs the Release file with that GnuPG key (InRelease and
Release.gpg). Needs only Python, dpkg-deb and, for signing, gpg.
"""
from __future__ import annotations

import argparse
import email.utils
import gzip
import hashlib
import shutil
import subprocess
import time
from pathlib import Path

SUITE, COMPONENT = "stable", "main"
# Architecture "all" packages are listed for every architecture, so apt on
# any machine finds them without a notice about unsupported architectures.
ARCHITECTURES = ("amd64", "arm64", "armhf", "i386", "ppc64el", "riscv64", "s390x")


def _digests(data):
    return {name: hashlib.new(name, data).hexdigest() for name in ("md5", "sha256")}


def _stanza(deb, pool_path):
    control = subprocess.run(["dpkg-deb", "-f", str(deb)], check=True,
                             capture_output=True, text=True).stdout.rstrip("\n")
    data = deb.read_bytes()
    sums = _digests(data)
    return (f"{control}\nFilename: {pool_path}\nSize: {len(data)}\n"
            f"MD5sum: {sums['md5']}\nSHA256: {sums['sha256']}\n")


def build(output, debs, key=None, date=None):
    output = Path(output)
    if output.exists():
        shutil.rmtree(output)
    stanzas = []
    for deb in sorted(map(Path, debs)):
        name = subprocess.run(["dpkg-deb", "-f", str(deb), "Package"], check=True,
                              capture_output=True, text=True).stdout.strip()
        pool = Path("pool", COMPONENT, name[0], name, deb.name)
        (output / pool).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(deb, output / pool)
        stanzas.append(_stanza(deb, pool.as_posix()))
    packages = "\n".join(stanzas).encode()

    dist = output / "dists" / SUITE
    indexes = {}
    for arch in ("all",) + ARCHITECTURES:
        folder = Path(COMPONENT, f"binary-{arch}")
        (dist / folder).mkdir(parents=True)
        compressed = gzip.compress(packages, mtime=0)
        for file, data in (("Packages", packages), ("Packages.gz", compressed)):
            (dist / folder / file).write_bytes(data)
            indexes[(folder / file).as_posix()] = data

    when = email.utils.formatdate(date if date is not None else time.time(), usegmt=True)
    lines = [
        "Origin: HelloShard", "Label: HelloShard", f"Suite: {SUITE}",
        f"Codename: {SUITE}", f"Date: {when}",
        f"Architectures: all {' '.join(ARCHITECTURES)}",
        f"Components: {COMPONENT}",
        "Description: HelloShard for Ubuntu",
    ]
    for field, algorithm in (("MD5Sum", "md5"), ("SHA256", "sha256")):
        lines.append(f"{field}:")
        for path, data in sorted(indexes.items()):
            lines.append(f" {_digests(data)[algorithm]} {len(data):>8} {path}")
    release = dist / "Release"
    release.write_text("\n".join(lines) + "\n")

    if key:
        base = ["gpg", "--batch", "--yes", "--local-user", key, "--digest-algo", "SHA512"]
        subprocess.run(base + ["--clearsign", "-o", str(dist / "InRelease"), str(release)],
                       check=True)
        subprocess.run(base + ["--armor", "--detach-sign", "-o", str(dist / "Release.gpg"),
                               str(release)], check=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output")
    parser.add_argument("debs", nargs="+")
    parser.add_argument("--key", help="GnuPG key to sign the repository with")
    args = parser.parse_args()
    build(args.output, args.debs, args.key)
    print(f"Built {args.output}")


if __name__ == "__main__":
    main()
