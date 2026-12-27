#!/usr/bin/env python3
"""Build the Apple Device Tree (ADT) for iOS 10.3.3 (iPhone 6s / N71AP) on
Xiaomi Redmi 4X (santoni, Qualcomm MSM8937 / MSM8940, Cortex-A53).

Combines the real iPhone 6s (N71AP) identity and /product properties from
resources/n71ap.adt (extracted from iPhone_4.7_10.3.3_14G60_Restore.ipsw)
with santoni's verified hardware MMIO layout (QGIC2, 24bpp simplefb, SDCC1
eMMC 5.1, 8x Cortex-A53 @ 19.2 MHz timebase).

Usage:  mkadt.py OUT.adt [--dump] [--qemu] [--native]
"""
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402

# Kernel-managed RAM: strictly above Qualcomm XPU carve-outs (ending at 0x92280000)
PHYS_BASE = 0x98000000
MEM_SIZE = 0x28000000  # 640 MiB safe budget
# /arm-io children are relative to this; must be non-zero for pe_arm_get_soc_base_phys()
SOC_BASE = 0x01000000

# Qualcomm MSM8937 / MSM8940 QGIC2 (GICv2)
GICD, GICD_SIZE = 0x0b000000, 0x1000
GICC, GICC_SIZE = 0x0b002000, 0x1000
# Continuous splash simplefb left lit by Qualcomm LK/ABL (720x1280 24-bit BGR)
FB, FB_SIZE = 0x90001000, 720 * 1280 * 3
FB_W, FB_H, FB_STRIDE = 720, 1280, 720 * 3
SANTONI_ECID = 0x53414e544f4e4910  # 'SANTONI' + 0x10 (iOS 10), synthetic
TIMEBASE = 19200000
VTIMER_INTID = 20

# QEMU virt (-M virt,gic-version=2 -cpu cortex-a53)
QEMU_GICD, QEMU_GICC, QEMU_TIMEBASE = 0x08000000, 0x08010000, 62500000
QEMU_VTIMER_INTID = 27

BOOT_MANIFEST_HASH = hashlib.sha384(b"santoni ios10.3.3 boot manifest").digest()

# Real iPhone 6s (N71AP) ADT extracted via tools/extract_im4p_adt.py
N71AP_ADT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../resources/n71ap.adt")


def n71ap_product(path=N71AP_ADT):
    """Extract /product properties from the real iPhone 6s (N71AP) device tree,
    omitting syscfg placeholder flags and bookkeeping fields."""
    if not os.path.exists(path):
        print(f"warning: {path} missing, building ADT without /product node", file=sys.stderr)
        return None
    root, _ = adt.parse(open(path, "rb").read())
    for c in root.children:
        if dict((k, v) for k, f, v in c.props).get("name") == b"product\0":
            return [(k, v) for k, f, v in c.props if not f and k not in ("name", "AAPL,phandle")]
    raise SystemExit(f"{path}: no /product node")


u32 = lambda *v: struct.pack("<%dI" % len(v), *v)
u64 = lambda *v: struct.pack("<%dQ" % len(v), *v)
cstr = lambda s: s.encode() + b"\0"


def node(name, props=(), children=()):
    n = adt.Node()
    n.props = [("name", 0, cstr(name))] + [(k, 0, v) for k, v in props]
    n.children = list(children)
    return n


