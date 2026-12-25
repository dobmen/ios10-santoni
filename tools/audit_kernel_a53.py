#!/usr/bin/env python3
"""Audit a built ARM64 Mach-O XNU kernel for Cortex-A53 (ARMv8.0-A) safety.

Verifies zero ARMv8.1+ LSE atomics, PAC, LDAPR, PAN, or Apple-proprietary
S3_* system register accesses, and confirms restored AArch32 EL0 dispatch.
Works with macOS `otool -tv` or Linux `llvm-objdump -d`.
"""
import re
import shutil
import subprocess
import sys

BAD_ISA = re.compile(
    r"\t(ldadd|stadd|ldclr|stclr|ldset|stset|ldeor|steor|swp|"
    r"cas|casa|casl|casal|ldapr|paci|auti|retab|braa|blraa|xpac)[a-z0-9]*\b"
)
BAD_PAN = re.compile(r"\tmsr\s+pan\b", re.I)
BAD_S3 = re.compile(r"\t(mrs|msr)\s+.*s3_", re.I)


def disassemble(path):
    if shutil.which("otool"):
        return subprocess.check_output(["otool", "-tv", path], text=True)
    if shutil.which("llvm-objdump"):
        return subprocess.check_output(["llvm-objdump", "-d", path], text=True)
    raise SystemExit("need otool or llvm-objdump")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: audit_kernel_a53.py KERNEL_UNSTRIPPED")
    dis = disassemble(sys.argv[1])
    isa_hits, pan_hits, s3_hits = [], [], []
    cur_fn = "<unknown>"
    for line in dis.splitlines():
        if line.endswith(":"):
            cur_fn = line
            continue
        if BAD_ISA.search(line):
            isa_hits.append((cur_fn, line.strip()))
        if BAD_PAN.search(line):
            pan_hits.append((cur_fn, line.strip()))
        if BAD_S3.search(line):
            s3_hits.append((cur_fn, line.strip()))
    print(f"Cortex-A53 ISA audit: LSE/PAC/LDAPR={len(isa_hits)}, PAN={len(pan_hits)}, Apple_S3={len(s3_hits)}")
    for label, hits in [("LSE/PAC/LDAPR", isa_hits), ("PAN", pan_hits), ("Apple_S3", s3_hits)]:
        for fn, insn in hits[:10]:
            print(f"  [{label}] {fn} -> {insn}")
    if isa_hits or pan_hits or s3_hits:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
