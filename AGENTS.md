# AGENTS.md — Antigravity / AI Agent Instructions for `ios10-santoni`

Read [HANDOFF.md](HANDOFF.md) before making changes.

## Project Goal
Port **64-bit iOS 10.3.3 (`14G60`, iPhone 6s / `iPhone8,1` / `N71AP`)** — the last iOS release that runs **32-bit (`armv7`/`armv7s` AArch32 EL0)** apps alongside 64-bit apps — to the **Xiaomi Redmi 4X (`santoni`, Qualcomm MSM8937 / MSM8940, octa-core ARMv8.0-A Cortex-A53, 4 KiB pages, QGIC2, Adreno 505)** using open-source **`xnu-4570.1.46`** compiled on GitHub Actions macOS runners.

## Mandatory Attribution & Git Rules
- **Attribution (user-requested):** Keep the **Gemini 4 Neon** disclaimer in `README.md` and include the trailer on **every** commit pushed to `dobmen/ios10-santoni`:
  ```
  Co-authored-by: Gemini 4 Neon <gemini-neon@users.noreply.github.com>
  ```
- Never modify global git config (`--global`).
- Never commit Apple binary artifacts (`*.ipsw`, `*.dmg`, `resources/n71ap.adt`, `resources/santoni_appended_dtbs.bin`, `out/`, `*.img`).

## Patch & Build Discipline
- Upstream kernel base is **`https://github.com/apple-oss-distributions/xnu.git`** at exact tag **`xnu-4570.1.46`**.
- **NEVER** redirect `git diff` with PowerShell `>` (writes UTF-16LE). Always use `git diff --output=...` (UTF-8, LF).
- Keep all `.sh` and `.yml` files with pure **LF** line endings.
- Before pushing any patch, verify:
  1. Every patch in `xnu/patches/*.patch` applies cleanly in order to pristine `xnu-4570.1.46` (`git apply --check` + `git apply`).
  2. `bash shim/build.sh` and `bash tests/run_tests.sh` pass cleanly.
- CI runs on **`macos-15-intel`** (avoid `macos-15` arm64 runners unless needed — they hit GitHub capacity outages) and automatically runs `tools/audit_kernel_a53.py` asserting **0 LSE/PAC/LDAPR, 0 PAN, 0 Apple `S3_*` sysregs, and true 4 KiB page granule**.

## Critical Hardware Facts (`santoni` / Cortex-A53)
- **4 KiB page granule ONLY (`MMFR0.TGran16 == 0`):** NEVER `#define __ARM_16K_PG__ 0` in `SANTONI.h` because `osfmk/arm64/proc_reg.h` uses `#ifdef __ARM_16K_PG__`! Keep `#undef __ARM_16K_PG__`.
- **No Apple PMU / no GICv3 / no PAN / no LSE / no PAC:** Cortex-A53 is ARMv8.0-A with memory-mapped QGIC2 (`GICD 0x0b000000`, `GICC 0x0b002000`, `VTIMER_INTID = 20`, `IPI_SGI = 1`).
- **Continuous splash framebuffer:** PA `0x90001000`, `720x1280`, **24-bit BGR** (`stride = 2160` bytes).
- **RAM layout:** `PHYS_BASE = 0x98000000`, `MEM_SIZE = 0x28000000` (640 MiB, strictly above Qualcomm XPU carve-outs ending at `0x92280000`).
- **Qualcomm LK DTB requirement:** `shim/out/Image` needs `resources/santoni_appended_dtbs.bin` appended (`tools/extract_santoni_dtbs.py`) for `fastboot boot` on real Redmi 4X hardware.
- **Reference repo for hardware drivers:** `https://github.com/console-ramoops/ios-santoni.git` (XNU 8796 Redmi 4X bring-up — use its MMIO addresses, HFS+, AMFI/AKS/Sandbox, 24bpp IOMFB/IOSurface, and FT5435 touch/button logic as reference when porting to `xnu-4570.1.46`).
