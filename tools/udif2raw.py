#!/usr/bin/env python3
"""Pure-Python Apple UDIF (.dmg) to raw disk image extractor.

Converts unencrypted iOS 10.3.3 RootFS UDIF DMGs (such as 058-75017-062.dmg
from iPhone_4.7_10.3.3_14G60_Restore.ipsw) into raw HFS+ filesystem images
without requiring external dmg2img binaries.

Supports UDIF chunk types:
  0x00000000  Zero-fill
  0x00000001  Raw uncompressed
  0x00000002  Ignore / zero-fill
  0x80000005  zlib (UDZO)
  0x80000006  bzip2 (UDBZ)
  0x7FFFFFFE  Comment
  0xFFFFFFFF  End-of-table

Usage:
  udif2raw.py INPUT.dmg OUTPUT.raw [--info] [--partition NAME]
"""
import argparse
import bz2
import os
import plistlib
import struct
import sys
import zlib

KOLY_FMT = ">4sIIIQQQ16sIIQQ128sII128sQQI120sII128sQQQQ"
KOLY_SIZE = 512
MISH_HDR_FMT = ">4sIQQQQQII128sI"
MISH_HDR_SIZE = 204
CHUNK_FMT = ">IIQQQQ"
CHUNK_SIZE = 40


def parse_koly(f):
    f.seek(-KOLY_SIZE, os.SEEK_END)
    raw = f.read(KOLY_SIZE)
    if len(raw) != KOLY_SIZE or raw[:4] != b"koly":
        raise ValueError("Not a UDIF DMG (missing 'koly' trailer)")
    version = struct.unpack(">I", raw[4:8])[0]
    header_size = struct.unpack(">I", raw[8:12])[0]
    data_fork_off, data_fork_len = struct.unpack(">QQ", raw[24:40])
    xml_off, xml_len = struct.unpack(">QQ", raw[216:232])
    sector_count = struct.unpack(">Q", raw[492:500])[0]
    return {
        "version": version,
        "header_size": header_size,
        "data_fork_off": data_fork_off,
        "data_fork_len": data_fork_len,
        "xml_off": xml_off,
        "xml_len": xml_len,
        "sector_count": sector_count,
    }


def parse_blkx(f, koly):
    f.seek(koly["xml_off"])
    xml_bytes = f.read(koly["xml_len"])
    pl = plistlib.loads(xml_bytes)
    rf = pl.get("resource-fork", {})
    blkx = rf.get("blkx", [])
    partitions = []
    for entry in blkx:
        name = entry.get("Name", entry.get("CFName", ""))
        mish = entry["Data"]
        if len(mish) < MISH_HDR_SIZE or mish[:4] != b"mish":
            continue
        first_sector, sector_count, data_start = struct.unpack(">QQQ", mish[8:32])
        nchunks = struct.unpack(">I", mish[200:204])[0]
        chunks = []
        off = 204
        for _ in range(nchunks):
            if off + CHUNK_SIZE > len(mish):
                break
            ctype, reserved, sec_off, sec_cnt, comp_off, comp_len = struct.unpack(
                CHUNK_FMT, mish[off:off + CHUNK_SIZE]
            )
            off += CHUNK_SIZE
            chunks.append((ctype, sec_off, sec_cnt, comp_off, comp_len))
        partitions.append({
            "name": name,
            "first_sector": first_sector,
            "sector_count": sector_count,
            "data_start": data_start,
            "chunks": chunks,
        })
    return partitions


def extract_partition(f, part, out_path):
    total_bytes = part["sector_count"] * 512
    data_start = part["data_start"]
    with open(out_path, "wb") as out:
        out.truncate(total_bytes)
        written = 0
        for ctype, sec_off, sec_cnt, comp_off, comp_len in part["chunks"]:
            if ctype in (0xFFFFFFFF, 0x7FFFFFFE):
                continue
            byte_off = sec_off * 512
            byte_len = sec_cnt * 512
            if ctype in (0x00000000, 0x00000002):
                continue
            f.seek(data_start + comp_off)
            raw = f.read(comp_len)
            if ctype == 0x00000001:
                dec = raw
            elif ctype == 0x80000005:
                dec = zlib.decompress(raw)
            elif ctype == 0x80000006:
                dec = bz2.decompress(raw)
            else:
                raise NotImplementedError(f"Unsupported UDIF chunk type 0x{ctype:08x}")
            if len(dec) != byte_len:
                raise ValueError(
                    f"Decompressed chunk size mismatch: got {len(dec)}, expected {byte_len}"
                )
            out.seek(byte_off)
            out.write(dec)
            written += len(dec)
    return total_bytes, written


def main():
    ap = argparse.ArgumentParser(description="Convert Apple UDIF DMG to raw HFS+ image")
    ap.add_argument("input", help="Input .dmg file")
    ap.add_argument("output", nargs="?", help="Output raw .img file")
    ap.add_argument("--info", action="store_true", help="List UDIF partitions and exit")
    ap.add_argument("--partition", default=None, help="Substring of partition name to extract (default: Apple_HFS)")
    args = ap.parse_args()

    with open(args.input, "rb") as f:
        koly = parse_koly(f)
        parts = parse_blkx(f, koly)
        if args.info or not args.output:
            print(f"UDIF v{koly['version']} sectors={koly['sector_count']} ({koly['sector_count']*512/1024/1024:.1f} MiB)")
            for i, p in enumerate(parts):
                types = sorted({f"0x{c[0]:08x}" for c in p["chunks"] if c[0] not in (0xFFFFFFFF, 0x7FFFFFFE)})
                print(f"  [{i}] {p['name']!r:40s} start={p['first_sector']:8d} count={p['sector_count']:8d} "
                      f"({p['sector_count']*512/1024/1024:7.1f} MiB) chunks={len(p['chunks'])} types={types}")
            return

        target = None
        if args.partition:
            for p in parts:
                if args.partition.lower() in p["name"].lower():
                    target = p
                    break
        else:
            for p in parts:
                low = p["name"].lower()
                if "7c3457ef-0000-11aa-aa11-00306543ecac" in low or "apple_hfs" in low or "hfs" in low:
                    target = p
                    break
            if target is None:
                target = max(parts, key=lambda p: p["sector_count"])

        if target is None:
            raise SystemExit("No matching partition found in UDIF DMG")

        print(f"Extracting partition {target['name']!r} ({target['sector_count']*512/1024/1024:.1f} MiB) -> {args.output}")
        total, written = extract_partition(f, target, args.output)
        print(f"Done: total={total} bytes, non-zero written={written} bytes")


if __name__ == "__main__":
    main()
