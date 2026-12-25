#!/usr/bin/env python3
"""Extract appended Qualcomm MSM8937/MSM8940 (santoni) DTBs from a stock
Redmi 4X boot.img or santoni TWRP recovery image into
resources/santoni_appended_dtbs.bin.

Qualcomm LK inspects offset 0x2c (_end) of the kernel Image for appended FDTs.
Without santoni_appended_dtbs.bin appended to shim/out/Image, fastboot boot
may fail with `dtb not found`.

Usage:
  python3 tools/extract_santoni_dtbs.py PATH_TO_BOOT_OR_TWRP.img [OUT.bin]
"""
import os
import struct
import sys


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Usage: extract_santoni_dtbs.py BOOT_OR_TWRP.img [OUT.bin]")
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "resources", "santoni_appended_dtbs.bin"
    )
    data = open(src, "rb").read()
    magic, ksize, kaddr, rsize, raddr, ssize, saddr, tags, psize, hdrver = struct.unpack_from("<8s9I", data, 0)
    if magic != b"ANDROID!":
        raise SystemExit(f"{src}: not an Android boot.img (magic={magic!r})")
    k = data[psize:psize + ksize]
    pos = 0
    first = None
    cnt = 0
    while True:
        idx = k.find(b"\xd0\x0d\xfe\xed", pos)
        if idx == -1:
            break
        if idx + 8 > len(k):
            break
        sz = struct.unpack_from(">I", k, idx + 4)[0]
        if 4096 <= sz <= 2 * 1024 * 1024 and idx + sz <= len(k):
            if first is None:
                first = idx
            cnt += 1
            pos = idx + sz
        else:
            pos = idx + 4
    if first is None:
        raise SystemExit(f"{src}: no appended FDT/DTB blobs found in kernel image")
    dtbs = k[first:]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "wb").write(dtbs)
    print(
        f"Extracted {cnt} appended DTBs ({len(dtbs)} bytes) -> {out} "
        f"[msm8937={b'msm8937' in dtbs}, msm8940={b'msm8940' in dtbs}, santoni={b'santoni' in dtbs}]"
    )


if __name__ == "__main__":
    main()
