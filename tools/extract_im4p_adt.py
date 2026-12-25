#!/usr/bin/env python3
"""Extract the raw Apple Device Tree (ADT) payload from an IM4P file or IPSW.

iOS 10.3.3 iPhone 6s (iPhone8,1) DeviceTree.n71ap.im4p is an ASN.1 DER
SEQUENCE containing:
    IA5String "IM4P"
    IA5String "dtre"
    IA5String <description>
    OCTET STRING <raw or LZSS/BVXN payload>

This script parses the DER container in pure Python (no img4tool required)
and writes the raw uncompressed ADT binary.
"""
import argparse
import os
import struct
import sys
import zipfile


def read_der_tlv(data: bytes, offset: int):
    if offset >= len(data):
        raise ValueError(f"DER truncated at offset {offset}")
    tag = data[offset]
    offset += 1
    first_len = data[offset]
    offset += 1
    if first_len < 0x80:
        length = first_len
    else:
        num_bytes = first_len & 0x7F
        if num_bytes == 0 or offset + num_bytes > len(data):
            raise ValueError(f"Invalid DER length at offset {offset}")
        length = int.from_bytes(data[offset:offset + num_bytes], "big")
        offset += num_bytes
    value = data[offset:offset + length]
    if len(value) != length:
        raise ValueError(f"DER value truncated: expected {length}, got {len(value)}")
    return tag, value, offset + length


def lzss_decompress(src: bytes, expected_size: int) -> bytes:
    """Decompress Apple 'complzss' payload (4096-byte ring buffer)."""
    N = 4096
    F = 18
    THRESHOLD = 2
    ring = bytearray([0x20] * N)
    r = N - F
    out = bytearray()
    pos = 0
    flags = 0
    n = len(src)
    while pos < n and len(out) < expected_size:
        flags >>= 1
        if (flags & 0x100) == 0:
            if pos >= n:
                break
            flags = src[pos] | 0xFF00
            pos += 1
        if flags & 1:
            if pos >= n:
                break
            c = src[pos]
            pos += 1
            out.append(c)
            ring[r] = c
            r = (r + 1) & (N - 1)
        else:
            if pos + 1 >= n:
                break
            i = src[pos]
            j = src[pos + 1]
            pos += 2
            i |= (j & 0xF0) << 4
            j = (j & 0x0F) + THRESHOLD
            for k in range(j + 1):
                c = ring[(i + k) & (N - 1)]
                out.append(c)
                ring[r] = c
                r = (r + 1) & (N - 1)
                if len(out) >= expected_size:
                    break
    return bytes(out)


def extract_im4p_payload(im4p_bytes: bytes) -> tuple[str, str, bytes]:
    tag, seq, _ = read_der_tlv(im4p_bytes, 0)
    if tag != 0x30:
        raise ValueError(f"Expected ASN.1 SEQUENCE (0x30), got 0x{tag:02x}")
    off = 0
    t1, magic, off = read_der_tlv(seq, off)
    if magic != b"IM4P":
        raise ValueError(f"Not an IM4P container (magic={magic!r})")
    t2, fourcc, off = read_der_tlv(seq, off)
    t3, desc, off = read_der_tlv(seq, off)
    t4, payload, off = read_der_tlv(seq, off)
    if payload[:8] == b"complzss":
        _, uncomp_size, comp_size = struct.unpack(">III", payload[8:20])
        payload = lzss_decompress(payload[0x180:0x180 + comp_size], uncomp_size)
    return fourcc.decode("ascii", "replace"), desc.decode("ascii", "replace"), payload


def main():
    ap = argparse.ArgumentParser(description="Extract raw ADT from IM4P or IPSW")
    ap.add_argument("input", help="Path to .im4p or .ipsw file")
    ap.add_argument("-o", "--output", required=True, help="Output raw .adt file path")
    ap.add_argument("--member", default="Firmware/all_flash/DeviceTree.n71ap.im4p",
                    help="Zip member path when input is an .ipsw")
    args = ap.parse_args()

    if args.input.lower().endswith(".ipsw") or zipfile.is_zipfile(args.input):
        with zipfile.ZipFile(args.input, "r") as zf:
            im4p_bytes = zf.read(args.member)
    else:
        with open(args.input, "rb") as f:
            im4p_bytes = f.read()

    fourcc, desc, payload = extract_im4p_payload(im4p_bytes)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "wb") as f:
        f.write(payload)

    # Validate ADT structure with tools/adt.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import adt  # noqa: E402
    root, consumed = adt.parse(payload)
    props = {k: v for k, _, v in root.props}
    model = props.get("model", b"").rstrip(b"\0").decode("ascii", "replace")
    compat = [c.decode("ascii", "replace") for c in props.get("compatible", b"").split(b"\0") if c]
    print(f"Extracted {fourcc} ({desc}): {len(payload)} bytes (parsed {consumed} bytes)")
    print(f"  root model={model!r} compatible={compat} children={len(root.children)}")
    for c in root.children:
        cp = {k: v for k, _, v in c.props}
        if cp.get("name") == b"product\0":
            print(f"  /product has {len(c.props)} properties")


if __name__ == "__main__":
    main()