def build(seed=None, qemu=False, native=True):
    """Build the Santoni + iPhone 6s (N71AP) Apple Device Tree."""
    phys_base, mem_size = PHYS_BASE, MEM_SIZE
    gicd, gicc, timebase = (QEMU_GICD, QEMU_GICC, QEMU_TIMEBASE) if qemu else (GICD, GICC, TIMEBASE)
    seed = seed if seed is not None else os.urandom(64)
    phandle = iter(range(1, 1000))
    ph = lambda: ("AAPL,phandle", u32(next(phandle)))

    chosen = node("chosen", [
        ph(),
        ("dram-base", u64(phys_base)),
        ("dram-size", u64(mem_size)),
        ("random-seed", seed),
        ("debug-enabled", u32(1)),
        ("firmware-version", cstr("santoni-ios10-shim")),
        ("system-firmware-version", cstr("santoni-ios10-shim")),
        ("boot-manifest-hash", BOOT_MANIFEST_HASH),
        ("crypto-hash-method", cstr("sha2-384")),
        # Santoni 720x1280 @2x (close to iPhone 6s 750x1334 @2x)
        ("display-scale", u32(2)),
        # Synthetic ECID + Apple A9 (S8000, chip-id 0x8000, board-id 0x04 N71AP) expected by iPhone 6s iOS 10.3.3
        ("unique-chip-id", struct.pack("<Q", SANTONI_ECID)),
        ("die-id", struct.pack("<Q", SANTONI_ECID)),
        ("boot-nonce", struct.pack("<Q", 0x1122334455667788)),
        ("chip-id", u32(0x8000)),
        ("board-id", u32(0x04)),
        # Dev-fused security status tuple so MobileGestalt ShouldHactivate & mobileactivationd Hactivation succeed without SEP
        ("certificate-production-status", u32(0)),
        ("effective-production-status-ap", u32(0)),
        ("effective-production-status-sep", u32(0)),
        ("certificate-security-mode", u32(1)),
        ("effective-security-mode-ap", u32(1)),
        ("effective-security-mode-sep", u32(1)),
        ("development-cert", u32(1)),
        ("production-cert", u32(0)),
        ("secure-boot", u32(0)),
        ("image4-supported", b""),
        ("mix-n-match-prevention-status", u32(0)),
        # Synthetic locally-administered MAC addresses so MobileGestalt
        # resolves WMac/BMac/EMac immediately from IODeviceTree:/chosen
        # instead of blocking forever waiting for IONetworkController.
        ("mac-address-wifi0", bytes([0x02, 0x53, 0x41, 0x4e, 0x54, 0x01])),
        ("mac-address-bluetooth0", bytes([0x02, 0x53, 0x41, 0x4e, 0x54, 0x02])),
        ("mac-address-ethernet0", bytes([0x02, 0x53, 0x41, 0x4e, 0x54, 0x03])),
        ("software-behavior", b"\x00" * 16),
    ], [
        node("memory-map", [ph()]),
    ])

    # Qualcomm MSM8937 / MSM8940 Octa-core Cortex-A53
    # LK boots on Cluster 1 Core 0 (MPIDR 0x100); list Cluster 1 first as cpu0-cpu3.
    cpu_phys_ids = [0x100, 0x101, 0x102, 0x103, 0x000, 0x001, 0x002, 0x003]
    cpu_nodes = []
    for i, phys_id in enumerate(cpu_phys_ids):
        cluster = phys_id >> 8
        core = phys_id & 3
        clk = 1401600000 if cluster == 1 else 1094400000
        state = "running" if phys_id == 0x100 else "stopped"
        cn = node(f"cpu{i}", [
            ph(),
            ("device_type", cstr("cpu")),
            ("compatible", cstr("arm,cortex-a53") + cstr("ARM,v8")),
            ("reg", u32(phys_id)),
            ("cpu-id", u32(i)),
            ("cluster-id", u32(cluster)),
            ("cluster-core-id", u32(core)),
            ("state", cstr(state)),
            ("timebase-frequency", u32(timebase)),
            ("clock-frequency", u32(clk)),
            ("bus-frequency", u32(100000000)),
            ("memory-frequency", u32(933000000)),
            ("peripheral-frequency", u32(timebase)),
            ("fixed-frequency", u32(timebase)),
        ])
        cpu_nodes.append(cn)
    cpus = node("cpus", [ph(), ("#address-cells", u32(1)), ("#size-cells", u32(0))], cpu_nodes)

    gic = node("gic", [
        ph(),
        ("compatible", cstr("qcom,msm-qgic2") + cstr("arm,gic-400")),
        ("interrupt-controller", cstr("master")),
        ("#interrupt-cells", u32(3)),
        ("virtual-timer-intid", u32(QEMU_VTIMER_INTID if qemu else VTIMER_INTID)),
        ("reg", u64(gicd - SOC_BASE, GICD_SIZE, gicc - SOC_BASE, GICC_SIZE)),
    ])
    arm_io = node("arm-io", [
        ph(),
        ("device_type", cstr("santoni-io")),
        ("compatible", cstr("santoni-io") + cstr("sweet-io") + cstr("arm-io")),
        ("#address-cells", u32(2)),
        ("#size-cells", u32(2)),
        ("ranges", u64(0, SOC_BASE, 0x100000000 - SOC_BASE)),
    ], [
        gic,
        node("wdt", [ph(), ("no-pmu", u32(1))]),
        node("wlan", [
            ph(),
            ("device_type", cstr("wlan")),
            ("compatible", cstr("qcom,wcn3680")),
            ("local-mac-address", bytes([0x02, 0x53, 0x41, 0x4e, 0x54, 0x01])),
        ]),
        node("disp0", [
            ph(),
            ("device_type", cstr("display-subsystem")),
            ("compatible", cstr("sweet,display")),
            ("canvas-width", u32(720 if native else 750)),
            ("canvas-height", u32(1280 if native else 1334)),
        ]),
    ])

    fbcon = node("sweet-fbcon", [
        ph(),
        ("reg", u64(FB, FB_SIZE)),
        ("width", u32(FB_W)),
        ("height", u32(FB_H)),
        ("stride", u32(FB_STRIDE)),
        ("depth", u32(24)),
    ])

    sdhci = node("santoni-sdhci", [
        ph(),
        ("compatible", cstr("qcom,sdhci-msm-v4") + cstr("generic-sdhci")),
        ("device_type", cstr("sdhci")),
        ("reg", u64(0x07824000, 0x1000)),
        ("hc-reg", u64(0x07824900, 0x500)),
        ("bus-width", u32(8)),
        ("non-removable", b""),
    ])

    defaults = node("defaults", [ph(), ("no-effaceable-storage", u32(1))])

    # iPhone 6s has a physical Home button (home-button-type = 1)
    buttons = node("buttons", [
        ph(),
        ("button-names", cstr("volup") + cstr("voldown") + cstr("hold") + cstr("home")),
        ("home-button-type", u32(1)),
        ("opposed-power-vol-buttons", u32(1)),
    ])

    product_props = n71ap_product()
    if product_props:
        product_props = [
            (k, cstr("sRGB") if k == "artwork-display-gamut" else v)
            for k, v in product_props
        ]
    product = [node("product", [ph()] + product_props)] if product_props else []

    return node("device-tree", [
        ph(),
        ("compatible",
         cstr("N71AP") + cstr("iPhone8,1") + cstr("xiaomi,santoni") +
         cstr("qcom,msm8937") + cstr("AppleARM")),
        ("model", cstr("iPhone8,1")),
        ("target-type", cstr("N71")),
        ("target-sub-type", cstr("N71AP")),
        ("manufacturer", cstr("Apple Inc.")),
        ("serial-number", cstr("SANTONI1033")),
        ("mlb-serial-number", cstr("SANTONI1033MLB001")),
        ("model-number", cstr("MKQJ2")),
        ("regulatory-model-number", cstr("A1688")),
        ("region-info", cstr("LL/A")),
        ("#address-cells", u32(2)),
        ("#size-cells", u32(2)),
        ("clock-frequency", u32(timebase)),
        ("timebase-frequency", u32(timebase)),
    ], [chosen, cpus, arm_io, fbcon, sdhci, defaults, buttons] + product)


def main():
    args = sys.argv[1:]
    dump = "--dump" in args
    qemu = "--qemu" in args
    native = "--native" in args or "--iphone6s-canvas" not in args
    pos = [a for a in args if not a.startswith("--")]
    if not pos:
        print("Usage: mkadt.py OUT.adt [--dump] [--qemu] [--native|--iphone6s-canvas]", file=sys.stderr)
        sys.exit(2)
    out = pos[0]
    root = build(qemu=qemu, native=native)
    blob = adt.serialize(root)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as f:
        f.write(blob)
    print(f"wrote {out} ({len(blob)} bytes, qemu={qemu}, native={native})")
    if dump:
        parsed, _ = adt.parse(blob)
        adt.dump(parsed)


if __name__ == "__main__":
    main()
