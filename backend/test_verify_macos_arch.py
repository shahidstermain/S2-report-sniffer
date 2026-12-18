"""Mach-O architecture guard used by the desktop build."""
import importlib.util
import struct
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify-macos-arch.py"
_spec = importlib.util.spec_from_file_location("verify_macos_arch", _SCRIPT)
verify = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify)

ARM64 = 0x0100000C
X86_64 = 0x01000007


def _thin(path: Path, cputype: int) -> Path:
    path.write_bytes(struct.pack("<II", verify.MH_MAGIC_64, cputype) + b"\0" * 24)
    return path


def _fat(path: Path, *cputypes: int) -> Path:
    body = struct.pack(">II", verify.FAT_MAGIC, len(cputypes))
    for cputype in cputypes:
        body += struct.pack(">IIIII", cputype, 0, 4096, 64, 12)
    path.write_bytes(body + b"\0" * 64)
    return path


def test_thin_arm64_passes(tmp_path):
    _thin(tmp_path / "backend", ARM64)
    assert verify.main([str(tmp_path), "--arch", "arm64", "--quiet"]) == 0


def test_thin_x86_64_is_rejected_for_arm64(tmp_path):
    _thin(tmp_path / "ok", ARM64)
    _thin(tmp_path / "bad.dylib", X86_64)
    assert verify.main([str(tmp_path), "--arch", "arm64", "--quiet"]) == 1


def test_universal_binary_is_rejected_even_when_it_contains_arm64(tmp_path):
    _fat(tmp_path / "universal", ARM64, X86_64)
    assert verify.macho_archs(tmp_path / "universal") == ["arm64", "x86_64"]
    assert verify.main([str(tmp_path), "--arch", "arm64", "--quiet"]) == 1


def test_empty_scan_is_a_failure_not_a_success(tmp_path):
    (tmp_path / "notes.txt").write_text("not a binary")
    assert verify.main([str(tmp_path), "--quiet"]) == 1


def test_java_class_header_is_not_mistaken_for_fat_macho(tmp_path):
    (tmp_path / "Thing.class").write_bytes(bytes.fromhex("cafebabe00000034") + b"\0" * 32)
    assert verify.macho_archs(tmp_path / "Thing.class") is None


@pytest.mark.parametrize("argv", [["--arch", "mips"], ["does-not-exist"]])
def test_usage_errors_exit_2(tmp_path, argv):
    args = [str(tmp_path / "x")] if argv == ["--arch", "mips"] else argv
    if argv == ["--arch", "mips"]:
        (tmp_path / "x").write_bytes(b"")
        args = [str(tmp_path / "x"), "--arch", "mips"]
    assert verify.main(args) == 2
