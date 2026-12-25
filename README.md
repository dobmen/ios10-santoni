# ios10-santoni

> **Disclaimer:** This project and its patches/tooling were created with **Gemini 4 Neon**.

Experimental bare-metal **iOS 10.3.3 (`14G60`, iPhone 6s / `N71AP`)** bring-up for the **Xiaomi Redmi 4X (`santoni`)** (Qualcomm Snapdragon 435 / MSM8937+MSM8940, octa-core ARMv8.0-A Cortex-A53, Adreno 505), specifically targeting **native 32-bit (AArch32) + 64-bit (AArch64) iOS app execution**.

Built on the hardware bring-up foundation of [`console-ramoops/ios-santoni`](https://github.com/console-ramoops/ios-santoni) and [`dipa-studio/ios-sweet`](https://github.com/dipa-studio/ios-sweet).

## Why `xnu-4570.1.46` + Restored AArch32 EL0?
1. Apple's open-source `xnu-3789.70.16` (Darwin 16 / macOS 10.12.6 / iOS 10.3.3 era) contains **zero ARM/ARM64 source code** (`osfmk/arm64`, `osfmk/arm`, `pexpert/arm`, and `config/MASTER.arm64` were omitted by Apple).
2. **`xnu-4570.1.46`** (Darwin 17 / macOS 10.13 / iOS 11.0) is the **earliest** open-source XNU release containing Apple's complete ARM64 kernel architecture (`osfmk/arm64`, `osfmk/arm`, `pexpert/arm`, `config/MASTER.arm64`, native 4 KiB page support, pre-PAC).
3. Although iOS 11 dropped 32-bit apps in userspace, `xnu-4570.1.46` retained nearly the entire 32-bit EL0 kernel subsystem (`ARM_SAVED_STATE32`, `ARM_NEON_SAVED_STATE32`, `CONFIG_REQUIRES_U32_MUNGING`, 32-bit BSD/Mach syscall dispatch, signal/debug state). Patches `0001` and `0002` restore the missing AArch32 EL0 exception vectors (`VBAR_EL1 + 0x600..0x780`), `fleh_dispatch32`, 32-bit `exception_return`, `ESR_EC_SVC_32`, 32-bit `mach_absolute_time` / `thread_syscall_return`, and `CPU_TYPE_ARM` (`armv7s`/`armv7`) acceptance in `grade_binary()`.

## Repository Layout
| Path | Purpose |
| --- | --- |
| `xnu/patches/` | Numbered unified patches applied in order to upstream `apple-oss-distributions/xnu` tag `xnu-4570.1.46` |
| `shim/` | Freestanding ARM64 boot shim for Qualcomm LK (`boot.img v0`, GICv2, timer, MMU, Mach-O loader) |
| `tools/extract_im4p_adt.py` | Pure-Python IM4P/DER extractor for `DeviceTree.n71ap.im4p` from the iOS 10.3.3 IPSW |
| `tools/mkadt.py` | Generates the Santoni + iPhone 6s (`N71AP` / `iPhone8,1` / A9 `0x8000`) Apple Device Tree |
| `tools/udif2raw.py` | Pure-Python UDIF DMG extractor for `058-75017-062.dmg` (APFS partition `7C3457EF-...`) |
| `tools/mkios10root.sh` | Builds the writable HFS+ `userdata` rootfs image preserving both `dyld_shared_cache_arm64` and `dyld_shared_cache_armv7s` |
| `tools/santoni-init32.S` | Minimal 32-bit (`armv7s`) AArch32 EL0 Mach-O bring-up probe (`write` + `mach_absolute_time`) |
| `.github/workflows/xnu-4570.yml` | GitHub Actions CI workflow (Ubuntu shim/patch verification + macOS XNU 4570.1.46 build) |

## Patch Series (`xnu-4570.1.46`)
1. `0001-arm64-restore-aarch32-el0-vectors.patch` — Restore AArch32 EL0 vectors (`0x600..0x780`), `fleh_dispatch32`, and 32-bit `eret` restore in `osfmk/arm64/locore.s`.
2. `0002-arm64-restore-aarch32-svc-and-exec.patch` — Re-enable `ESR_EC_SVC_32`, 32-bit `mach_absolute_time`/`thread_syscall_return` return registers, 8–9 arg Mach trap copy fix, and `CPU_TYPE_ARM` in `grade_binary()`.
3. `0003-santoni-machine-config-and-build.patch` — Add `ARM64` / `SANTONI` Cortex-A53 4 KiB machine config (`SANTONI.h`, `MASTER.arm64.santoni`, `BOOT_LINE_LENGTH=608`, 39-bit VA link address `0xfffffff007004000`).
4. `0004-santoni-cortex-a53-boot-and-fb.patch` — Early ABL splash framebuffer (`0x90001000`) Stage 0/1 markers and 2 MiB Write-Combining V=P L2 mappings in `start.s`.
5. `0005-santoni-gicv2-rtclock.patch` — Qualcomm MSM8937/MSM8940 QGIC2 (`0x0b000000`/`0x0b002000`) + ARM Generic Timer (`rtclock_intr`, VTIMER INTID 20 / QEMU INTID 27) + SGI IPI routing.
6. `0006-santoni-sdhci-emmc-root.patch` — Polled MSM v4 SDHCI eMMC 5.1 driver (`0x07824000`, CRC32-verified GPT parser, `rd=emmcroot0` -> `userdata`).
7. `0007-santoni-4k-dyld-and-codesign.patch` — Accept 16 KiB-signed iPhone 6s binaries & dyld shared caches on 4 KiB Cortex-A53 pages and default `cs_enforcement_disable=1` for bring-up.

## Quick Start (including Remote PC / Antigravity Setup)
See **[HANDOFF.md](HANDOFF.md)** and **[AGENTS.md](AGENTS.md)** for full instructions to clone and continue this project on any remote PC with Antigravity.

### 1. Build the Boot Shim & Run Host Tests (Linux / WSL2)
```bash
bash shim/build.sh
```
### 2. Compile the XNU 4570.1.46 Kernel (GitHub Actions macOS Runner)
Push to GitHub (or trigger **Actions → `xnu-4570-santoni`** on `macos-15-intel`). CI builds `mach.development.santoni`, audits it with `tools/audit_kernel_a53.py` (0 LSE/PAC/PAN/Apple-S3 + 4 KiB granule), and uploads `santoni-ios10-boot.img`, `santoni-ios10-init64-boot.img`, and `santoni-ios10-init32-boot.img`.
### 3. Extract Device Resources & Pack Hardware `fastboot boot` Images
```bash
python3 tools/extract_im4p_adt.py /path/to/iPhone_4.7_10.3.3_14G60_Restore.ipsw resources/n71ap.adt
python3 tools/extract_santoni_dtbs.py /path/to/santoni-twrp-or-boot.img resources/santoni_appended_dtbs.bin
bash tools/pack_hw_boot.sh /path/to/mach.development.santoni out/hw
fastboot boot out/hw/santoni-ios10-hw-init64-boot.img
```
### 4. Build the iOS 10.3.3 RootFS Image (Linux / WSL2 with `apfs-fuse` + `hfsprogs`)
```bash
bash tools/mkios10root.sh /path/to/iPhone_4.7_10.3.3_14G60_Restore.ipsw out/ios10-root.img 6G
```

## Current Status & Next Bring-Up Milestones
- **Green macOS CI & Audited Kernel (Patches `0001`–`0019`):** `mach.development.santoni` (`xnu-4570.1.46`) compiles and links cleanly on `macos-15-intel` with 0 LSE/PAC/PAN/Apple-`S3_*` instructions, restored AArch32 EL0 vectors/syscalls, live 720×1280 24bpp framebuffer console, `SantoniPlatformExpert`, `SantoniCPU` + QGIC2 + PSCI SMP, and `mockfs` (`rd=md0`) 64-bit + 32-bit PID 1 probes.
- **First Real Redmi 4X Hardware Boot:** Bare-metal shim booted on MSM8937 (`MIDR=0x410FD034`, `MPIDR=0x80000100`, `MMFR0 tg16=0`), unpacked XNU to `0x98000000`, and entered `start_first_cpu` (Stage 0 white bar). Patch `0019` (`#undef __ARM_16K_PG__`) fixes the `#ifdef __ARM_16K_PG__` 16 KiB page-table bug for Cortex-A53 MMU enable.
- **Next (Milestone 3):** Verify Stage 1 → live console → PID 1 on Redmi 4X, then port built-in HFS+ (`hfs-407.1.3`), AMFI/AKS/Sandbox/IOWatchdog stubs, 24bpp `IOMobileFramebuffer` + `IOSurface`, and FT5435 touch + power/volume keys.
