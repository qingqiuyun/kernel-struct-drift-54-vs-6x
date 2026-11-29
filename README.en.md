# Nebula Kernel Research — Kernel Structure Drift Between Linux 5.4 and 6.x

> 中文版本：[`README.md`](README.md) · English audit report: [`KERNEL_CONFIG_AUDIT.en.md`](KERNEL_CONFIG_AUDIT.en.md)

> This repository collects **completed and verifiable** kernel structure analysis, offset-extraction methods, and defense-mechanism observations, together with a GPU (KGSL) race-condition research sample `ex.c` provided by the researcher (used only for offset cross-validation).

---

## 1. Research Background

- **Target platform**: vivo Y31s (PD2054), `holi` / SM4350, Android 11, Linux **5.4.210** (VA39 layout).
- **Comparison target**: public kernel security research code for **6.x GKI** (kernels 6.1/6.6, VA52 layout).
- **Core question**: the same kernel subsystem underwent systematic structural drift between two kernel generations one release apart — enough to invalidate cross-platform analysis.

The target platform's kernel source was assembled from the CodeLinaro KAMORTA baseline (`LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0`) and the LineageOS `android_kernel_oneplus_sm4350` reference device tree; the entire build and extraction workflow is reproducible.

## 2. Core Finding 1: Structural Redesign of `rt_mutex_waiter`

The two kernel generations model the "RT mutex waiter" control block in fundamentally different ways:

| Item | Linux 5.4 (measured from local vmlinux DWARF) | Linux 6.x (public v6.6 source definition) |
|---|---|---|
| Tree-node model | two bare `struct rb_node` (24 B each), `prio`/`deadline` grouped at the end | two `struct rt_waiter_node` (32 B each), each carrying its own `prio` + `deadline` |
| `task` / `lock` offsets | `0x30` / `0x38` | `0x50` / `0x58` (shifted by `0x20`) |
| Extra fields | none | `wake_state`(`0x60`), `ww_ctx`(`0x68`) |
| Structure size | 80 B | 112 B |

**Root cause**: 6.x moved the sort keys from the waiter level down to the tree-node level (`rt_waiter_node = rb_node + prio + deadline`). The v6.6 source comment states the design motive explicitly: "a waiter goes in two separate trees and they need their own copy of the sort keys because of different locking requirements". The full field-by-field offset comparison is in [`RT_MUTEX_WAITER_54_vs_6x.md`](RT_MUTEX_WAITER_54_vs_6x.md).

## 3. Core Finding 2: Reverse Drift of `task_struct` Offsets

| Field group | 5.4 vs 6.x drift |
|---|---|
| Scheduler fields (`usage` / `prio` / `normal_prio`) | 5.4 is **0x30 earlier** than 6.x |
| PI fields (`pi_lock` / `pi_waiters` / `pi_top_task` / `pi_blocked_on`) | 5.4 is **0x68 later** than 6.x |

The two groups drift in opposite directions, so **the entire offset table cannot be shifted by a single constant** — this is the direct reason naive porting approaches fail.

## 4. DWARF Offset Extraction and `target.h` Generation

Workflow (reproducible with `extract_offsets.py`):

1. Compile a `vmlinux` with DWARF using `CONFIG_DEBUG_INFO=y` + `KALLSYMS_ALL=y`;
2. Read the symbol table with `llvm-nm`, extract symbol offsets relative to `_text` → `SYM_*` macros;
3. Read DWARF with `pahole -C <struct> vmlinux`, extract struct member offsets → `OFF_*` macros;
4. Aggregate into `target.h` (27 symbol offsets + 73 struct field offsets); generation details and 5.4/6.x differences for NOT_FOUND items are in [`OFFSETS_REPORT.md`](OFFSETS_REPORT.md).

> The early shell version was replaced by Python because bash overflowed on large hexadecimal arithmetic; the pahole field regex and 5.4 field-name differences (e.g. `buffers/nrbufs/curbuf`) were also fixed.

### 4.1 Independent Cross-Validation: 5.4 Offsets in `ex.c`

The included `ex.c` (researcher-provided, 2,157 lines) is a research sample targeting Qualcomm KGSL (`/dev/kgsl-3d0`) race conditions. Several `task_struct` accesses use hardcoded offsets. Two of them match the `target.h` values independently extracted from vmlinux DWARF **byte for byte**:

| Field | `ex.c` hardcoded value | `target.h` (DWARF measurement) | Result |
|---|---|---|---|
| `task_struct.comm` | `0x7F0` (located via `MARKER_NAME`) | `0x7f0` | match |
| `task_struct.cred` | `0x7e8` (physical-read test) | `0x7e8` | match |

This provides **independent cross-validation** of the Section 4 DWARF extraction — two unrelated paths (local vmlinux DWARF vs. hardcoded constants in a real-device sample) reach the same conclusion for key 5.4 `task_struct` field offsets.

