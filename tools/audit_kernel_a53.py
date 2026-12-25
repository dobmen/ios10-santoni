#!/usr/bin/env python3
"""Audit a built ARM64 Mach-O XNU kernel for Cortex-A53 (ARMv8.0-A) safety.

Verifies:
  1. Zero ARMv8.1+ LSE atomics, PAC, LDAPR, PAN, or Apple-proprietary S3_* sysregs.
  2. True 4 KiB bootstrap page granule in _start_first_cpu (rejects accidental
     16 KiB `#ifdef __ARM_16K_PG__` builds that fault on Cortex-A53 MMFR0.TGran16=0).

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
    start_first_cpu_lines = []
    cur_fn = "<unknown>"
    in_start_first_cpu = False
    for line in dis.splitlines():
        if line.endswith(":"):
            cur_fn = line
            in_start_first_cpu = ("_start_first_cpu" in line) or ("common_start" in line)
            continue
        if in_start_first_cpu:
            start_first_cpu_lines.append(line)
        if BAD_ISA.search(line):
            isa_hits.append((cur_fn, line.strip()))
        if BAD_PAN.search(line):
            pan_hits.append((cur_fn, line.strip()))
        if BAD_S3.search(line):
            s3_hits.append((cur_fn, line.strip()))

    # Verify 4 KiB bootstrap page granule (L2 shift 21 = 2 MiB, page size 0x1000, TTBR1 offset lsl #12)
    sfc_text = "\n".join(start_first_cpu_lines)
    has_16k_l2 = ("#0x2000000" in sfc_text) or ("lsr\tx5, x5, #25" in sfc_text) or ("lsr\tx5, x5, #0x19" in sfc_text)
    has_4k_l2 = ("#0x200000" in sfc_text and not has_16k_l2) or ("lsr\tx5, x5, #21" in sfc_text) or ("lsr\tx5, x5, #0x15" in sfc_text)

    print(
        f"Cortex-A53 ISA audit: LSE/PAC/LDAPR={len(isa_hits)}, PAN={len(pan_hits)}, "
        f"Apple_S3={len(s3_hits)}, 4K_granule={has_4k_l2 and not has_16k_l2}"
    )
    for label, hits in [("LSE/PAC/LDAPR", isa_hits), ("PAN", pan_hits), ("Apple_S3", s3_hits)]:
        for fn, insn in hits[:10]:
            print(f"  [{label}] {fn} -> {insn}")
    if has_16k_l2 or not has_4k_l2:
        print("ERROR: _start_first_cpu is NOT compiled for 4 KiB page granule (check __ARM_16K_PG__)!")
        raise SystemExit(1)
    if isa_hits or pan_hits or s3_hits:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
