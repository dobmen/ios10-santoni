#!/usr/bin/env bash
# Host validation & contract test suite for ios10-santoni (XNU 4570.1.46 + iOS 10.3.3).
set -euo pipefail

cd "$(dirname "$0")/.."
CC="${HOST_CC:-${CC:-clang}}"
OUT="${OUT_DIR:-out}"
mkdir -p "$OUT"

echo "== 1. Unified diff integrity (all xnu/patches) =="
python3 tools/check_patch.py xnu/patches/*.patch

echo "== 2. AArch32 32-bit EL0 restoration contracts (0001 + 0002) =="
python3 tools/check_patch.py xnu/patches/0001-arm64-restore-aarch32-el0-vectors.patch -q \
	--added-contains 'osfmk/arm64/locore.s:Lel0_synchronous_vector_32:' \
	--added-contains 'osfmk/arm64/locore.s:Lel0_irq_vector_32:' \
	--added-contains 'osfmk/arm64/locore.s:Lel0_fiq_vector_32:' \
	--added-contains 'osfmk/arm64/locore.s:Lel0_serror_vector_32:' \
	--added-contains 'osfmk/arm64/locore.s:fleh_dispatch32:' \
	--added-contains 'osfmk/arm64/locore.s:Lexception_return_restore_registers32:' \
	--added-contains 'osfmk/arm64/locore.s:SS32_W0' \
	--added-contains 'osfmk/arm64/locore.s:NS32_Q0'
python3 tools/check_patch.py xnu/patches/0002-arm64-restore-aarch32-svc-and-exec.patch -q \
	--added-contains 'osfmk/arm64/sleh.c:case ESR_EC_SVC_32:' \
	--added-contains 'osfmk/arm64/sleh.c:saved_state32(state)->r[0] = (uint32_t)now;' \
	--added-contains 'osfmk/arm64/sleh.c:saved_state32(state)->r[0] = error;' \
	--added-contains 'osfmk/arm64/bsd_arm64.c:sizeof(uint32_t) * (reg_count - 7)' \
	--added-contains 'bsd/dev/arm/kern_machdep.c:#endif /* __arm64__ */'
echo "ok   AArch32 EL0 vectors, SVC_32, 32-bit return paths, and grade_binary verified"

echo "== 3. Santoni hardware & 4K dyld contracts (0003..0007) =="
python3 tools/check_patch.py xnu/patches/0003-santoni-machine-config-and-build.patch -q \
	--added-contains 'pexpert/pexpert/arm64/SANTONI.h:#define HAS_GIC_V3' \
	--added-contains 'config/MASTER.arm64.santoni:config_requires_u32_munging' \
	--added-contains 'pexpert/pexpert/arm64/boot.h:#define BOOT_LINE_LENGTH        608'
python3 tools/check_patch.py xnu/patches/0005-santoni-gicv2-rtclock.patch -q \
	--added-contains 'pexpert/arm/pe_identify_machine.c:santoni_vtimer_intid' \
	--added-contains 'osfmk/arm64/sleh.c:if (intid == santoni_vtimer_intid)'
python3 tools/check_patch.py xnu/patches/0006-santoni-sdhci-emmc-root.patch -q \
	--added-contains 'bsd/dev/santoni_sdhci.c:0xEDB88320u' \
	--added-contains 'iokit/bsddev/IOKitBSDInit.cpp:strcmp(rdBootVar, "emmcroot0") == 0'
python3 tools/check_patch.py xnu/patches/0007-santoni-4k-dyld-and-codesign.patch -q \
	--added-contains 'bsd/kern/ubc_subr.c:cd->pageSize != 14' \
	--added-contains 'bsd/kern/kern_cs.c:int disable_cs_enforcement = 1;'
echo "ok   Santoni machine config, QGIC2, SDHCI eMMC, and 4K/16K dyld patches verified"

echo "== 4. iPhone 6s (N71AP) + Santoni ADT round-trip verification =="
python3 tools/mkadt.py "$OUT/test-santoni-ios10.adt" --native
python3 tools/mkadt.py "$OUT/test-santoni-ios10-qemu.adt" --qemu --native
python3 - "$OUT/test-santoni-ios10.adt" "$OUT/test-santoni-ios10-qemu.adt" <<'PY'
import struct, sys
sys.path.insert(0, "tools")
import adt

def prop_map(n):
    return {k: v for k, _, v in n.props}

def find_child(n, name):
    for c in n.children:
        if prop_map(c).get("name") == name.encode() + b"\0":
            return c
    raise AssertionError(f"missing child {name}")

for path, expect_intid in [(sys.argv[1], 20), (sys.argv[2], 27)]:
    data = open(path, "rb").read()
    root, consumed = adt.parse(data)
    assert consumed == len(data), (consumed, len(data))
    rp = prop_map(root)
    assert rp["model"] == b"iPhone8,1\0", rp["model"]
    assert b"N71AP\0" in rp["compatible"]
    assert b"xiaomi,santoni\0" in rp["compatible"]
    chosen = prop_map(find_child(root, "chosen"))
    assert struct.unpack("<I", chosen["chip-id"])[0] == 0x8000
    buttons = prop_map(find_child(root, "buttons"))
    assert struct.unpack("<I", buttons["home-button-type"])[0] == 1
    gic = prop_map(find_child(find_child(root, "arm-io"), "gic"))
    assert struct.unpack("<I", gic["virtual-timer-intid"])[0] == expect_intid
print("ok   ADT verified: iPhone8,1 / N71AP / A9 chip-id 0x8000 / santoni QGIC2 (20 & 27)")
PY

echo "== 5. Build & verify 32-bit AArch32 EL0 PID 1 Mach-O probe (armv7s) =="
"$CC" -target armv7s-apple-ios10.3 -c tools/santoni-init32.S -o "$OUT/santoni-init32.o"
python3 tools/mkinit32.py "$OUT/santoni-init32.o" "$OUT/init32.macho"
python3 - "$OUT/init32.macho" <<'PY'
import struct, sys
b = open(sys.argv[1], "rb").read()
magic, cpu, cpusub, ftype, ncmds, _, flags = struct.unpack_from("<7I", b, 0)
assert magic == 0xFEEDFACE, hex(magic)
assert cpu == 12, cpu
assert cpusub == 11, cpusub
assert ftype == 2, ftype
assert (len(b) & 0xFFF) == 0, len(b)
print(f"ok   init32.macho verified: MH_MAGIC=0xfeedface armv7s static Mach-O ({len(b)} B)")
PY
echo "ok   All ios10-santoni host tests passed"
