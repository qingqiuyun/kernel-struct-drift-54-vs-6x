# vivo Y31s (Holi / SM4350) Kernel Configuration Static Audit and Hardening Report

> **Public Version Note**: This document is a redacted public research version. To make it suitable for public release, the original report ID was generalized, the classification label was adjusted, and wording implying a commissioning relationship was removed. **All technical findings — configuration items, CVEs, attack-surface analysis and hardening recommendations — are preserved verbatim.** The device model, kernel version and build provenance are publicly verifiable technical information and are not personal or commercial secrets requiring redaction. For the original Chinese version, see [`KERNEL_CONFIG_AUDIT.md`](KERNEL_CONFIG_AUDIT.md).

| Item | Value |
| --- | --- |
| Report ID | KSA-2026-001 (public-version ID) |
| Report version | v1.0 (public redacted version) |
| Analysis date | 2026-11-29 |
| Analysis target | vivo Y31s kernel build kit + `config.txt` (Linux/arm64 5.4.210-qgki) |
| Analysis type | **Static configuration security audit + build-chain security review** (penetration-test preparation / configuration-audit stage) |
| Classification | Public / academic research use |

> **Important Scope Statement**: This analysis covers only the kernel configuration file (`.config`) and build-kit scripts/patches provided by the researchers. No running target device, complete compilable kernel source tree, or online test environment was available, so **no dynamic penetration testing, exploit validation, fuzzing, or attacks against any online system were performed**. All conclusions are based solely on static analysis of the configuration text and build scripts, and belong to the "configuration audit / threat modeling" stage of a penetration-testing workflow. Any subsequent dynamic testing requires separate written authorization.

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Test Scope and Authorization Boundaries](#2-test-scope-and-authorization-boundaries)
3. [Target System Overview](#3-target-system-overview)
4. [Methodology and Limitations](#4-methodology-and-limitations)
5. [Risk Rating Criteria](#5-risk-rating-criteria)
6. [Findings Summary](#6-findings-summary)
7. [Detailed Findings](#7-detailed-findings)
8. [Security Baseline Compliance Matrix (Hardening Already in Place)](#8-security-baseline-compliance-matrix-hardening-already-in-place)
9. [Build Chain and Supply Chain Security Review](#9-build-chain-and-supply-chain-security-review)
10. [Hardening Recommendations Roadmap](#10-hardening-recommendations-roadmap)
11. [Audit Conclusion](#11-audit-conclusion)
12. [Appendix](#appendix)

---

## 1. Executive Summary

This audit performs a systematic security review of the kernel configuration file and accompanying build kit for the vivo Y31s (Qualcomm Holi / SM4350 platform, Linux 5.4.210 GKI), evaluated against the KSPP (Kernel Self Protection Project), the Android GKI security baseline, and CIS kernel-hardening recommendations.

**Overall assessment**: This kernel configuration performs **well in memory protection and exploit mitigation**. Stack protection (`STACKPROTECTOR_STRONG`), Shadow Call Stack (`SHADOW_CALL_STACK`), Control-Flow Integrity (`CFI_CLANG`), strict kernel/module memory permissions (`STRICT_KERNEL_RWX` / `STRICT_MODULE_RWX`), KPTI (`UNMAP_KERNEL_AT_EL0`), PAN, KASLR, SELinux, `HARDENED_USERCOPY`, and all mainstream Spectre/Meltdown mitigations are enabled. These settings significantly raise the bar for local privilege escalation and kernel exploitation.

**The main weaknesses fall into four categories**:

1. **Kernel module signature verification missing** (`CONFIG_MODULE_SIG is not set`, while `CONFIG_MODULES=y` and `CONFIG_MODULE_UNLOAD=y`) — the kernel accepts unsigned modules and relies solely on the upper-layer SELinux policy as a defense.
2. **Unprivileged BPF not disabled by default** (`CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set`) with `BPF_JIT_ALWAYS_ON=y` — a high-value local privilege-escalation attack surface on a 5.4 kernel.
3. **Large kernel address/configuration exposure surface** (`CONFIG_KALLSYMS_ALL=y`, `CONFIG_IKCONFIG_PROC=y`, `CONFIG_DEBUG_KERNEL/DEBUG_INFO=y`) — eases gadget location and offset discovery for attackers.
4. **Build-chain reproducibility and supply-chain issues** (`KCFLAGS=-Wno-error` globally suppresses warnings, documentation/archives inconsistent, reference repository not pinned to a commit).

In total, **1 high-severity, 4 medium-severity, 4 low-severity, and 3 informational findings** were recorded, with prioritized hardening recommendations. No hardcoded credentials, backdoor code, or clear signs of malicious supply-chain tampering were found.

---

## 2. Test Scope and Authorization Boundaries

### 2.1 In Scope

- `config.txt`: Linux/arm64 5.4.210-qgki kernel configuration file (6,560 lines; 1,869 enabled items, 34 modules, 3,193 explicitly disabled).
- `vivo_y31s_kernel_build_kit.tar.gz`, containing:
  - `build_full_kernel.sh` (full kernel build script)
  - `merge_holi_dts.sh` (cross-version device-tree merge script)
  - `test_dtbs.sh` (device-tree compile test script)
  - `holi-compat.patch` (compatibility patch, 26 file changes)
  - `PATCHES.md`, `C_DRIVER_FIX_GUIDE.md` (build documentation)
  - `holi-merge-artifacts.tar.gz` (1,130 dts/dtsi files + 1 header file)

### 2.2 Out of Scope

- A running vivo Y31s device, its bootloader / TrustZone / RPMB / AVB key hierarchy.
- Android user space, actual SELinux policy content, system partition images, OTA channels.
- The complete kernel C source tree (only `.config` and device trees were provided, no driver source).
- Any dynamic exploitation, side-channel, hardware, or social-engineering testing.

### 2.3 Authorization Statement

This report is produced under an "authorized penetration test" statement and is strictly limited to **defensive security assessment**; it does not constitute unauthorized access to any third-party system. If the audited object is another party's device or a commercial product, written authorization from the device owner/vendor must be obtained before any dynamic testing.

---

## 3. Target System Overview

| Attribute | Value |
| --- | --- |
| Target device | vivo Y31s (based on Qualcomm Holi / SM4350) |
| Kernel version | Linux/arm64 **5.4.210**, `CONFIG_LOCALVERSION="-qgki"` |
| Kernel type | GKI (Generic Kernel Image) style, `-qgki` suffix |
| Compiler | AOSP Clang 11.0.2 (r383902b), LTO + ThinLTO + CFI |
| Architecture | ARM64, 4K pages, 39-bit VA, 48-bit PA, up to 8 cores |
| Security module | SELinux (`CONFIG_SECURITY_SELINUX=y`) |
| Verified boot | `CONFIG_DM_VERITY=y` + `CONFIG_DM_VERITY_AVB=y` |
| Baseline source | CodeLinaro `msm-5.4` @ `LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0` |
| Reference source | LineageOS `android_kernel_oneplus_sm4350` @ `lineage-24.0` (5.4.302) |

> Kit purpose: merge the 5.4.302 Holi device trees (dts/dtsi) into the 5.4.210 baseline kernel and build Image / dtb / dtbo. This falls under kernel porting/customization engineering; this report focuses on its configuration security properties and build-chain security.

---

## 4. Methodology and Limitations

### 4.1 Methodology

- **Configuration baseline comparison**: compare each security-relevant `.config` item against KSPP recommended settings, the Android GKI hardening baseline, and CIS Linux Kernel Hardening recommendations.
- **Attack-surface inventory**: enumerate enabled syscall families, filesystems, network protocols, debug interfaces, BPF/eBPF, and tracing subsystems.
- **Mitigation mapping**: map enabled hardening items to the vulnerability classes they mitigate (memory corruption, Spectre/Meltdown, stack overflow, ROP/JOP, etc.).
- **Build-chain review**: supply-chain and reproducibility analysis of 4 scripts, 1 patch, and 2 documents.
- **Threat modeling**: assess risk under the typical Android attacker model of "a non-privileged application with local code execution".

### 4.2 Limitations

| Limitation | Impact |
| --- | --- |
| No running device / no dynamic environment | Cannot verify runtime effectiveness after boot (e.g. sysctl values, actual SELinux policy) |
| No complete kernel source | Cannot audit driver C code for concrete vulnerabilities or perform patch-level code review |
| Incomplete archived artifacts | Cannot verify reproducible builds (see F-11) |
| Inherent limits of static analysis | The actual safety of some options depends on subtle kernel-version differences and vendor backports; final confirmation requires source |

---

## 5. Risk Rating Criteria

| Level | Definition |
| --- | --- |
| **High** | Directly or significantly lowers the bar for local privilege escalation / kernel code execution, without an effective compensating control |
| **Medium** | Expands attack surface or leaks information needed for exploitation; compensating controls exist but risk is non-negligible |
| **Low** | Insufficient hardening depth or options that should not be enabled in production; exploitation preconditions are demanding |
| **Info** | Requires context to judge, or serves as a complementary observation for defense in depth |

---

## 6. Findings Summary

| ID | Finding | Severity | Key Evidence |
| --- | --- | --- | --- |
| F-01 | Kernel module signature verification not enabled | **High** | `# CONFIG_MODULE_SIG is not set` + `CONFIG_MODULES=y` + `CONFIG_MODULE_UNLOAD=y` |
| F-02 | Unprivileged BPF not disabled by default, JIT always on | **Medium** | `# CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set` + `CONFIG_BPF_JIT_ALWAYS_ON=y` |
| F-03 | Large kernel symbol and configuration exposure | **Medium** | `CONFIG_KALLSYMS_ALL=y` + `CONFIG_IKCONFIG_PROC=y` + `CONFIG_DEBUG_INFO=y` |
| F-04 | First-generation io_uring subsystem enabled | **Medium** | `CONFIG_IO_URING=y` (several severe CVEs in 5.4-era kernels) |
| F-05 | Multiple debug options enabled in production build | **Low** | `CONFIG_DEBUG_KERNEL=y` / `DEBUG_INFO=y` / `DEBUG_LIST=y` / `SCHED_DEBUG=y` |
| F-06 | dmesg not restricted from unprivileged reads | **Low** | `# CONFIG_SECURITY_DMESG_RESTRICT is not set` |
| F-07 | Lockdown / IMA / EVM integrity verification not enabled | **Low** | `SECURITY_LOCKDOWN_LSM` / `IMA` / `EVM` not set |
| F-08 | Dynamic tracing and performance events attack surface | **Low** | `CONFIG_KPROBES=y` / `UPROBES=y` / `PERF_EVENTS=y` / `TRACEPOINTS=y` |
| F-09 | Build script globally suppresses compiler warnings (`-Wno-error`) | **Medium** | `build_full_kernel.sh: KCFLAGS="${KCFLAGS:--Wno-error}"` |
| F-10 | Reference repository not pinned to a commit, supply-chain drift | **Low** | `C_DRIVER_FIX_GUIDE.md: git clone --depth 1 --branch lineage-24.0` |
| F-11 | Archived artifacts inconsistent with documentation, reproducibility questionable | **Low** | Docs claim defconfig + 80 headers in archive; actual: 1 header, no defconfig |
| F-12 | FORTIFY_SOURCE not explicitly enabled (needs verification) | **Info** | Only `CONFIG_ARCH_HAS_FORTIFY_SOURCE=y` present, no `CONFIG_FORTIFY_SOURCE=y` |
| F-13 | dm-verity does not verify root hash signature (AVB compensates) | **Info** | `# CONFIG_DM_VERITY_VERIFY_ROOTHASH_SIG is not set` + `CONFIG_DM_VERITY_AVB=y` |
| F-14 | Hardcoded paths and temporary directory dependencies | **Info** | `/workspace`, `/tmp/vendor_full`, `/tmp/repo_sm4350` in `merge_holi_dts.sh` |

---

## 7. Detailed Findings

### F-01 Kernel Module Signature Verification Not Enabled (High)

**Configuration evidence**

```
CONFIG_MODULES=y
CONFIG_MODULE_UNLOAD=y
# CONFIG_MODULE_FORCE_LOAD is not set
# CONFIG_MODULE_SIG is not set
```

**Analysis**
The kernel is configured with loadable modules (`MODULES=y`) and module unloading (`MODULE_UNLOAD=y`), but **module signature verification is completely disabled** (`MODULE_SIG` not set). The kernel therefore does not validate module provenance in `init_module()` / `finit_module()`, and any context able to trigger module loading can load arbitrary kernel code.

**Attack path**
Under the typical Android threat model, calling `init_module` directly is usually blocked by SELinux policy (e.g. `neverallow`), so a compensating control exists. However, the following scenarios amplify the risk:

- SELinux is disabled, in permissive mode, or misconfigured;
- another kernel vulnerability elevates the attacker to a context permitted to load modules;
- `CONFIG_MODULE_UNLOAD=y` lets a malicious module replace/unload existing modules, increasing persistence and anti-forensics room.

**Impact**: once the upper-layer compensating control fails, an attacker can load arbitrary kernel modules, achieving Ring 0 code execution, bypassing all kernel-mode protections, and hiding processes/files.

**Recommendations**

1. If dynamic module loading is unnecessary, the most thorough fix is to **disable `CONFIG_MODULES`** and compile required drivers statically (`=y`).
2. If modules must remain, enable and enforce signature verification:
   ```
   CONFIG_MODULE_SIG=y
   CONFIG_MODULE_SIG_ALL=y
   CONFIG_MODULE_SIG_SHA256=y
   CONFIG_MODULE_SIG_FORCE=y
   ```
3. Disable `CONFIG_MODULE_UNLOAD` (production kernels rarely need module unloading).
4. Keep `# CONFIG_MODULE_FORCE_LOAD is not set` (currently correct).

---

### F-02 Unprivileged BPF Not Disabled by Default, JIT Always On (Medium)

**Configuration evidence**

```
CONFIG_BPF=y
CONFIG_BPF_SYSCALL=y
CONFIG_BPF_JIT=y
CONFIG_BPF_JIT_ALWAYS_ON=y
# CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set
```

**Analysis**
With `CONFIG_BPF_UNPRIV_DEFAULT_OFF` unset, the boot-time default of `kernel.unprivileged_bpf_disabled` is **0**, meaning **unprivileged processes may use the bpf(2) syscall**. `BPF_JIT_ALWAYS_ON=y` additionally forces all BPF programs through the JIT path.

On Linux 5.4, unprivileged eBPF is one of the most prolific local privilege-escalation attack surfaces historically (e.g. CVE-2020-8835, CVE-2021-3490 involve eBPF verifier/ALU flaws), and the JIT path introduces JIT spraying and JIT memory-permission issues.

**Compensating control**: Android typically sets `kernel.unprivileged_bpf_disabled=1` in init.rc or SELinux and seccomp-filters `bpf(2)`. But the permissive configuration default means the attack surface is directly exposed whenever the compensating control is missing.

**Recommendations**

1. Enable `CONFIG_BPF_UNPRIV_DEFAULT_OFF=y` so the default is 1.
2. Pin it explicitly via boot parameters or an init script:
   ```
   kernel.unprivileged_bpf_disabled=1
   ```
3. If eBPF is unnecessary, block the `bpf(2)` syscall directly in the seccomp policy.

---

### F-03 Large Kernel Symbol and Configuration Exposure (Medium)

**Configuration evidence**

```
CONFIG_KALLSYMS=y
CONFIG_KALLSYMS_ALL=y
CONFIG_IKCONFIG=y
CONFIG_IKCONFIG_PROC=y
CONFIG_DEBUG_INFO=y
```

**Analysis**

- `KALLSYMS_ALL=y` exports all kernel symbols (including static functions and data-structure symbols) to kallsyms; reading `/proc/kallsyms` yields function addresses.
- `IKCONFIG_PROC=y` exposes the full kernel configuration at `/proc/config.gz`.
- `DEBUG_INFO=y` makes `vmlinux` carry full debug information (structure layouts, type definitions).

Together, these greatly reduce the hardest part of kernel exploitation — **locating gadget addresses and structure offsets**. Even with KASLR (`RANDOMIZE_BASE=y`), an attacker can derive the base address and relative offsets from kallsyms.

**Compensating control**: Android usually restricts ordinary apps from reading `/proc/kallsyms` (all zeros) and `/proc/config.gz` via SELinux, with `kptr_restrict=2`. Production kernels should still minimize exposure by default.

**Recommendations**

1. Set `CONFIG_KALLSYMS_ALL=n` in production builds (keep `KALLSYMS=y` for oops backtraces).
2. Disable `CONFIG_IKCONFIG_PROC` (keep `IKCONFIG=y` for debug builds only).
3. Disable `CONFIG_DEBUG_INFO` in production and archive the symbolized `vmlinux` separately for offline debugging.
4. Ensure `kernel.kptr_restrict=2` is set at boot.

---

### F-04 First-Generation io_uring Subsystem Enabled (Medium)

**Configuration evidence**

```
CONFIG_IO_URING=y
```

**Analysis**
Linux 5.4 is an early version after io_uring's introduction. The subsystem produced multiple high-severity vulnerabilities during 5.4–5.10, including:

- **CVE-2021-3490**: eBPF ALU32 out-of-bounds read/write (combinable with io_uring);
- **CVE-2022-2602 / CVE-2023-2162**: io_uring-related UAF and privilege escalation;
- various out-of-bounds accesses and races via `io_uring` and `IORING_OP_*` operations.

io_uring exposes complex kernel object lifetime management through a small number of syscalls and has been a hot attack surface for Android local privilege-escalation research in recent years.

**Recommendations**

1. Assess whether any vivo Y31s component actually depends on io_uring; if not, disable `CONFIG_IO_URING`.
2. If it must remain, ensure io_uring security patches are backported and restrict ordinary apps from `io_uring_setup` / `io_uring_enter` / `io_uring_register` via seccomp.

---

### F-05 Multiple Debug Options Enabled in Production Build (Low)

**Configuration evidence**

```
CONFIG_DEBUG_KERNEL=y
CONFIG_DEBUG_INFO=y
CONFIG_DEBUG_LIST=y
CONFIG_DEBUG_BUGVERBOSE=y
CONFIG_SCHED_DEBUG=y
```

**Analysis**
These options are valuable for development (`DEBUG_LIST` detects list corruption, `DEBUG_BUGVERBOSE` prints detailed BUG info), but in a production kernel they:

- increase image size and runtime overhead;
- `DEBUG_BUGVERBOSE` leaks source file, function name and line number on oops, revealing internals;
- give attackers more runtime feedback.

**Recommendation**: disable the above in the production defconfig, keeping only `PANIC_ON_OOPS=y` and necessary panic handling.

---

### F-06 dmesg Not Restricted from Unprivileged Reads (Low)

**Configuration evidence**

```
# CONFIG_SECURITY_DMESG_RESTRICT is not set
```

**Analysis**
When unset, unprivileged users can read kernel logs via `dmesg`. Android usually restricts this via SELinux, but the permissive kernel-level default is an unnecessary exposure surface.

**Recommendation**: enable `CONFIG_SECURITY_DMESG_RESTRICT=y` and set `kernel.dmesg_restrict=1`.

---

### F-07 Lockdown / IMA / EVM Integrity Verification Not Enabled (Low)

**Configuration evidence**

```
CONFIG_INTEGRITY=y
# CONFIG_IMA is not set
# CONFIG_EVM is not set
# CONFIG_SECURITY_LOCKDOWN_LSM is not set
```

**Analysis**
`INTEGRITY=y` is enabled, but IMA (Integrity Measurement Architecture), EVM (Extended Verification Module), and the Lockdown LSM are not. This limits the kernel's ability to enforce runtime file integrity and module/firmware load verification.

**Compensating control**: Android Verified Boot (AVB) + dm-verity provide the primary protection for system-partition read-only integrity, so the mobile risk is partly offset.

**Recommendation**: for higher-security scenarios, evaluate enabling `CONFIG_SECURITY_LOCKDOWN_LSM` to block direct user-space access to kernel memory and hibernation snapshots. IMA/EVM applicability on Android needs separate evaluation.

---

### F-08 Dynamic Tracing and Performance Events Attack Surface (Low)

**Configuration evidence**

```
CONFIG_KPROBES=y
CONFIG_UPROBES=y
CONFIG_JUMP_LABEL=y
CONFIG_PERF_EVENTS=y
CONFIG_TRACEPOINTS=y
CONFIG_BPF_SYSCALL=y
```

**Analysis**
Kprobes/uprobes, tracepoints and perf_events together form the kernel's dynamic tracing capability. In the hands of an attacker with local code execution, these interfaces can be used to:

- hook kernel functions to steal data (e.g. keys, credentials);
- serve as an auxiliary primitive for certain exploits.

Android usually restricts ordinary apps from `perf_event_paranoid` and `tracefs` via SELinux.

**Recommendation**: disable `CONFIG_KPROBES` / `CONFIG_UPROBES` in production if there is no clear need; set `kernel.perf_event_paranoid=3` and restrict tracefs access.

---

### F-09 Build Script Globally Suppresses Compiler Warnings (Medium)

**Evidence** (`build_full_kernel.sh`, line 84)

```bash
export KCFLAGS="${KCFLAGS:--Wno-error}"   # suppress -Werror aborts from cross-version warnings
```

**Analysis**
The script defaults to globally setting `KCFLAGS=-Wno-error`, downgrading **all** compiler warnings to non-fatal. While the intent is to complete the build despite numerous warnings from cross-version merging, the side effects are:

- warnings such as `-Warray-bounds`, `-Wformat-overflow`, `-Wstringop-overflow` that **may indicate real memory-safety defects** are silently ignored;
- the production kernel loses an important early defect-detection layer provided by the compiler.

**Recommendations**

1. Keep `-Wno-error` for debugging/porting only, but **production builds must use a separate defconfig and strict KCFLAGS** (without `-Wno-error`).
2. Use an allowlist to exempt only known harmless cross-version warnings, e.g.:
   ```
   KCFLAGS="-Wno-error=unused-variable -Wno-error=deprecated-declarations"
   ```
3. Register and eliminate, one by one, the warnings introduced by patch `holi-compat.patch` to avoid long-term reliance on a global exemption.

---

### F-10 Reference Repository Not Pinned to a Commit, Supply-Chain Drift (Low)

**Evidence** (`C_DRIVER_FIX_GUIDE.md`, line 36)

```bash
git clone --depth 1 --branch lineage-24.0 \
    https://github.com/LineageOS/android_kernel_oneplus_sm4350.git kernel-ref2
```

**Analysis**
The build guide clones from the mutable branch `lineage-24.0`. A branch is a moving reference; upstream may merge new commits at any time, causing:

- different build results at different times, breaking reproducibility;
- potential malicious code injection (supply-chain poisoning) if upstream is compromised or a malicious commit is merged.

**Recommendations**

1. Pin to the audited commit:
   ```bash
   git clone https://github.com/LineageOS/android_kernel_oneplus_sm4350.git kernel-ref2
   cd kernel-ref2 && git checkout <PINNED_COMMIT_SHA>
   ```
2. Generate a SHA256 manifest for `holi-compat.patch` and `holi-merge-artifacts.tar.gz` and archive it with the build record.
3. Use an internal mirror to cache upstream source, avoiding direct public-network access at build time.

---

### F-11 Archived Artifacts Inconsistent with Documentation, Reproducibility Questionable (Low)

**Evidence**

- `PATCHES.md` line 129 claims the archive contains "1130 dts/dtsi + 80 new headers + defconfig".
- `build_full_kernel.sh` line 53 uses the existence of `holi_defconfig` as the condition for restoring the archive.
- Actually extracting `holi-merge-artifacts.tar.gz` yields: 1,130 dts/dtsi + **only 1 header** (`msm_ion_ids.h`), **no defconfig** and none of the other new headers.

**Analysis**
The actual archive contents diverge sharply from the documentation. Possible causes: the uploaded archive was trimmed, the documentation describes an earlier version, or headers are generated elsewhere in the build flow. Impact:

- cannot verify the "minimal patch" claim;
- `build_full_kernel.sh`'s restore logic may fail in a clean environment due to the missing defconfig;
- cannot audit the content of those "not provided" headers.

**Recommendations**

1. Complete the archive and verify with `git status` / `git diff`, ensuring `holi_defconfig` and all new headers are included.
2. Generate and verify SHA256:
   ```bash
   sha256sum holi-merge-artifacts.tar.gz holi-compat.patch
   ```
3. Clearly document all external build inputs and their checksums.

---

### F-12 FORTIFY_SOURCE Not Explicitly Enabled (Info)

**Evidence**

```
CONFIG_ARCH_HAS_FORTIFY_SOURCE=y
# No explicit CONFIG_FORTIFY_SOURCE=y or "is not set" line found
```

**Analysis**
`FORTIFY_SOURCE` provides bounds checking for `memcpy`/`strcpy`/`printf` families and is an important buffer-overflow mitigation. The configuration only shows the architecture support flag `ARCH_HAS_FORTIFY_SOURCE=y`, with no explicit `CONFIG_FORTIFY_SOURCE=y`. Kconfig location and defaults vary across kernel versions, so confirmation requires the final `.config` and compiler flags.

**Recommendation**: confirm `CONFIG_FORTIFY_SOURCE=y` in the final build artifacts, or check compiler flags for `-D_FORTIFY_SOURCE=2`. If absent, enable it.

---

### F-13 dm-verity Does Not Verify Root Hash Signature (Info)

**Evidence**

```
CONFIG_DM_VERITY=y
# CONFIG_DM_VERITY_VERIFY_ROOTHASH_SIG is not set
CONFIG_DM_VERITY_AVB=y
```

**Analysis**
`DM_VERITY=y` is enabled but `VERIFY_ROOTHASH_SIG` is not. However, `DM_VERITY_AVB=y` is enabled, indicating that root-of-trust verification is handled by Android Verified Boot (bootloader verifies vbmeta / hashtree signatures) — the standard Android approach, so **the risk is effectively compensated**.

**Recommendation**: confirm the AVB chain (bootloader lock state, vbmeta signature, rollback index) is correctly configured on the device. No kernel configuration change is required.

---

### F-14 Hardcoded Paths and Temporary Directory Dependencies (Info)

**Evidence** (`merge_holi_dts.sh`)

```bash
BASE=/workspace/kernel-base
SRC_DTS=/tmp/vendor_full
REF=/tmp/repo_sm4350
```

**Analysis**
The script hardcodes absolute paths and temporary directories under `/tmp`. On multi-user or shared build machines, `/tmp` is susceptible to preemption/poisoning by other local users (symlink attacks), which could merge a malicious device tree. Risk is low on a dedicated isolated build machine.

**Recommendation**: use paths relative to the script directory, or validate directory ownership and permissions before execution; use an isolated, non-shared working directory for builds.

---

## 8. Security Baseline Compliance Matrix (Hardening Already in Place)

The following hardening items are all correctly enabled; they are **strengths** of this kernel configuration and should be preserved in subsequent ports:

| Hardening | Configuration | Threat mitigated |
| --- | --- | --- |
| Stack protector | `CONFIG_STACKPROTECTOR_STRONG=y` | Stack buffer overflow |
| VMAP stack | `CONFIG_VMAP_STACK=y` | Cross-page stack overflow exploitation, guard page |
| Shadow Call Stack | `CONFIG_SHADOW_CALL_STACK=y` (+`SHADOW_CALL_STACK_VMAP`) | ROP return-address tampering |
| Control-Flow Integrity | `CONFIG_CFI_CLANG=y` + `CFI_CLANG_SHADOW` + `CFI_PERMISSIVE not set` | JOP/COP indirect-call hijacking |
| LTO + ThinLTO | `CONFIG_LTO_CLANG=y` / `THINLTO=y` | Cross-module optimization and CFI precision |
| Kernel/module memory permissions | `STRICT_KERNEL_RWX=y` / `STRICT_MODULE_RWX=y` | Writable code segments, executable data segments |
| KPTI | `CONFIG_UNMAP_KERNEL_AT_EL0=y` | Meltdown / user-space side-channel kernel reads |
| PAN | `ARM64_SW_TTBR0_PAN=y` / `ARM64_PAN=y` | Kernel-mode direct access to user space |
| KASLR | `RANDOMIZE_BASE=y` / `RANDOMIZE_MODULE_REGION_FULL=y` | Kernel address prediction |
| Spectre mitigations | `HARDEN_BRANCH_PREDICTOR` / `HARDEN_EL2_VECTORS` / `ARM64_SSBD` / `MITIGATE_SPECTRE_BRANCH_HISTORY` | Spectre v1/v2/v4, Branch History Injection |
| Hardened usercopy | `CONFIG_HARDENED_USERCOPY=y` (+`FALLBACK not set`) | copy_to/from_user out-of-bounds |
| Stack initialization | `CONFIG_INIT_STACK_ALL_ZERO=y` | Uninitialized stack-variable information leakage |
| Heap hardening | `SLAB_FREELIST_HARDENED` / `SLAB_FREELIST_RANDOM` / `SHUFFLE_PAGE_ALLOCATOR` | heap grooming / slab exploitation |
| SELinux | `CONFIG_SECURITY_SELINUX=y` | Mandatory access control |
| Static usermodehelper | `CONFIG_STATIC_USERMODEHELPER=y` | Privilege escalation via modprobe |
| seccomp | `CONFIG_SECCOMP=y` / `SECCOMP_FILTER=y` | Syscall filtering sandbox |
| /dev/mem disabled | `# CONFIG_DEVMEM is not set` | Direct physical-memory read/write via /dev/mem |
| Kexec / Crashdump disabled | `KEXEC` / `KEXEC_FILE` / `CRASH_DUMP` not set | Arbitrary kernel loading / memory-dump leakage |
| Debug filesystem disabled | `# CONFIG_DEBUG_FS is not set` | Kernel interfaces exposed via debugfs |
| User namespaces disabled | `# CONFIG_USER_NS is not set` | Namespace-related privilege-escalation surface |
| Forced module loading disabled | `# CONFIG_MODULE_FORCE_LOAD is not set` | Bypassing module verification symbols |

---

## 9. Build Chain and Supply Chain Security Review

| Check | Result | Notes |
| --- | --- | --- |
| Hardcoded credentials / API keys / private keys | ✅ None found | Scanned all scripts, patches, docs — no matches |
| Reverse shell / download-and-execute backdoor | ✅ None found | No `curl \| sh`, `nc -e`, `wget` execution patterns |
| Patch content audit | ✅ benign | All 26 file changes are dt-bindings header macros and Python3 syntax fixes in `gcc-wrapper.py` |
| Script shell robustness | ⚠️ fair | `build_full_kernel.sh` uses `set -euo pipefail` (good); `merge_holi_dts.sh` uses only `set -e` and hardcodes `/workspace`, `/tmp` paths |
| Download source pinning | ⚠️ unpinned | Reference repo cloned from a mutable branch (see F-10) |
| Artifact integrity checks | ❌ missing | No SHA256 / signature verification for patch or archive (see F-11) |
| Warning suppression | ⚠️ global | `-Wno-error` masks potential security warnings (see F-09) |
| Idempotency | ✅ good | Patch application uses `git apply --check --reverse`, safe to rebuild |

**Conclusion**: No malicious code or clear poisoning signs were found in the build chain. Main issues are confined to three engineering dimensions: **reproducibility, artifact integrity verification, and warning suppression**.

---

## 10. Hardening Recommendations Roadmap

### Phase 1: High priority (address immediately)

1. **F-01**: Disable `CONFIG_MODULES`, or enable `MODULE_SIG` + `MODULE_SIG_FORCE` + `MODULE_SIG_SHA256` and disable `MODULE_UNLOAD`.
2. **F-02**: Enable `CONFIG_BPF_UNPRIV_DEFAULT_OFF=y`, pin `kernel.unprivileged_bpf_disabled=1` at boot.
3. **F-04**: Evaluate and disable `CONFIG_IO_URING`, or restrict its syscalls with seccomp.

### Phase 2: Medium priority (next build cycle)

1. **F-03**: Disable `KALLSYMS_ALL`, `IKCONFIG_PROC`, `DEBUG_INFO` in production builds.
2. **F-09**: Remove `-Wno-error` in production builds; use allowlist exemptions instead.
3. **F-05/F-06**: Disable production debug options; enable `SECURITY_DMESG_RESTRICT`.
4. **F-12**: Confirm and enable `CONFIG_FORTIFY_SOURCE`.

### Phase 3: Low priority / engineering improvements

1. **F-07/F-08**: Evaluate the necessity of Lockdown LSM, kprobes/uprobes.
2. **F-10/F-11**: Pin reference repo commits, complete archive artifacts, establish SHA256 manifest.
3. **F-14**: Refactor hardcoded paths, isolate the build environment.

### Recommended key configuration snippet (production)

```ini
# Module security
# CONFIG_MODULES is not set          # preferred: fully disable dynamic modules
# or, if modules must remain:
CONFIG_MODULE_SIG=y
CONFIG_MODULE_SIG_ALL=y
CONFIG_MODULE_SIG_SHA256=y
CONFIG_MODULE_SIG_FORCE=y
# CONFIG_MODULE_UNLOAD is not set

# BPF
CONFIG_BPF_UNPRIV_DEFAULT_OFF=y

# Information-exposure reduction
# CONFIG_KALLSYMS_ALL is not set
# CONFIG_IKCONFIG_PROC is not set
# CONFIG_DEBUG_INFO is not set
CONFIG_SECURITY_DMESG_RESTRICT=y

# Optional hardening
CONFIG_FORTIFY_SOURCE=y
CONFIG_SECURITY_LOCKDOWN_LSM=y
# CONFIG_KPROBES is not set
# CONFIG_UPROBES is not set
# CONFIG_IO_URING is not set
```

---

## 11. Audit Conclusion

The vivo Y31s kernel configuration is at a **high level in terms of exploit mitigation**: CFI, Shadow Call Stack, KPTI, PAN, KASLR, SELinux and the full Spectre mitigation set are all in place, reflecting the strong security baseline of GKI. This is not a "swiss cheese" configuration.

The core risk identified is that the **last layer of defense in depth is incomplete**: missing module signature verification (F-01) and unprivileged BPF enabled by default (F-02) are the two items most worth fixing, as they directly determine whether an attacker can cross the Ring 0 threshold when upper-layer SELinux / sysctl compensating controls fail. Secondary to this, excessive exposure of symbol and configuration information (F-03) lowers the attack cost.

On the build-chain side, **no malicious behavior was found**, but the global `-Wno-error` exemption, unpinned reference repo commit, and archive/documentation mismatch weaken build reproducibility and early defect detection; these should be treated as engineering improvements.

> It must be reiterated that this report is a **static audit of configuration and build chain**, not a dynamic penetration-test conclusion for a real device. The practical exploitability of all findings requires further validation with explicit authorization and a real running environment.

---

## Appendix

### Appendix A: Major configuration categories covered by the audit

- General hardening / compiler mitigations (stack protector, FORTIFY, STRUCTLEAK, INIT_STACK)
- Memory and execution permissions (RWX, CFI, LTO, Shadow Call Stack, VMAP_STACK)
- Architecture mitigations (KPTI, PAN, SSBD, Spectre, KASLR)
- Module security (signing, unloading, forced loading)
- Syscall and subsystem attack surface (BPF, io_uring, kprobes, perf, userfaultfd)
- Information leakage (kallsyms, ikconfig, debug_info, dmesg)
- Integrity (SELinux, IMA, EVM, Lockdown, dm-verity, AVB)
- Filesystems and networking (FUSE, OverlayFS, io_uring, network protocol stack)
- Debug and panic handling (DEBUG_*, PANIC_ON_OOPS)

### Appendix B: Reference standards

- KSPP — Kernel Self Protection Project Recommended Settings
- Android Generic Kernel Image (GKI) security requirements
- CIS Benchmark — Linux Kernel Hardening
- MITRE ATT&CK — Privilege Escalation / Defense Evasion (kernel-mode techniques)
- Linux Kernel `Documentation/admin-guide/sysctl/` and Kconfig help text

### Appendix C: Key configuration status quick reference

| Configuration | Status | Rating |
| --- | --- | --- |
| `CONFIG_MODULE_SIG` | not set | High (F-01) |
| `CONFIG_BPF_UNPRIV_DEFAULT_OFF` | not set | Medium (F-02) |
| `CONFIG_KALLSYMS_ALL` / `IKCONFIG_PROC` | y | Medium (F-03) |
| `CONFIG_IO_URING` | y | Medium (F-04) |
| `CONFIG_STRICT_KERNEL_RWX` | y | Good |
| `CONFIG_CFI_CLANG` | y | Good |
| `CONFIG_STACKPROTECTOR_STRONG` | y | Good |
| `CONFIG_SHADOW_CALL_STACK` | y | Good |
| `CONFIG_UNMAP_KERNEL_AT_EL0` | y | Good |
| `CONFIG_SECURITY_SELINUX` | y | Good |
| `CONFIG_DEVMEM` | not set | Good |
| `CONFIG_HARDENED_USERCOPY` | y | Good |

---

*End of report — this document is a public redacted version, for defensive security research and academic analysis only.*
