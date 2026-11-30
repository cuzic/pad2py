"""Copy the dotrec 0100 source into a new directory and apply the verified N5 patches."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


def verify(root, expected):
    mismatches = [
        name
        for name, digest in expected.items()
        if not (root / name).is_file()
        or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
    ]
    if mismatches:
        raise ValueError(f"SHA-256 mismatch in {root}: {', '.join(mismatches)}")


def copy_worktree(source, destination):
    prefix = subprocess.check_output(
        ["git", "-C", source, "rev-parse", "--show-prefix"], text=True
    ).strip()
    if prefix:
        raise ValueError("Source must be the root of the dotrec 0100 worktree")
    names = subprocess.check_output(
        ["git", "-C", source, "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    )
    destination.mkdir()
    for name in sorted(set(names.split(b"\0")) - {b""}):
        relative = Path(os.fsdecode(name))
        original = source / relative
        if not original.is_symlink() and not original.is_file():
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, target, follow_symlinks=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Root of the dotrec 0100 worktree")
    parser.add_argument("destination", type=Path, help="New directory outside the worktree")
    args = parser.parse_args()
    source = args.source.resolve()
    destination = args.destination.absolute()
    gauntlet = Path(__file__).resolve().parent
    manifest = json.loads((gauntlet / "dotrec-n5-stack.json").read_bytes())

    if destination.exists() or destination.is_symlink() or destination.resolve().is_relative_to(source):
        parser.error("Destination must be a new directory outside the source worktree")
    try:
        verify(gauntlet, manifest["patches"])
        verify(source, manifest["source_sha256"])
        copy_worktree(source, destination)
        verify(destination, manifest["source_sha256"])
        for name in manifest["patches"]:
            command = ["git", "-C", destination, "apply", "--no-index"]
            subprocess.run([*command, "--check", gauntlet / name], check=True)
            subprocess.run([*command, gauntlet / name], check=True)
        verify(destination, manifest["candidate_sha256"])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified {len(manifest['patches'])} patches in {destination}")


if __name__ == "__main__":
    main()
