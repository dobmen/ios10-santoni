#!/usr/bin/env python3
"""Wrap tools/santoni-init32.S into a static, ad-hoc signed 32-bit armv7s Mach-O executable.

  mkinit32.py OBJECT OUT   (OBJECT: clang -target armv7s-apple-ios10.3 -c santoni-init32.S)

Layout (16 KiB segment aligned so XNU 4570 page_shift_user32=14 accepts it cleanly):
  __PAGEZERO  0x0000 .. 0x4000, no access
  __TEXT      0x4000 .. 0x8000, r-x, file 0..0x4000: header, load commands, code
  __LINKEDIT  0x8000 .. 0xc000, r--, file 0x4000..: ad-hoc SHA-256 CodeDirectory
  LC_UNIXTHREAD ARM_THREAD_STATE pc=0x4400+_start, cpsr=0x10 (AArch32 USR ARM mode)
  LC_CODE_SIGNATURE ad-hoc SHA-256 CodeDirectory over __TEXT (4 KiB pages)
"""
import hashlib
import struct
import sys

MH_MAGIC = 0xFEEDFACE
CPU_TYPE_ARM = 12
CPU_SUBTYPE_ARM_V7S = 11
MH_EXECUTE = 2
MH_NOUNDEFS = 1

LC_SEGMENT = 0x1
LC_SYMTAB = 0x2
LC_UNIXTHREAD = 0x5
LC_CODE_SIGNATURE = 0x1D

ARM_THREAD_STATE = 1
ARM_THREAD_STATE_COUNT = 17  # r0..r12, sp, lr, pc, cpsr

VM_PROT_R, VM_PROT_X = 1, 4
S_ATTR_CODE = 0x80000400  # PURE_INSTRUCTIONS | SOME_INSTRUCTIONS

BASE = 0x4000
SEG = 0x4000
CODE_OFF = 0x400
CS_PAGE_SHIFT = 12
IDENT = b"org.santoni.init32\0"


def text_of(obj):
    magic, cpu, cpusub, ftype, ncmds, _, _ = struct.unpack_from("<7I", obj, 0)
    assert magic == MH_MAGIC and cpu == CPU_TYPE_ARM and ftype == 1, (
        f"not a 32-bit ARM Mach-O object: magic={hex(magic)} cpu={cpu} ftype={ftype}"
    )
    text, symtab, off = None, None, 28
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", obj, off)
        if cmd == LC_SEGMENT:
            nsects, = struct.unpack_from("<I", obj, off + 48)
            for i in range(nsects):
                s = off + 56 + 68 * i
                sect = obj[s:s + 16].split(b"\0")[0].decode()
                seg = obj[s + 16:s + 32].split(b"\0")[0].decode()
                _, ssize, soff, _, _, nreloc = struct.unpack_from("<6I", obj, s + 32)
                assert nreloc == 0, f"{seg},{sect} has relocations; code must be position-independent"
                if (seg, sect) == ("__TEXT", "__text"):
                    text = obj[soff:soff + ssize]
                else:
                    assert ssize == 0, f"unexpected non-empty section {seg},{sect}"
        elif cmd == LC_SYMTAB:
            symtab = struct.unpack_from("<4I", obj, off + 8)
        off += size
    assert text is not None and symtab, "no __text or symbol table"
    symoff, nsyms, stroff, _ = symtab
    for i in range(nsyms):
        strx, ntype, _, _, value = struct.unpack_from("<IBBHI", obj, symoff + 12 * i)
        if obj[stroff + strx:].split(b"\0")[0] == b"_start" and (ntype & 1):
            return bytes(text), value, cpusub
    raise SystemExit("no global _start symbol")


def segment32(name, vmaddr, vmsize, fileoff, filesize, prot, sections=()):
    cmd = struct.pack(
        "<II16sIIIIIIII",
        LC_SEGMENT,
        56 + 68 * len(sections),
        name.encode(),
        vmaddr,
        vmsize,
        fileoff,
        filesize,
        prot,
        prot,
        len(sections),
        0,
    )
    return cmd + b"".join(sections)


