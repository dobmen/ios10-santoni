# Remote PC & Antigravity Handoff Guide (`ios10-santoni`)

This document lets you clone `https://github.com/dobmen/ios10-santoni` on **any PC** (Windows + WSL2, Linux, or macOS) with Antigravity and immediately continue building, testing, and porting iOS 10.3.3 (`14G60`) to the Xiaomi Redmi 4X (`santoni`).

---

## 1. Current Status (Live Hardware Bring-Up!)

- **GitHub Actions macOS CI (`xnu-4570.yml`)**: Compiles, links, audits, and packs `mach.development.santoni` (`xnu-4570.1.46`, `DEVELOPMENT_ARM64_SANTONI`) + `santoni-ios10-boot.img`, `santoni-ios10-init64-boot.img`, and `santoni-ios10-init32-boot.img`.
- **Cortex-A53 ISA Audit (`tools/audit_kernel_a53.py`)**: Verified **0 LSE/PAC/LDAPR, 0 PAN, 0 Apple `S3_*` sysregs** in the built 10 MB Mach-O kernel.
- **First Real Redmi 4X Hardware Boot (`fastboot boot`)**:
  - Qualcomm LK loaded our `boot.img v0` cleanly (using appended DTBs in `resources/santoni_appended_dtbs.bin`).
  - Bare-metal ARM64 shim ran on real MSM8937 silicon (`MIDR=0x410FD034`, `MPIDR=0x80000100`, `MMFR0 lo=0x00001122 tg16=0`), quiesced WDT, unpacked all 6 Mach-O segments of `mach.development.santoni` to PA `0x98000000`, patched `BOOT_CPU mpidr=0x0100`, built `boot_args` at `0x999AD000`, and jumped to `_start` (`0x99009098`).
  - **XNU 4570.1.46 `start_first_cpu` executed on real Redmi 4X silicon** and painted the **Stage 0** white band at rows `0..42`!
  - **Root cause found for stop before Stage 1 (MMU enable)**: `SANTONI.h` had `#define __ARM_16K_PG__ 0`, which still triggered `#ifdef __ARM_16K_PG__` in `osfmk/arm64/proc_reg.h` and compiled 16 KiB page tables (`0x4000` / 32 MiB L2 blocks) on a 4 KiB-only Cortex-A53 (`tg16=0`).
  - **Fixed in Patch `0019-santoni-true-4k-page-granule.patch`** (`#undef __ARM_16K_PG__`) + enforced automatically in `tools/audit_kernel_a53.py`!

---

## 2. Bootstrap on a New PC (5 Minutes)

### Prerequisites
- **Linux or Windows WSL2** with: `git`, `clang`, `lld`, `llvm`, `python3`, `cpio`, `unzip`
  ```bash
  sudo apt-get update && sudo apt-get install -y git clang lld llvm python3 cpio unzip
  ```
- **Android `fastboot`** (`platform-tools`) on the host OS connected to the Redmi 4X via a **direct rear motherboard USB port** (note: Qualcomm Fastboot requests 500 mA and fails on unpowered 100 mA hubs with USB hub power errors).

### Step A — Clone repos
```bash
mkdir -p ~/Redmi4XIOS && cd ~/Redmi4XIOS
git clone https://github.com/dobmen/ios10-santoni.git
# Optional local XNU source for creating/testing new patches:
git clone --depth 1 --branch xnu-4570.1.46 https://github.com/apple-oss-distributions/xnu.git xnu-4570
# Optional reference repo (Redmi 4X XNU 8796 hardware drivers):
git clone --depth 1 https://github.com/console-ramoops/ios-santoni.git ios-santoni-ref
```

### Step B — Restore local gitignored resources (Apple + Qualcomm binary blobs)
1. **iPhone 6s iOS 10.3.3 (`14G60`) IPSW** (official Apple CDN, `2,622,984,304` B, SHA-1 `c5e6caabd61022ed5580301cd8fec3c6c4bb4abf`):
   ```bash
   mkdir -p ~/Redmi4XIOS/ipsw
   curl -L -o ~/Redmi4XIOS/ipsw/iPhone_4.7_10.3.3_14G60_Restore.ipsw \
     "https://secure-appldnld.apple.com/ios10.3.3/091-23378-20170719-CA983C7A-6977-11E7-8922-3D9100BA0AE3/iPhone_4.7_10.3.3_14G60_Restore.ipsw"
   # Extract real N71AP Apple Device Tree (/product node):
   cd ~/Redmi4XIOS/ios10-santoni
   python3 tools/extract_im4p_adt.py ~/Redmi4XIOS/ipsw/iPhone_4.7_10.3.3_14G60_Restore.ipsw resources/n71ap.adt
   ```
2. **Qualcomm `santoni` appended DTB table** (from any stock Redmi 4X `boot.img` or `santoni` TWRP `.img`):
   ```bash
   python3 tools/extract_santoni_dtbs.py /path/to/twrp-or-stock-santoni-boot.img resources/santoni_appended_dtbs.bin
   ```

### Step C — Download latest green CI kernel & pack hardware `fastboot boot` images
1. Download `xnu-4570-santoni-DEVELOPMENT.zip` from `https://github.com/dobmen/ios10-santoni/actions` and unzip `mach.development.santoni`.
2. Pack hardware-ready RAM-only boot images:
   ```bash
   bash tools/pack_hw_boot.sh /path/to/mach.development.santoni out/hw
   ```
3. Boot non-destructively in RAM on Redmi 4X (`Volume Down + Power` for Fastboot):
   ```bash
   fastboot boot out/hw/santoni-ios10-hw-init64-boot.img
   fastboot boot out/hw/santoni-ios10-hw-init32-boot.img
   ```

