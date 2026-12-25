#!/usr/bin/env bash
# Build the Xiaomi Redmi 4X (santoni) iOS 10.3.3 (iPhone 6s / N71AP) rootfs:
# a single case-sensitive journaled HFS+ image for the userdata partition
# (boot-arg: rd=emmcroot0 emmcrw=1 rootrw=1).
#
# Unlike iOS 16, iOS 10.3.3 has NO APFS cryptexes and ships a single unencrypted
# APFS-in-UDIF RootFS DMG directly inside the IPSW (058-75017-062.dmg fo
# iPhone_4.7_10.3.3_14G60_Restore.ipsw, partition GUID 7C3457EF-0000-11AA-AA11-00306543ECAC).
# It includes BOTH:
#   - /System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64   (64-bit)
#   - /System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s  (32-bit!)
#
# Usage:
#   mkios10root.sh INPUT.ipsw|ROOTFS.dmg OUT.img [SIZE]    (SIZE default 6G)
set -euo pipefail

[[ $# -ge 2 ]] || { sed -n '2,15p' "$0"; exit 2; }
INPUT=$(realpath "$1")
OUT="$2"
SIZE="${3:-6G}"
TOOLS_DIR="$(cd "$(dirname "$0")" && pwd)"

[[ ! -e "$OUT" ]] || { echo "refusing to overwrite $OUT" >&2; exit 1; }

work=$(mktemp -d)
mounts=()
cleanup() {
	local busy=0
	for m in "${mounts[@]}"; do
		if mountpoint -q "$m"; then
			sudo umount "$m" 2>/dev/null || true
		fi
		mountpoint -q "$m" && busy=1
	done
	if [[ $busy == 0 ]]; then
		rm -rf "$work"
	else
		echo "still mounted under $work: left in place" >&2
	fi
}
trap cleanup EXIT

DMG="$INPUT"
if [[ "${INPUT,,}" == *.ipsw ]]; then
	echo "Inspecting IPSW Restore.plist..."
	DMG_MEMBER=$(python3 -c '
import plistlib, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    rp = plistlib.loads(z.read("Restore.plist"))
    print(rp["SystemRestoreImages"]["User"])
' "$INPUT")
	echo "Extracting $DMG_MEMBER from IPSW..."
	unzip -p "$INPUT" "$DMG_MEMBER" > "$work/rootfs.dmg"
	DMG="$work/rootfs.dmg"
fi

echo "Converting UDIF DMG -> raw HFS+..."
python3 "$TOOLS_DIR/udif2raw.py" "$DMG" "$work/rootfs.raw"

mkdir -p "$work/src" "$work/dst"
if command -v apfs-fuse >/dev/null 2>&1; then
	# iOS 10.3.3 (14G60) uses APFS (GUID 7C3457EF-0000-11AA-AA11-00306543ECAC)
	sudo "$(command -v apfs-fuse)" "$work/rootfs.raw" "$work/src"
	mounts+=("$work/src")
	SRC_ROOT="$work/src/root"
else
	echo "apfs-fuse not found; attempting HFS+ read-only loop mount..." >&2
	sudo mount -t hfsplus -o loop,ro "$work/rootfs.raw" "$work/src"
	mounts+=("$work/src")
	SRC_ROOT="$work/src"
fi

# Verify both 64-bit and 32-bit shared caches exist in the iOS 10.3.3 rootfs
DYLD_DIR="$SRC_ROOT/System/Library/Caches/com.apple.dyld"
for cache in dyld_shared_cache_arm64 dyld_shared_cache_armv7s; do
	if [[ -f "$DYLD_DIR/$cache" ]]; then
		echo "Verified shared cache: $cache ($(du -h "$DYLD_DIR/$cache" | cut -f1))"
	else
		echo "WARNING: expected shared cache missing: $DYLD_DIR/$cache" >&2
	fi
done

truncate -s "$SIZE" "$OUT"
mkfs.hfsplus -s -J -v iOS10Root "$OUT"
sudo mount -t hfsplus -o loop,force "$OUT" "$work/dst"
mounts=("$work/dst" "${mounts[@]}")

echo "Copying iOS 10.3.3 rootfs -> $OUT (preserving owners, modes, symlinks, hardlinks)..."
sudo rsync -aH --numeric-ids "$SRC_ROOT/" "$work/dst/"

# Configure /etc/fstab for single-volume santoni eMMC root
printf '/dev/emmcroot0 / hfs rw 0 1\n' | \
	sudo install -m 0644 -o 0 -g 0 /dev/stdin "$work/dst/private/etc/fstab"

# Plain-plist system keybag for /defaults/no-effaceable-storage (no SEP)
sudo install -d -m 0700 -o 0 -g 0 "$work/dst/private/var/keybags"
printf '%s\n' \
	'<?xml version="1.0" encoding="UTF-8"?>' \
	'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">' \
	'<plist version="1.0"><dict><key>KeyBagKeys</key><data>U0FOVE9OSTEw</data></dict></plist>' | \
	sudo install -m 0600 -o 0 -g 0 /dev/stdin "$work/dst/private/var/keybags/systembag.kb"

# logd diagnostic directories
db="$work/dst/private/var/db"
sudo install -d -o 272 -g 272 -m 0751 "$db/diagnostics"
sudo install -d -o 272 -g 272 -m 0755 "$db/uuidtext" "$db/diagnostics/timesync"
for d in diagnostics uuidtext diagnostics/timesync; do
	sudo install -o 272 -g 272 -m 0644 /dev/null "$db/$d/.migrated"
done

df -h "$work/dst"
sudo umount "$work/dst"
sudo umount "$work/src"
fsck.hfsplus -f -y "$OUT" | grep -v 'Illegal name' || true
fsck.hfsplus -f -n "$OUT"
echo "Built iOS 10.3.3 rootfs image: $OUT"