def code_signature(image, code_limit, text_size):
    page = 1 << CS_PAGE_SHIFT
    hashes = b"".join(
        hashlib.sha256(image[o:min(o + page, code_limit)]).digest()
        for o in range(0, code_limit, page)
    )
    nslots = len(hashes) // 32
    hdr_len = 88
    ident_off = hdr_len
    hash_off = ident_off + len(IDENT)
    cd_len = ident_off + len(IDENT) + len(hashes)
    cd = struct.pack(
        ">9I4BI",
        0xFADE0C02,
        cd_len,
        0x20400,
        0x2,  # CS_ADHOC
        hash_off,
        ident_off,
        0,
        nslots,
        code_limit,
        32,
        2,  # SHA-256
        0,
        CS_PAGE_SHIFT,
        0,
    )
    cd += struct.pack(">III", 0, 0, 0)
    cd += struct.pack(">QQQQ", 0, 0, text_size, 1)
    assert len(cd) == hdr_len
    cd += IDENT + hashes
    sb_hdr = 12 + 8
    return struct.pack(">3I", 0xFADE0CC0, sb_hdr + len(cd), 1) + struct.pack(">II", 0, sb_hdr) + cd


def build(obj):
    code, start, cpusub = text_of(obj)
    if cpusub == 0:
        cpusub = CPU_SUBTYPE_ARM_V7S
    assert CODE_OFF + len(code) <= SEG, "code does not fit in __TEXT"
    sect = struct.pack(
        "<16s16s9I",
        b"__text",
        b"__TEXT",
        BASE + CODE_OFF,
        len(code),
        CODE_OFF,
        2,
        0,
        0,
        S_ATTR_CODE,
        0,
        0,
    )
    sig_size = len(code_signature(bytes(SEG), SEG, SEG))
    thread = struct.pack(
        "<4I",
        LC_UNIXTHREAD,
        16 + 4 * ARM_THREAD_STATE_COUNT,
        ARM_THREAD_STATE,
        ARM_THREAD_STATE_COUNT,
    )
    state = [0] * ARM_THREAD_STATE_COUNT  # r0..r12, sp, lr, pc, cpsr
    state[15] = BASE + CODE_OFF + start   # pc
    state[16] = 0x10                      # CPSR = User mode, ARM (A32)
    thread += struct.pack("<17I", *state)
    cmds = [
        segment32("__PAGEZERO", 0, BASE, 0, 0, 0),
        segment32("__TEXT", BASE, SEG, 0, SEG, VM_PROT_R | VM_PROT_X, [sect]),
        segment32("__LINKEDIT", BASE + SEG, SEG, SEG, sig_size, VM_PROT_R),
        thread,
        struct.pack("<4I", LC_CODE_SIGNATURE, 16, SEG, sig_size),
    ]
    lc = b"".join(cmds)
    header = struct.pack("<7I", MH_MAGIC, CPU_TYPE_ARM, cpusub, MH_EXECUTE, len(cmds), len(lc), MH_NOUNDEFS)
    assert len(header) + len(lc) <= CODE_OFF
    image = bytearray(SEG)
    image[0:len(header) + len(lc)] = header + lc
    image[CODE_OFF:CODE_OFF + len(code)] = code
    sig = code_signature(bytes(image), SEG, SEG)
    assert len(sig) == sig_size
    out = bytes(image) + sig
    # Pad to 4 KiB page boundary so mdevadd (size >> 12) covers the full binary.
    pad = (-len(out)) & 0xFFF
    return out + bytes(pad)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: mkinit32.py OBJECT OUT")
    out_bytes = build(open(sys.argv[1], "rb").read())
    open(sys.argv[2], "wb").write(out_bytes)
    print(f"wrote {sys.argv[2]} ({len(out_bytes)} bytes, 32-bit armv7s static Mach-O)")
