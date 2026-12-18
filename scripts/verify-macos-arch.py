#!/usr/bin/env python3
"""Fail if any Mach-O file under a tree is not exactly the expected architecture.

Used by the desktop build as a guard so an x86_64 or universal binary can never
ride into an Apple Silicon (arm64) package unnoticed.

Usage:
    verify-macos-arch.py PATH [PATH ...] [--arch arm64] [--codesign] [--quiet]

Exit status is 0 when every Mach-O is exactly ``--arch``, 1 otherwise, 2 on
usage errors. Detection reads Mach-O headers directly (no ``file``/``lipo``).
"""
from __future__ import annotations

import argparse
import os
import struct
import subprocess
import sys
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
MH_CIGAM_64 = 0xCFFAEDFE
MH_MAGIC = 0xFEEDFACE
MH_CIGAM = 0xCEFAEDFE
FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF

CPU_TYPES = {
    0x01000007: "x86_64",
    0x0100000C: "arm64",
    0x00000007: "i386",
    0x0000000C: "arm",
}
ARCH_ALIASES = {"x64": "x86_64", "amd64": "x86_64", "aarch64": "arm64", "x86_64": "x86_64", "arm64": "arm64"}


def macho_archs(path: Path) -> list[str] | None:
    """Return the architectures in a Mach-O file, or None if it is not Mach-O."""
    try:
        with path.open("rb") as handle:
            head = handle.read(8)
            if len(head) < 8:
                return None
            magic_be = struct.unpack(">I", head[:4])[0]
            if magic_be in (FAT_MAGIC, FAT_MAGIC_64):
                count = struct.unpack(">I", head[4:8])[0]
                if not 1 <= count <= 8:  # Java class files share the 0xCAFEBABE magic.
                    return None
                entry = 32 if magic_be == FAT_MAGIC_64 else 20
                body = handle.read(entry * count)
                archs = []
                for index in range(count):
                    cputype = struct.unpack(">I", body[index * entry : index * entry + 4])[0]
                    archs.append(CPU_TYPES.get(cputype, f"cpu-0x{cputype:x}"))
                return archs
            magic_le = struct.unpack("<I", head[:4])[0]
            if magic_le in (MH_MAGIC_64, MH_MAGIC):
                cputype = struct.unpack("<I", head[4:8])[0]
                return [CPU_TYPES.get(cputype, f"cpu-0x{cputype:x}")]
            if magic_be in (MH_MAGIC_64, MH_MAGIC):
                cputype = struct.unpack(">I", head[4:8])[0]
                return [CPU_TYPES.get(cputype, f"cpu-0x{cputype:x}")]
    except OSError:
        return None
    return None


def iter_files(roots: list[Path]):
    for root in roots:
        if root.is_file():
            yield root
            continue
        for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                yield path


def codesign_ok(path: Path) -> tuple[bool, str]:
    result = subprocess.run(  # nosec B603 - fixed argv, system codesign
        ["/usr/bin/codesign", "--verify", "--strict", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0, (result.stderr or result.stdout).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--arch", default="arm64", help="expected architecture (arm64 or x86_64)")
    parser.add_argument("--codesign", action="store_true", help="also require a valid signature on each Mach-O")
    parser.add_argument("--quiet", action="store_true", help="print only failures and the summary")
    args = parser.parse_args(argv)

    expected = ARCH_ALIASES.get(args.arch.lower())
    if expected is None:
        print(f"Unsupported --arch {args.arch!r}", file=sys.stderr)
        return 2
    missing = [str(p) for p in args.paths if not p.exists()]
    if missing:
        print(f"Path not found: {', '.join(missing)}", file=sys.stderr)
        return 2

    total = 0
    bad: list[str] = []
    for path in sorted(iter_files(args.paths)):
        archs = macho_archs(path)
        if archs is None:
            continue
        total += 1
        problems = []
        if archs != [expected]:
            problems.append(f"arch={'+'.join(archs)} expected={expected}")
        if args.codesign:
            ok, detail = codesign_ok(path)
            if not ok:
                problems.append(f"codesign: {detail}")
        if problems:
            bad.append(f"{path}: {'; '.join(problems)}")
        elif not args.quiet:
            print(f"ok  {expected:7s} {path}")

    if total == 0:
        print("No Mach-O files found; refusing to treat an empty scan as success.", file=sys.stderr)
        return 1
    for line in bad:
        print(f"FAIL {line}", file=sys.stderr)
    print(f"{total} Mach-O file(s) scanned, {len(bad)} failure(s), expected {expected} only.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
