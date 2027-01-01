#!/usr/bin/env python3
"""Shared ELF and linker checks for the Termux bionic port tools."""

import re
import subprocess
import sys
from pathlib import Path

GLIBC_LIBRARIES = (
    "libc.so.6",
    "libm.so.6",
    "libpthread.so.0",
    "libdl.so.2",
    "librt.so.1",
    "libresolv.so.2",
)
FORBIDDEN_LIBRARIES = GLIBC_LIBRARIES + ("libgcc_s.so.1",)
BIONIC_INTERPRETER = "/system/bin/linker64"
DENIAL_ENGINE_SYMBOLS = (
    "FlutterEngineGetProcAddresses",
    "DenialFlutterEngineRequestFrameForExternalTextures",
    "DenialFlutterEngineScheduleFrameForExternalTextures",
)


class VerifyError(Exception):
    """A verification check failed."""


def _run(command, label):
    try:
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as error:
        raise VerifyError(f"missing required command: {command[0]}") from error
    return result


def verify_elf(path, label):
    path = Path(path)
    header_result = _run(["readelf", "-h", str(path)], label)
    if header_result.returncode != 0:
        raise VerifyError(f"cannot read ELF header: {label}: {path}")
    header = header_result.stdout
    if not re.search(r"Class:\s+ELF64\b", header):
        raise VerifyError(f"{label} is not ELF64: {path}")
    if not re.search(r"Machine:\s+AArch64\b", header):
        raise VerifyError(f"{label} is not AArch64: {path}")

    dynamic_result = _run(["readelf", "-d", str(path)], label)
    if dynamic_result.returncode != 0:
        raise VerifyError(f"cannot read {label} dynamic section: {path}")
    dynamic = dynamic_result.stdout
    needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", dynamic)
    forbidden = [name for name in needed if name in FORBIDDEN_LIBRARIES]
    glibc = [name for name in forbidden if name in GLIBC_LIBRARIES]
    if glibc:
        library_list = " ".join(f"[{name}]" for name in glibc)
        raise VerifyError(
            f"{label} depends on glibc libraries: {path} ({library_list})"
        )
    if "libgcc_s.so.1" in forbidden:
        raise VerifyError(f"{label} depends on libgcc_s.so.1: {path}")

    program_result = _run(["readelf", "-l", str(path)], label)
    if program_result.returncode != 0:
        raise VerifyError(f"cannot read {label} program headers: {path}")
    match = re.search(
        r"Requesting program interpreter:\s*(.*?)\]",
        program_result.stdout,
    )
    interpreter = match.group(1).strip() if match else ""
    if interpreter and interpreter != BIONIC_INTERPRETER:
        raise VerifyError(
            f"{label} interpreter is {interpreter}, expected "
            f"{BIONIC_INTERPRETER}: {path}"
        )


def verify_symbols(path, label, symbols):
    path = Path(path)
    result = _run(["nm", "-D", "--defined-only", str(path)], label)
    if result.returncode != 0:
        raise VerifyError(f"cannot read {label} dynamic symbols: {path}")
    defined = set()
    for line in result.stdout.splitlines():
        fields = line.split()
        if fields:
            defined.add(fields[-1])
    for symbol in symbols:
        if symbol not in defined:
            raise VerifyError(
                f"{label} missing required Denial export: {symbol}"
            )


def main(argv):
    if len(argv) < 3:
        sys.stderr.write(
            "usage: denial_termux_elf.py elf LABEL FILE\n"
            "       denial_termux_elf.py symbols LABEL FILE SYMBOL...\n"
        )
        return 2
    command, label, path = argv[0], argv[1], argv[2]
    try:
        if command == "elf" and len(argv) == 3:
            verify_elf(path, label)
        elif command == "symbols" and len(argv) >= 4:
            verify_symbols(path, label, argv[3:])
        else:
            sys.stderr.write("denial_termux_elf.py: invalid arguments\n")
            return 2
    except VerifyError as error:
        sys.stderr.write(f"denial-termux: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