It should be noted that symbols in `ex.c` are anchored to `kbase` (runtime kernel base), e.g. `init_cred = kbase + 0x24D90D0`, while `target.h` `SYM_*` values are anchored to `_text` (e.g. `SYM_init_cred = 0x1869b80`). The two use **different bases and different kernel builds**, so the numbers are not directly comparable and this repository does not perform equivalence conversion between them.

## 5. Defense-Mechanism Observations (Android 11 / 5.4)

The following are all from real-device logs or kernel configuration measurements, not speculation:

- **KernelSnitch side channel fails**: real-device logs show `KernelSnitch mm_struct leak failed` ×6 and `prepare_kernel_page retry 1/12...`. The tool hardcodes the VA39/48/52 `IDENTITY_START/END` segments and is fragile against newer layouts; the side-channel scan cannot reliably locate `mm_struct` on the target kernel.
- **physmap base-constant cancellation**: `P0_DATA_ALIAS_CONST(x) = P0_PAGE_OFFSET | ((x - KIMAGE_TEXT_BASE) + delta)`, where `delta = P0_KERNEL_PHYS_LOAD - P0_PHYS_OFFSET`. Real-device logs prove that when both base constants are changed synchronously while `delta` stays the same, all alias addresses remain exactly unchanged — changing only the base has no effect on behavior.
- **`PANIC_ON_OOPS=y`**: confirmed from the kernel `.config`. It turns probe failures from "silent retries" into "immediate reboot", effectively blocking side-channel attacks that require repeated trial and error.
- **`kptr_restrict`**: Android typically sets it to 2 in init.rc; `/proc/kallsyms` returns all zeros for non-root, making direct symbol reads unusable.
- **VA layout constants invalidated**: the target kernel uses VA39 (`PAGE_OFFSET=0xffffff8000000000`), while 6.x research code typically hardcodes VA52 (`0xffffffc000000000`), causing cross-version mismatch.

From a **configuration-hardening** perspective, the baseline already enables CFI, Shadow Call Stack, KPTI, PAN, KASLR, SELinux, HARDENED_USERCOPY, and the full Spectre mitigation set; weaknesses concentrate on module signature verification, the unprivileged-BPF default, and information-exposure surface. See [`KERNEL_CONFIG_AUDIT.en.md`](KERNEL_CONFIG_AUDIT.en.md) for the full KSPP/GKI/CIS baseline comparison, 14 findings, and hardening roadmap.

## 6. Project Status and Boundaries

| Item | Status |
|---|---|
| Kernel baseline build / DTS merge / compatibility patch | Complete |
| vmlinux build with DWARF / offset extraction / `target.h` | Complete |
| 5.4 vs 6.x structure difference analysis | Complete |
| Weaponization / live debugging of real-device privilege escalation | Excluded from this repository |
| GPU (KGSL) race research sample `ex.c` | Included, only for 5.4 offset cross-validation (see §4.1) |
| External promotional material | Excluded from this repository |

`ex.c` is archived here as a pre-existing sample provided by the researcher, **only to corroborate 5.4 structure offsets**. This repository provides no compilation method, running steps, or weaponization guidance for the sample; its positioning remains **academic analysis material on kernel structure differences and defense mechanisms**.

## 7. File List

| File | Description |
|---|---|
| `README.md` / `README.en.md` | Repository overview (Chinese / English) |
| `RT_MUTEX_WAITER_54_vs_6x.md` / `.en.md` | `rt_mutex_waiter` field-by-field offset comparison (core paper table) |
| `KERNEL_CONFIG_AUDIT.md` / `.en.md` | Kernel config static audit and hardening report (KSPP/GKI/CIS comparison, 14 findings) |
| `OFFSETS_REPORT.md` | `target.h` offset-extraction report |
| `target.h` | Final offset table (27 symbols + 73 fields) |
| `ex.c` | GPU (KGSL) race research sample; 5.4 offset cross-validation (see §4.1) |
| `extract_offsets.py` | DWARF offset-extraction script |
| `kallsyms_from_bootimg.py` | boot.img → kallsyms offline reconstruction (VA39/48/52 supported) |
| `SLIDE_LEAK_MECHANISM.md` | Source-level analysis of the 6.x KASLR leak mechanism |
| `PATCHES.md` | Build errors → causes → patches |
| `C_DRIVER_FIX_GUIDE.md` | Cross-version C driver fix methods |
| `HANDOVER.md` | Project handover document |
| `build_full_kernel.sh` / `test_dtbs.sh` / `merge_holi_dts.sh` | Kernel build and DTS toolchain |
| `holi-compat.patch` | Minimal compatibility patch |

## 8. Reproduction Commands

```bash
pahole -C rt_mutex_waiter /path/to/vmlinux     # extract structure offsets
python3 extract_offsets.py                      # generate target.h
python3 kallsyms_from_bootimg.py boot.img --out kallsyms_out
```
