#!/usr/bin/env bash
# Repack a CI-built XNU 4570.1.46 kernel (mach.development.santoni) into
# hardware-ready Redmi 4X fastboot boot images with real appended Qualcomm DTBs
# (resources/santoni_appended_dtbs.bin) and real iPhone 6s N71AP ADT
# (resources/n71ap.adt).
#
# Usage:
#   bash tools/pack_hw_boot.sh PATH_TO/mach.development.santoni [OUT_DIR]
set -euo pipefail

if [ $# -lt 1 ]; then
	echo "Usage: $0 PATH_TO/mach.development.santoni [OUT_DIR]" >&2
	exit 2
fi

KERNEL="$(realpath "$1")"
cd "$(dirname "$0")/.."
OUT="${2:-out/hw}"
mkdir -p "$OUT"

if [ ! -f resources/santoni_appended_dtbs.bin ]; then
	echo "WARNING: resources/santoni_appended_dtbs.bin missing!" >&2
	echo "  Run: python3 tools/extract_santoni_dtbs.py /path/to/santoni-twrp-or-boot.img" >&2
fi
if [ ! -f resources/n71ap.adt ]; then
	echo "WARNING: resources/n71ap.adt missing (ADT will omit /product node)." >&2
	echo "  Run: python3 tools/extract_im4p_adt.py /path/to/iPhone_4.7_10.3.3_14G60_Restore.ipsw resources/n71ap.adt" >&2
fi

echo "== 1. Building shim (with santoni_appended_dtbs.bin if present) =="
bash shim/build.sh

echo "== 2. Generating santoni + iPhone 6s (N71AP) ADT =="
python3 tools/mkadt.py "$OUT/santoni-ios10-n71ap.adt" --native

CMD_EMMC="debug=0x14e serial=3 disable_kprintf_output=0 cs_enforcement_disable=1 rd=emmcroot0 emmcrw=1 rootrw=1 cpus=4 wdt=-1 -v keepsyms=1 santoni atm_diagnostic_config=0x100"
CMD_MD0="debug=0x14e serial=3 disable_kprintf_output=0 cs_enforcement_disable=1 rd=md0 cpus=1 wdt=-1 -v keepsyms=1 santoni"

echo "== 3. Packing hardware fastboot boot images =="
python3 tools/mkpayload.py "$KERNEL" "$OUT/santoni-ios10-n71ap.adt" "$OUT/payload-hw-emmc.bin" --cmdline "$CMD_EMMC"
python3 tools/mkbootimg.py --kernel shim/out/Image --ramdisk "$OUT/payload-hw-emmc.bin" \
	--output "$OUT/santoni-ios10-hw-boot.img" --base 0x80000000 --pagesize 2048 --header_version 0 --cmdline "$CMD_EMMC"

python3 tools/mkpayload.py "$KERNEL" "$OUT/santoni-ios10-n71ap.adt" "$OUT/payload-hw-init64.bin" --cmdline "$CMD_MD0" --ramdisk shim/out/init.macho
python3 tools/mkbootimg.py --kernel shim/out/Image --ramdisk "$OUT/payload-hw-init64.bin" \
	--output "$OUT/santoni-ios10-hw-init64-boot.img" --base 0x80000000 --pagesize 2048 --header_version 0 --cmdline "$CMD_MD0"

python3 tools/mkpayload.py "$KERNEL" "$OUT/santoni-ios10-n71ap.adt" "$OUT/payload-hw-init32.bin" --cmdline "$CMD_MD0" --ramdisk shim/out/init32.macho
python3 tools/mkbootimg.py --kernel shim/out/Image --ramdisk "$OUT/payload-hw-init32.bin" \
	--output "$OUT/santoni-ios10-hw-init32-boot.img" --base 0x80000000 --pagesize 2048 --header_version 0 --cmdline "$CMD_MD0"

ls -lh "$OUT"/santoni-ios10-hw-*.img
echo "Done! Test non-destructively in RAM with:"
echo "  fastboot boot $OUT/santoni-ios10-hw-init64-boot.img"
echo "  fastboot boot $OUT/santoni-ios10-hw-init32-boot.img"
