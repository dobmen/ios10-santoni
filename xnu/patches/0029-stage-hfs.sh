#!/bin/bash
# Stage Apple's open-source hfs-407.1.3 (paired with xnu-4570.1.46)
# into bsd/santoni_hfs/ for built-in HFS+ root filesystem support.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SANTONI ]] || exit 0
[[ -f bsd/kern/bsd_init.c ]] || exit 1

target="bsd/santoni_hfs"
if [[ -d "$target" ]]; then
    echo "HFS already staged at $target"
    exit 0
fi

# hfs-407.1.3 (macOS 10.13.0 / xnu-4570.1.46) immutable commit
hfs_sha=e60bf6d8a84caf4e1629dfbc88501c7ee467d932
if [[ -d /root/work/hfs-407/.git ]] && \
   [[ "$(git -C /root/work/hfs-407 rev-parse HEAD 2>/dev/null || true)" == "$hfs_sha" ]]; then
    hfs_src=/root/work/hfs-407
else
    hfs_tmp=$(mktemp -d)
    trap 'rm -rf "$hfs_tmp"' EXIT
    git init -q "$hfs_tmp"
    git -C "$hfs_tmp" fetch -q --depth 1 \
        https://github.com/apple-oss-distributions/hfs "$hfs_sha"
    git -C "$hfs_tmp" checkout -q FETCH_HEAD
    [[ "$(git -C "$hfs_tmp" rev-parse HEAD)" == "$hfs_sha" ]]
    hfs_src="$hfs_tmp"
fi

python3 - "$hfs_src" "$target" <<'PY'
from pathlib import Path
import shutil
import sys

source = Path(sys.argv[1])
target = Path(sys.argv[2])
for directory in ("core", "hfs_encodings"):
    shutil.copytree(source / directory, target / directory)

# 1. Guard AppleKeyStoreFSServices.h and key-wrapping prototypes with #if CONFIG_PROTECT
path = target / "core" / "hfs_iokit.h"
text = path.read_text()
inc = "#include <AppleKeyStore/AppleKeyStoreFSServices.h>\n"
first = "int hfs_unwrap_key("
end = "__END_DECLS"
if text.count(inc) != 1 or text.count(first) != 1 or text.count(end) != 1:
    raise SystemExit(f"HFS source changed: {path}")
text = text.replace(inc, "#if CONFIG_PROTECT\n" + inc + "#endif\n")
i, j = text.index(first), text.index(end)
text = text[:i] + "#if CONFIG_PROTECT\n" + text[i:j].rstrip("\n") + "\n#endif\n\n" + text[j:]
path.write_text(text)

# 2. Allow mounting a dirty non-journaled root volume read-write on SANTONI
vpath = target / "core" / "hfs_vfsutils.c"
vtext = vpath.read_text()
old_dirty = """\t/* don't mount a writable volume if its dirty, it must be cleaned by fsck_hfs */
\tif ((hfsmp->hfs_flags & HFS_READ_ONLY) == 0 && hfsmp->jnl == NULL &&
\t    (SWAP_BE32(vhp->attributes) & kHFSVolumeUnmountedMask) == 0) {
\t\tif (HFS_MOUNT_DEBUG) {
\t\t\tprintf("hfs_mounthfsplus: cannot mount dirty non-journaled volumes\\n");
\t\t}
\t\treturn (EINVAL);
\t}"""
new_dirty = """\t/* don't mount a writable volume if its dirty, it must be cleaned by fsck_hfs */
\tif ((hfsmp->hfs_flags & HFS_READ_ONLY) == 0 && hfsmp->jnl == NULL &&
\t    (SWAP_BE32(vhp->attributes) & kHFSVolumeUnmountedMask) == 0) {
\t\tif (vfs_flags(hfsmp->hfs_mp) & MNT_ROOTFS) {
\t\t\tprintf("hfs_mounthfsplus: SANTONI: mounting dirty non-journaled root read-write\\n");
\t\t} else {
\t\t\tif (HFS_MOUNT_DEBUG) {
\t\t\t\tprintf("hfs_mounthfsplus: cannot mount dirty non-journaled volumes\\n");
\t\t\t}
\t\t\treturn (EINVAL);
\t\t}
\t}"""
if vtext.count(old_dirty) != 1:
    raise SystemExit(f"HFS dirty-mount check changed: {vpath}")
vpath.write_text(vtext.replace(old_dirty, new_dirty, 1))

# 3. Expose hfs_encodings.h types when TARGET_OS_EMBEDDED=1 (iphoneos SDK)
epath = target / "hfs_encodings" / "hfs_encodings.h"
etext = epath.read_text()
if etext.count("#if !TARGET_OS_EMBEDDED") != 1:
    raise SystemExit(f"HFS encodings header changed: {epath}")
epath.write_text(etext.replace("#if !TARGET_OS_EMBEDDED", "#if 1", 1))
PY

if command -v xcrun >/dev/null 2>&1; then
    sdk=$(xcrun --sdk iphoneos --show-sdk-path 2>/dev/null || xcrun --sdk macosx --show-sdk-path)
    cp "$sdk/usr/include/TargetConditionals.h" "$target/"
fi
echo "Staged hfs-407.1.3 ($hfs_sha) into $target"