---

## 3. Patch Series Map (`xnu/patches/`)

| Patch | Purpose |
| --- | --- |
| `0001` | Restore AArch32 32-bit EL0 exception vectors (`VBAR + 0x600..0x780`), `SPILL_REGISTERS32`, `fleh_dispatch32`, `Lexception_return_restore_registers32` |
| `0002` | Restore `ESR_EC_SVC_32`, 32-bit `mach_absolute_time` (`r0:r1`), `thread_syscall_return` (`r0`), 8–9 arg Mach trap fix, `grade_binary()` `CPU_TYPE_ARM` |
| `0003` | `SANTONI` machine config (`-mcpu=cortex-a53`), `SANTONI.h`, `boot.h` (`BOOT_LINE_LENGTH=608`), `MASTER.arm64.santoni` |
| `0004` | `start.s` Stage 0/1 framebuffer markers + two 2 MiB WC V=P L2 blocks for `0x90000000..0x90400000` |
| `0005` | Qualcomm QGIC2 (`0x0b000000`/`0x0b002000`) init + `sleh_irq` GICv2 dispatch |
| `0006` | Polled MSM v4 SDHCI eMMC 5.1 driver (`bsd/dev/santoni_sdhci.c`, `rd=emmcroot0` -> `userdata`) |
| `0007` | Accept 16 KiB-signed iPhone 6s binaries/dyld caches on 4 KiB pages + default `cs_enforcement_disable=1` |
| `0008` | Python 3 port of `bsd/kern/makekdebugevents.py` |
| `0009` | `xnu-4570` ARM64 compile fixes (`proc_reg.h`, `CONFIG_EMBEDDED=1`, `libkern/conf/files.arm64`, `chud`, `firehose`, `caches.c`, `machine_routines.c`) |
| `0010` | `san/conf/{Makefile,files}.arm64`, `CleanPoU_Dcache`, `santoni_sdhci.c` xnu-4570 lock/kmem APIs |
| `0011` | `osfmk/conf/genassym.py` decoding both `.ascii` and Clang 16 `.byte` directives |
| `0012` | Remaining 7 ARM64 link stubs |
| `0013` | Static kernel link (`-static -Wl,-static` for Xcode 16 ld) |
| `0014` | Skip Python 2 `tools/lldbmacros` when `BUILD_DSYM=0` |
| `0015` | Zero-counter Cortex-A53 `kpc.c` stub (eliminates all 115 Apple `S3_*` traps) + `arm_vm_init.c` guards for static kernels without `__TEXT_EXEC`/`__PRELINK_TEXT` |
| `0016` | Live 720×1280 24bpp BGR framebuffer console (`santoni_early.c`), TTBR1 alias (`0xfffffff000201000`), `panic()` + `pe_serial.c` hook |
| `0017` | `SantoniPlatformExpert`, `SantoniCPU`, per-CPU GICv2 banked target discovery + SGI1 IPIs, Aff1:Aff0 MPIDR mask, `santoni_secondary_entry` (PSCI `CPU_ON`) |
| `0018` | Enable `mockfs` in `MASTER.arm64.santoni` + virtual `RAMDisk` (`rd=md0`) fix |
| `0019` | `#undef __ARM_16K_PG__` in `SANTONI.h` so `proc_reg.h` compiles true 4 KiB page tables for Cortex-A53 |

---

## 4. Next Engineering Steps (for Antigravity on the Remote PC)

1. **Test Patch `0019` CI build on real Redmi 4X hardware:**
   - Download the green CI artifact from commit with Patch `0019`, run `bash tools/pack_hw_boot.sh`, and `fastboot boot` `santoni-ios10-hw-init64-boot.img` & `santoni-ios10-hw-init32-boot.img`.
   - Expected result: Stage 0 (white) → Stage 1 (blue, MMU ON) → `SANTONI 1..15` live console text → `kprintf` / `SantoniPlatformExpert` / `SantoniCPU` → `mockfs` mounts `md0` → **64-bit `init.macho` AND 32-bit `init32.macho` PID 1 alive!**
2. **Milestone 3 — Full 64-bit iOS 10.3.3 OS + SpringBoard + 32-bit App Execution:**
   - **Built-in HFS+ (`hfs-407.1.3`)**: Stage `apple-oss-distributions/hfs` commit `e60bf6d8a84caf4e1629dfbc88501c7ee467d932` (exact release paired with `xnu-4570.1.46`) into `bsd/santoni_hfs/`, modeled on `ios-santoni` patches `0026` / `0031` / `0052`.
   - **Security & Daemon Stubs**: Port `ios-santoni` `0025`/`0035`/`0036` (AMFI / entitlements), `0038` (AppleKeyStore), `0040`/`0045` (IOWatchdog), `0050` (Sandbox).
   - **Display & Input**: Port `0046`/`0056`/`0147`/`0168` (24bpp `IOMobileFramebuffer` + `IOSurface` for CoreAnimation / SpringBoard) and `0058`/`0060`/`0151`–`0172` (FT5435 touchscreen via RPM/SPMI/I2C + Power/Volume buttons).
   - **RootFS Build**: Extract `058-75017-062.dmg` (APFS, unencrypted) from the iPhone 6s iOS 10.3.3 IPSW and build the writable case-sensitive HFS+ `userdata` image via `tools/mkios10root.sh` (needs `apfs-fuse` + `hfsprogs` on Linux/WSL2), verifying both `dyld_shared_cache_arm64` and `dyld_shared_cache_armv7s`.
