# vivo Y31s（Holi / SM4350）内核配置静态审计与加固报告

> **公开版本说明**：本文档为脱敏后的公开研究版本。为适配公开发布，已泛化原报告编号、调整密级标识、去除委托关系相关措辞；**全部技术发现（配置项、CVE、攻击面分析、加固建议）原样保留**。设备型号、内核版本、构建来源均为公开可核验的技术信息，不属于需脱敏的个人或商业隐私。English version: [`KERNEL_CONFIG_AUDIT.en.md`](KERNEL_CONFIG_AUDIT.en.md).

| 项目 | 内容 |
| --- | --- |
| 报告编号 | KSA-2026-001（公开版编号） |
| 报告版本 | v1.0（公开脱敏版） |
| 分析日期 | 2026-11-29 |
| 分析对象 | vivo Y31s 内核构建工具包 + `config.txt`（Linux/arm64 5.4.210-qgki） |
| 分析类型 | **静态配置安全审计 + 构建链安全审查**（渗透测试准备 / 配置审计阶段） |
| 密级 | 公开 / 学术研究用途 |

> **重要范围声明**：本次分析仅包含研究者提供的内核配置文件（`.config`）与构建工具包脚本/补丁。分析过程未获得运行中的目标设备、可编译的完整内核源码树或联机测试环境，因此**未执行动态渗透、漏洞利用验证、Fuzzing 或任何针对在线系统的攻击行为**。本报告的全部结论均基于对配置文本与构建脚本的静态分析，属于渗透测试流程中的"配置审计 / 威胁建模"阶段成果。任何后续动态测试须另行取得书面授权。

---

## 目录

1. [执行摘要](#1-执行摘要)
2. [测试范围与授权边界](#2-测试范围与授权边界)
3. [目标系统概况](#3-目标系统概况)
4. [方法论与限制](#4-方法论与限制)
5. [风险评级标准](#5-风险评级标准)
6. [发现汇总](#6-发现汇总)
7. [详细发现](#7-详细发现)
8. [安全基线符合性矩阵（已落实的加固）](#8-安全基线符合性矩阵已落实的加固)
9. [构建链与供应链安全审查](#9-构建链与供应链安全审查)
10. [加固建议路线图](#10-加固建议路线图)
11. [审计结论](#11-审计结论)
12. [附录](#附录)

---

## 1. 执行摘要

本次审计对 vivo Y31s（高通 Holi / SM4350 平台，Linux 5.4.210 GKI）内核配置文件及配套构建工具包进行了系统的安全审查，并对照 KSPP（Kernel Self Protection Project）、Android GKI 安全基线与 CIS 内核加固建议进行评估。

**总体评价**：该内核配置在**内存保护与漏洞利用缓解方面表现良好**，已启用栈保护（STACKPROTECTOR\_STRONG）、影子栈（SHADOW\_CALL\_STACK）、控制流完整性（CFI\_CLANG）、严格内核/模块内存权限（STRICT\_KERNEL\_RWX / STRICT\_MODULE\_RWX）、KPTI（UNMAP\_KERNEL\_AT\_EL0）、PAN、KASLR、SELinux、HARDENED\_USERCOPY 以及全部主流 Spectre/Meltdown 缓解项。这些配置显著抬高了本地提权与内核漏洞利用的门槛。

**主要薄弱点集中在四类**：

1. **内核模块签名校验缺失**（`CONFIG_MODULE_SIG is not set`，但 `CONFIG_MODULES=y`、`CONFIG_MODULE_UNLOAD=y`）——内核可接受未签名模块，依赖上层 SELinux 策略作为唯一防线。
2. **非特权 BPF 未默认关闭**（`CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set`）且 `BPF_JIT_ALWAYS_ON=y`——在 5.4 内核上构成高价值本地提权攻击面。
3. **内核地址/配置泄露面偏大**（`CONFIG_KALLSYMS_ALL=y`、`CONFIG_IKCONFIG_PROC=y`、`CONFIG_DEBUG_KERNEL/DEBUG_INFO=y`）——为攻击者定位利用 gadget 提供便利。
4. **构建链可复现性与供应链问题**（`KCFLAGS=-Wno-error` 全局抑制告警、文档与归档产物不一致、参考仓库未 pin 固定 commit）。

共记录 **高危 1 项、中危 4 项、低危 4 项、信息级 3 项**，并给出分优先级的加固建议。未发现硬编码凭据、后门代码或明确的恶意供应链投毒迹象。

---

## 2. 测试范围与授权边界

### 2.1 范围内（In Scope）

- `config.txt`：Linux/arm64 5.4.210-qgki 内核配置文件（6,560 行，1,869 项启用、34 项模块、3,193 项显式关闭）。
- `vivo_y31s_kernel_build_kit.tar.gz`：包含以下文件：
  - `build_full_kernel.sh`（完整内核构建脚本）
  - `merge_holi_dts.sh`（设备树跨版本合并脚本）
  - `test_dtbs.sh`（设备树编译测试脚本）
  - `holi-compat.patch`（兼容性补丁，26 个文件改动）
  - `PATCHES.md`、`C_DRIVER_FIX_GUIDE.md`（构建说明文档）
  - `holi-merge-artifacts.tar.gz`（1,130 个 dts/dtsi + 1 个头文件）

### 2.2 范围外（Out of Scope）

- 运行中的 vivo Y31s 真实设备、其 bootloader / TrustZone / RPMB / AVB 密钥体系。
- Android 用户态、SELinux 策略实际内容、系统分区镜像、OTA 通道。
- 完整内核 C 源码树（本次仅提供 `.config` 与设备树，未包含驱动源码）。
- 任何动态利用、旁道攻击、硬件攻击或社会工程测试。

### 2.3 授权说明

本报告依据"授权范围内的渗透测试"声明执行，并严格限定为**防御性安全评估**，不构成对任何第三方系统的未授权访问。若审计对象为他人设备或商业产品，实施任何动态测试前须取得设备所有者/厂商的书面授权。

---

## 3. 目标系统概况

| 属性 | 值 |
| --- | --- |
| 目标设备 | vivo Y31s（基于高通 Holi / SM4350 平台） |
| 内核版本 | Linux/arm64 **5.4.210**，`CONFIG_LOCALVERSION="-qgki"` |
| 内核类型 | GKI（Generic Kernel Image）风格，`-qgki` 后缀 |
| 编译器 | AOSP Clang 11.0.2（r383902b），LTO + ThinLTO + CFI |
| 架构 | ARM64，4K 页，39 位 VA，48 位 PA，最多 8 核 |
| 安全模块 | SELinux（`CONFIG_SECURITY_SELINUX=y`） |
| 验证启动 | `CONFIG_DM_VERITY=y` + `CONFIG_DM_VERITY_AVB=y` |
| 基线来源 | CodeLinaro `msm-5.4` @ `LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0` |
| 参考来源 | LineageOS `android_kernel_oneplus_sm4350` @ `lineage-24.0`（5.4.302） |

> 工具包用途：把 5.4.302 版本的 Holi 设备树（dts/dtsi）跨版本合并到 5.4.210 基线内核并编译出 Image / dtb / dtbo。这属于内核移植/定制工程范畴，本报告关注其配置安全属性与构建链安全。

---

## 4. 方法论与限制

### 4.1 方法论

- **配置基线比对**：将 `.config` 中每一项安全相关配置与 KSPP recommended settings、Android GKI 加固基线、CIS Linux Kernel Hardening 建议逐项比对。
- **攻击面清点**：统计启用的系统调用族、文件系统、网络协议、调试接口、BPF/eBPF、追踪子系统等。
- **缓解措施映射**：将启用的加固项映射到其缓解的漏洞类别（内存破坏、Spectre/Meltdown、栈溢出、ROP/JOP 等）。
- **构建链审查**：对 4 个脚本、1 个补丁、2 份文档进行供应链与可复现性分析。
- **威胁建模**：基于"具有本地代码执行能力的非特权应用"这一典型 Android 攻击者模型评估风险。

### 4.2 限制

| 限制 | 影响 |
| --- | --- |
| 无运行设备 / 无动态环境 | 无法验证配置在真实启动后的生效情况（如 sysctl 运行值、SELinux 实际策略） |
| 无完整内核源码 | 无法审计驱动 C 代码中的具体漏洞，无法做补丁级别的代码审查 |
| 归档产物不完整 | 无法验证可复现构建（详见 F-11） |
| 静态分析固有局限 | 部分配置项的实际安全性依赖内核版本细微差异与厂商回移补丁，需结合源码最终确认 |

---

## 5. 风险评级标准

| 等级 | 定义 |
| --- | --- |
| **高危（High）** | 可直接或显著降低本地提权 / 内核代码执行门槛，缺少有效的上层补偿控制 |
| **中危（Medium）** | 扩大攻击面或泄露利用所需信息，存在补偿控制但风险不可忽视 |
| **低危（Low）** | 加固深度不足或生产环境不应开启的选项，利用前提苛刻 |
| **信息级（Info）** | 需结合上下文判断，或作为纵深防御的补充观察 |

---

## 6. 发现汇总

| 编号 | 发现标题 | 等级 | 关键证据 |
| --- | --- | --- | --- |
| F-01 | 内核模块签名校验未启用 | **高危** | `# CONFIG_MODULE_SIG is not set` + `CONFIG_MODULES=y` + `CONFIG_MODULE_UNLOAD=y` |
| F-02 | 非特权 BPF 未默认关闭且 JIT 常开 | **中危** | `# CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set` + `CONFIG_BPF_JIT_ALWAYS_ON=y` |
| F-03 | 内核符号与配置大量泄露 | **中危** | `CONFIG_KALLSYMS_ALL=y` + `CONFIG_IKCONFIG_PROC=y` + `CONFIG_DEBUG_INFO=y` |
| F-04 | 初代 io\_uring 子系统启用 | **中危** | `CONFIG_IO_URING=y`（5.4 内核历史上多个严重 CVE） |
| F-05 | 生产构建开启多项调试选项 | **低危** | `CONFIG_DEBUG_KERNEL=y` / `DEBUG_INFO=y` / `DEBUG_LIST=y` / `SCHED_DEBUG=y` |
| F-06 | dmesg 未限制非特权读取 | **低危** | `# CONFIG_SECURITY_DMESG_RESTRICT is not set` |
| F-07 | Lockdown / IMA / EVM 完整性校验未启用 | **低危** | `SECURITY_LOCKDOWN_LSM` / `IMA` / `EVM` 未设置 |
| F-08 | 动态追踪与性能事件攻击面 | **低危** | `CONFIG_KPROBES=y` / `UPROBES=y` / `PERF_EVENTS=y` / `TRACEPOINTS=y` |
| F-09 | 构建脚本全局抑制编译告警（`-Wno-error`） | **中危** | `build_full_kernel.sh: KCFLAGS="${KCFLAGS:--Wno-error}"` |
| F-10 | 参考仓库未固定 commit，存在供应链漂移 | **低危** | `C_DRIVER_FIX_GUIDE.md: git clone --depth 1 --branch lineage-24.0` |
| F-11 | 归档产物与文档描述不一致，可复现性存疑 | **低危** | 文档称归档含 defconfig + 80 头文件，实际仅 1 头文件、无 defconfig |
| F-12 | FORTIFY\_SOURCE 未显式启用（需核实） | **信息级** | 仅见 `CONFIG_ARCH_HAS_FORTIFY_SOURCE=y`，无 `CONFIG_FORTIFY_SOURCE=y` |
| F-13 | dm-verity 未校验 root hash 签名（AVB 补偿） | **信息级** | `# CONFIG_DM_VERITY_VERIFY_ROOTHASH_SIG is not set` + `CONFIG_DM_VERITY_AVB=y` |
| F-14 | 硬编码路径与临时目录依赖 | **信息级** | `merge_holi_dts.sh` 中 `/workspace`、`/tmp/vendor_full`、`/tmp/repo_sm4350` |

---

## 7. 详细发现

### F-01 内核模块签名校验未启用（高危）

**配置证据**

```
CONFIG_MODULES=y
CONFIG_MODULE_UNLOAD=y
# CONFIG_MODULE_FORCE_LOAD is not set
# CONFIG_MODULE_SIG is not set
```

**分析**
内核配置为可加载模块（`MODULES=y`）且允许卸载（`MODULE_UNLOAD=y`），但**完全未启用模块签名验证**（`MODULE_SIG` 未设置）。这意味着内核在 `init_module()` / `finit_module()` 时不会校验模块来源，任何能触发模块加载的上下文都可加载任意内核代码。

**攻击路径**
在典型 Android 威胁模型下，直接调用 `init_module` 通常被 SELinux 策略（如 `neverallow`）阻断，因此补偿控制存在。但以下场景会放大风险：

- SELinux 被关闭、处于 permissive 模式或存在策略配置错误；
- 存在其他内核漏洞可将攻击者权限提升至可加载模块的上下文；
- `CONFIG_MODULE_UNLOAD=y` 使得恶意模块可替换/卸载既有模块，增加持久化与对抗取证的空间。

**影响**：一旦上层补偿控制失效，攻击者可加载任意内核模块，实现 Ring 0 代码执行、绕过所有内核态防护、隐藏进程/文件。

**建议**

1. 若产品不需要动态加载模块，最彻底的方案是 **关闭 **`CONFIG_MODULES`，将所需驱动静态编入内核（`=y`）。
2. 若必须保留模块，启用并强制签名校验：
   ```
   CONFIG_MODULE_SIG=y
   CONFIG_MODULE_SIG_ALL=y
   CONFIG_MODULE_SIG_SHA256=y
   CONFIG_MODULE_SIG_FORCE=y
   ```
3. 关闭 `CONFIG_MODULE_UNLOAD`（量产内核通常不需要卸载模块）。
4. 保留 `# CONFIG_MODULE_FORCE_LOAD is not set`（当前已正确）。

---

### F-02 非特权 BPF 未默认关闭且 JIT 常开（中危）

**配置证据**

```
CONFIG_BPF=y
CONFIG_BPF_SYSCALL=y
CONFIG_BPF_JIT=y
CONFIG_BPF_JIT_ALWAYS_ON=y
# CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set
```

**分析**
`CONFIG_BPF_UNPRIV_DEFAULT_OFF` 未设置，意味着内核启动后 `kernel.unprivileged_bpf_disabled` 默认值为 **0**，即**允许非特权进程使用 bpf(2) 系统调用**。同时 `BPF_JIT_ALWAYS_ON=y` 强制所有 BPF 程序走 JIT 编译路径。

在 Linux 5.4 内核上，非特权 eBPF 是历史上最高产的本地提权攻击面之一（如 CVE-2020-8835、CVE-2021-3490 等均涉及 eBPF 验证器/ALU 缺陷），JIT 路径又额外引入 JIT  sprary 与 JIT 内存权限问题。

**补偿控制**：Android 通常在 init.rc 或 SELinux 中设置 `kernel.unprivileged_bpf_disabled=1`，并对 bpf(2) 做 seccomp 过滤。但由于配置默认值宽松，一旦补偿控制缺失，攻击面直接暴露。

**建议**

1. 启用 `CONFIG_BPF_UNPRIV_DEFAULT_OFF=y`，使默认值为 1。
2. 在启动参数或 init 脚本中显式固化：
   ```
   kernel.unprivileged_bpf_disabled=1
   ```
3. 如无 eBPF 需求，可在 seccomp 策略中直接阻断 `bpf(2)` 系统调用。

---

### F-03 内核符号与配置大量泄露（中危）

**配置证据**

```
CONFIG_KALLSYMS=y
CONFIG_KALLSYMS_ALL=y
CONFIG_IKCONFIG=y
CONFIG_IKCONFIG_PROC=y
CONFIG_DEBUG_INFO=y
```

**分析**

- `KALLSYMS_ALL=y` 把所有内核符号（包括静态函数与数据结构符号）导出到 `kallsyms`，攻击者读取 `/proc/kallsyms` 即可获取函数地址。
- `IKCONFIG_PROC=y` 将完整内核配置暴露于 `/proc/config.gz`。
- `DEBUG_INFO=y` 使 `vmlinux` 携带完整调试信息（结构体布局、类型定义）。

三者叠加，极大降低了内核漏洞利用中最困难的环节——**定位 gadget 地址与结构体偏移**。即使有 KASLR（`RANDOMIZE_BASE=y`），攻击者仍可从 kallsyms 计算出基址与相对偏移。

**补偿控制**：Android 通常通过 SELinux 限制普通应用读取 `/proc/kallsyms`（返回全 0）和 `/proc/config.gz`，且 `kptr_restrict=2`。但量产内核应默认最小化暴露。

**建议**

1. 量产构建将 `CONFIG_KALLSYMS_ALL` 设为 `n`（保留 `KALLSYMS=y` 满足 oops 回溯需要）。
2. 关闭 `CONFIG_IKCONFIG_PROC`（可保留 `IKCONFIG=y` 用于调试版本）。
3. 生产构建关闭 `CONFIG_DEBUG_INFO`，将带符号的 `vmlinux` 单独归档用于离线调试。
4. 确保 `kernel.kptr_restrict=2` 在启动时设置。

---

### F-04 初代 io\_uring 子系统启用（中危）

**配置证据**

```
CONFIG_IO_URING=y
```

**分析**
Linux 5.4 是 io\_uring 引入后的早期版本。该子系统在 5.4\~5.10 期间爆出多个高危漏洞，包括：

- **CVE-2021-3490**：eBPF ALU32 越界读写（可与 io\_uring 组合利用）；
- **CVE-2022-2602 / CVE-2023-2162**：io\_uring 相关 UAF 与权限提升；
- 多个 `io_uring` 与 `IORING_OP_*` 操作导致的越界访问与竞态。

io\_uring 通过少量系统调用暴露复杂的内核对象生命周期管理，是近年 Android 本地提权研究的热点攻击面。

**建议**

1. 评估 vivo Y31s 是否有实际组件依赖 io\_uring；若无，关闭 `CONFIG_IO_URING`。
2. 若必须保留，确保内核已回移 io\_uring 相关安全补丁，并通过 seccomp 限制普通应用调用 `io_uring_setup` / `io_uring_enter` / `io_uring_register`。

---

### F-05 生产构建开启多项调试选项（低危）

**配置证据**

```
CONFIG_DEBUG_KERNEL=y
CONFIG_DEBUG_INFO=y
CONFIG_DEBUG_LIST=y
CONFIG_DEBUG_BUGVERBOSE=y
CONFIG_SCHED_DEBUG=y
```

**分析**
这些选项对开发调试有价值（`DEBUG_LIST` 可检测链表损坏，`DEBUG_BUGVERBOSE` 输出详细 BUG 信息），但在量产内核中：

- 增加内核镜像体积与运行时开销；
- `DEBUG_BUGVERBOSE` 在 oops 时输出源码文件、函数名与行号，泄露内部结构；
- 为攻击者提供更多运行时反馈。

**建议**：量产 defconfig 中关闭上述调试项，仅保留 `PANIC_ON_OOPS=y` 与必要的 panic 处理。

---

### F-06 dmesg 未限制非特权读取（低危）

**配置证据**

```
# CONFIG_SECURITY_DMESG_RESTRICT is not set
```

**分析**
该选项未设置时，非特权用户可通过 `dmesg` 读取内核日志。Android 通常通过 SELinux 限制，但内核层默认宽松仍是不必要的泄露面。

**建议**：启用 `CONFIG_SECURITY_DMESG_RESTRICT=y`，并设置 `kernel.dmesg_restrict=1`。

---

### F-07 Lockdown / IMA / EVM 完整性校验未启用（低危）

**配置证据**

```
CONFIG_INTEGRITY=y
# CONFIG_IMA is not set
# CONFIG_EVM is not set
# CONFIG_SECURITY_LOCKDOWN_LSM is not set
```

**分析**
`INTEGRITY=y` 已启用，但 IMA（完整性度量架构）、EVM（扩展验证模块）与 Lockdown LSM 均未启用。这限制了内核对运行时文件完整性、模块/固件加载的强制校验能力。

**补偿控制**：Android 的 Verified Boot（AVB）+ dm-verity 在系统分区只读完整性方面提供了主要保护，因此该项在移动端风险被部分抵消。

**建议**：在需要高安全等级的场景，评估启用 `CONFIG_SECURITY_LOCKDOWN_LSM` 以阻止用户态对内核内存、 hibernation 快照等的直接访问。IMA/EVM 在 Android 上的适用性需单独评估。

---

### F-08 动态追踪与性能事件攻击面（低危）

**配置证据**

```
CONFIG_KPROBES=y
CONFIG_UPROBES=y
CONFIG_JUMP_LABEL=y
CONFIG_PERF_EVENTS=y
CONFIG_TRACEPOINTS=y
CONFIG_BPF_SYSCALL=y
```

**分析**
Kprobes/uprobes、tracepoints、perf\_events 共同构成内核动态追踪能力。这些接口在有本地代码执行能力的攻击者手中可用于：

- 挂钩内核函数窃取数据（如密钥、凭据）；
- 作为某些漏洞利用的辅助原语。

Android 通常通过 SELinux 限制普通应用访问 `perf_event_paranoid`、`tracefs`。

**建议**：量产内核若无明确需求，关闭 `CONFIG_KPROBES` / `CONFIG_UPROBES`；设置 `kernel.perf_event_paranoid=3` 并限制 tracefs 访问。

---

### F-09 构建脚本全局抑制编译告警（中危）

**证据**（`build_full_kernel.sh` 第 84 行）

```bash
export KCFLAGS="${KCFLAGS:--Wno-error}"   # 抑制 -Werror 导致的跨版本告警中断
```

**分析**
脚本默认全局设置 `KCFLAGS=-Wno-error`，将**所有**编译警告降级为非致命。虽然目的是绕过跨版本合并产生的大量告警以完成构建，但副作用是：

- `-Warray-bounds`、`-Wformat-overflow`、`-Wstringop-overflow` 等**可能提示真实内存安全缺陷**的警告被一并忽略；
- 生产内核丧失了编译器这一层重要的漏洞早期发现机制。

**建议**

1. 调试/移植阶段可保留 `-Wno-error`，但**量产构建必须使用独立的 defconfig 与严格的 KCFLAGS**（去掉 `-Wno-error`）。
2. 采用白名单方式只豁免已知的跨版本无害告警，例如：
   ```
   KCFLAGS="-Wno-error=unused-variable -Wno-error=deprecated-declarations"
   ```
3. 对补丁 `holi-compat.patch` 引入的告警逐条登记与消除，避免长期依赖全局豁免。

---

### F-10 参考仓库未固定 commit，存在供应链漂移（低危）

**证据**（`C_DRIVER_FIX_GUIDE.md` 第 36 行）

```bash
git clone --depth 1 --branch lineage-24.0 \
    https://github.com/LineageOS/android_kernel_oneplus_sm4350.git kernel-ref2
```

**分析**
构建指南指示从可变分支 `lineage-24.0` 浅克隆。`branch` 是移动引用，上游随时可能合入新提交，导致：

- 不同时间构建出不同结果，破坏可复现性；
- 若上游被攻陷或恶意提交被合入，可能引入恶意代码（供应链投毒）。

**建议**

1. 固定到审计过的具体 commit：
   ```bash
   git clone https://github.com/LineageOS/android_kernel_oneplus_sm4350.git kernel-ref2
   cd kernel-ref2 && git checkout <PINNED_COMMIT_SHA>
   ```
2. 对 `holi-compat.patch` 与 `holi-merge-artifacts.tar.gz` 生成 SHA256 清单并随构建记录存档。
3. 使用内部镜像仓库缓存上游源码，避免构建时直连公网。

---

### F-11 归档产物与文档描述不一致，可复现性存疑（低危）

**证据**

- `PATCHES.md` 第 129 行声称归档含"1130 个 dts/dtsi + 80 个新增头文件 + defconfig"。
- `build_full_kernel.sh` 第 53 行以 `holi_defconfig` 是否存在作为是否恢复归档的判断条件。
- 实际解压 `holi-merge-artifacts.tar.gz` 后：1,130 个 dts/dtsi + **仅 1 个头文件**（`msm_ion_ids.h`），**无 defconfig**、无其余新增头文件。

**分析**
实际归档内容与文档描述严重不符。可能原因：上传的归档被裁剪、文档描述针对早期版本、或构建流程在其他环节生成头文件。影响：

- 无法验证"最小化补丁"声明的真实性；
- `build_full_kernel.sh` 的恢复逻辑可能因缺少 defconfig 而在干净环境中失败；
- 无法审计那些"未随包提供"的头文件内容。

**建议**

1. 补齐归档并核对 `git status`/`git diff`，确保 `holi_defconfig` 与全部新增头文件在内。
2. 为归档生成并校验 SHA256：
   ```bash
   sha256sum holi-merge-artifacts.tar.gz holi-compat.patch
   ```
3. 在文档中明确构建所需的所有外部输入及其校验值。

---

### F-12 FORTIFY\_SOURCE 未显式启用（信息级）

**证据**

```
CONFIG_ARCH_HAS_FORTIFY_SOURCE=y
# 未发现 CONFIG_FORTIFY_SOURCE=y 或 "is not set" 明确行
```

**分析**
`FORTIFY_SOURCE` 提供对 `memcpy`/`strcpy`/`printf` 族函数调用的边界检查，是重要的缓冲区溢出缓解手段。配置中仅见架构支持标记 `ARCH_HAS_FORTIFY_SOURCE=y`，未见明确的 `CONFIG_FORTIFY_SOURCE=y`。此项在不同内核版本的 Kconfig 位置与默认值可能不同，需结合最终 `.config` 和编译参数确认。

**建议**：在最终编译产物中确认 `CONFIG_FORTIFY_SOURCE=y`，或检查编译参数是否包含 `-D_FORTIFY_SOURCE=2`。若未启用，建议开启。

---

### F-13 dm-verity 未校验 root hash 签名（信息级）

**证据**

```
CONFIG_DM_VERITY=y
# CONFIG_DM_VERITY_VERIFY_ROOTHASH_SIG is not set
CONFIG_DM_VERITY_AVB=y
```

**分析**
`DM_VERITY=y` 已启用，但未启用 `VERIFY_ROOTHASH_SIG`。不过配置同时启用了 `DM_VERITY_AVB=y`，说明验证根信任由 Android Verified Boot（bootloader 阶段验证 vbmeta / hashtree 签名）承担，这是 Android 生态的标准做法，因此**风险被有效补偿**。

**建议**：确认 AVB 链路（bootloader 锁定状态、vbmeta 签名、rollback 索引）在设备上正确配置。此项无需修改内核配置。

---

### F-14 硬编码路径与临时目录依赖（信息级）

**证据**（`merge_holi_dts.sh`）

```bash
BASE=/workspace/kernel-base
SRC_DTS=/tmp/vendor_full
REF=/tmp/repo_sm4350
```

**分析**
脚本硬编码绝对路径与 `/tmp` 下的临时目录。`/tmp` 目录在多用户环境或共享构建机上存在被其他本地用户抢占/投毒的风险（符号链接攻击），可能导致合并进恶意设备树。在专用隔离构建机上风险较低。

**建议**：使用相对于脚本目录的路径，或在执行前校验目录所有权与权限；构建环境使用独立、非共享的工作目录。

---

## 8. 安全基线符合性矩阵（已落实的加固）

以下加固项均已正确启用，是本内核配置的**优势**，应在后续移植中保持：

| 加固项 | 配置 | 缓解的威胁 |
| --- | --- | --- |
| 栈溢出保护 | `CONFIG_STACKPROTECTOR_STRONG=y` | 栈缓冲区溢出 |
| VMAP 栈 | `CONFIG_VMAP_STACK=y` | 栈溢出跨页利用、guard page |
| 影子调用栈 | `CONFIG_SHADOW_CALL_STACK=y` (+`SHADOW_CALL_STACK_VMAP`) | ROP 返回地址篡改 |
| 控制流完整性 | `CONFIG_CFI_CLANG=y` + `CFI_CLANG_SHADOW` + `CFI_PERMISSIVE not set` | JOP/COP 间接调用劫持 |
| LTO + ThinLTO | `CONFIG_LTO_CLANG=y` / `THINLTO=y` | 跨模块优化与 CFI 精度 |
| 内核/模块内存权限 | `STRICT_KERNEL_RWX=y` / `STRICT_MODULE_RWX=y` | 代码段可写、数据段可执行 |
| KPTI | `CONFIG_UNMAP_KERNEL_AT_EL0=y` | Meltdown / 用户态侧信道读取内核 |
| PAN | `ARM64_SW_TTBR0_PAN=y` / `ARM64_PAN=y` | 内核态直接访问用户空间 |
| KASLR | `RANDOMIZE_BASE=y` / `RANDOMIZE_MODULE_REGION_FULL=y` | 内核地址预测 |
| Spectre 缓解 | `HARDEN_BRANCH_PREDICTOR` / `HARDEN_EL2_VECTORS` / `ARM64_SSBD` / `MITIGATE_SPECTRE_BRANCH_HISTORY` | Spectre v1/v2/v4、Branch History Injection |
| 用户空间拷贝加固 | `CONFIG_HARDENED_USERCOPY=y`（+`FALLBACK not set`） | copy\_to/from\_user 越界 |
| 栈初始化 | `CONFIG_INIT_STACK_ALL_ZERO=y` | 未初始化栈变量信息泄露 |
| 堆加固 | `SLAB_FREELIST_HARDENED` / `SLAB_FREELIST_RANDOM` / `SHUFFLE_PAGE_ALLOCATOR` | heap grooming / slab 利用 |
| SELinux | `CONFIG_SECURITY_SELINUX=y` | 强制访问控制 |
| 固化 usermodehelper | `CONFIG_STATIC_USERMODEHELPER=y` | 通过 modprobe 提权 |
| seccomp | `CONFIG_SECCOMP=y` / `SECCOMP_FILTER=y` | 系统调用过滤沙箱 |
| /dev/mem 关闭 | `# CONFIG_DEVMEM is not set` | 通过 /dev/mem 直接读写物理内存 |
| Kexec / Crashdump 关闭 | `KEXEC` / `KEXEC_FILE` / `CRASH_DUMP` not set | 加载任意内核 / 内存转储泄露 |
| 调试文件系统关闭 | `# CONFIG_DEBUG_FS is not set` | 通过 debugfs 暴露内核接口 |
| 用户命名空间关闭 | `# CONFIG_USER_NS is not set` | 命名空间相关提权面 |
| 模块强制加载关闭 | `# CONFIG_MODULE_FORCE_LOAD is not set` | 绕过模块校验符号 |

---

## 9. 构建链与供应链安全审查

| 检查项 | 结果 | 说明 |
| --- | --- | --- |
| 硬编码凭据 / API Key / 私钥 | ✅ 未发现 | 对全部脚本、补丁、文档扫描无匹配 |
| 反向 Shell / 下载执行后门 | ✅ 未发现 | 无 `curl ``\| sh`、`nc -e`、`wget` 执行等模式 |
| 补丁内容审计 | ✅  benign | 26 个文件改动均为 dt-bindings 头文件宏定义与 `gcc-wrapper.py` 的 Python3 语法修正 |
| 脚本 shell 健壮性 | ⚠️ 一般 | `build_full_kernel.sh` 使用 `set -euo pipefail`（良好）；`merge_holi_dts.sh` 仅用 `set -e`，且硬编码 `/workspace`、`/tmp` 路径 |
| 下载源固定性 | ⚠️ 未固定 | 参考仓库按可变分支克隆（见 F-10） |
| 产物完整性校验 | ❌ 缺失 | 补丁与归档无 SHA256 / 签名校验（见 F-11） |
| 告警抑制 | ⚠️ 全局 | `-Wno-error` 掩盖潜在安全告警（见 F-09） |
| 幂等性 | ✅ 良好 | 补丁应用使用 `git apply --check --reverse` 判断，重复构建安全 |

**结论**：构建链未发现恶意代码或明确投毒迹象，主要问题集中在**可复现性、产物完整性校验与告警抑制**三个工程化维度。

---

## 10. 加固建议路线图

### 阶段一：高优先级（建议立即处理）

1. **F-01**：关闭 `CONFIG_MODULES` 或启用 `MODULE_SIG` + `MODULE_SIG_FORCE` + `MODULE_SIG_SHA256`，并关闭 `MODULE_UNLOAD`。
2. **F-02**：启用 `CONFIG_BPF_UNPRIV_DEFAULT_OFF=y`，启动时固化 `kernel.unprivileged_bpf_disabled=1`。
3. **F-04**：评估并关闭 `CONFIG_IO_URING`，或用 seccomp 限制其系统调用。

### 阶段二：中优先级（下一个构建周期）

1. **F-03**：量产构建关闭 `KALLSYMS_ALL`、`IKCONFIG_PROC`、`DEBUG_INFO`。
2. **F-09**：量产构建移除 `-Wno-error`，改用白名单豁免。
3. **F-05/F-06**：关闭生产调试选项，启用 `SECURITY_DMESG_RESTRICT`。
4. **F-12**：确认并启用 `CONFIG_FORTIFY_SOURCE`。

### 阶段三：低优先级 / 工程改进

1. **F-07/F-08**：评估 Lockdown LSM、Kprobes/uprobes 的必要性。
2. **F-10/F-11**：固定参考仓库 commit，补齐归档产物，建立 SHA256 校验清单。
3. **F-14**：改造硬编码路径，隔离构建环境。

### 推荐的关键配置片段（量产）

```ini
# 模块安全
# CONFIG_MODULES is not set          # 首选：完全关闭动态模块
# 或保留模块时：
CONFIG_MODULE_SIG=y
CONFIG_MODULE_SIG_ALL=y
CONFIG_MODULE_SIG_SHA256=y
CONFIG_MODULE_SIG_FORCE=y
# CONFIG_MODULE_UNLOAD is not set

# BPF
CONFIG_BPF_UNPRIV_DEFAULT_OFF=y

# 信息泄露收敛
# CONFIG_KALLSYMS_ALL is not set
# CONFIG_IKCONFIG_PROC is not set
# CONFIG_DEBUG_INFO is not set
CONFIG_SECURITY_DMESG_RESTRICT=y

# 可选加固
CONFIG_FORTIFY_SOURCE=y
CONFIG_SECURITY_LOCKDOWN_LSM=y
# CONFIG_KPROBES is not set
# CONFIG_UPROBES is not set
# CONFIG_IO_URING is not set
```

---

## 11. 审计结论

vivo Y31s 内核配置在**漏洞利用缓解层面处于较高水准**，CFI、影子栈、KPTI、PAN、KASLR、SELinux 与全套 Spectre 缓解均已到位，反映出 GKI 基线良好的安全底色。这不是一份"千疮百孔"的配置。

审计识别出的核心风险是**纵深防御的"最后一层"尚不完整**：模块签名校验缺失（F-01）与非特权 BPF 默认开启（F-02）是当前最值得修复的两项，它们直接决定"当上层 SELinux / sysctl 补偿控制失效时，攻击者能否跨过 Ring 0 门槛"。其次，符号与配置信息的过度暴露（F-03）降低了攻击成本。

构建链方面**未发现恶意行为**，但 `-Wno-error` 全局豁免、参考仓库未 pin commit、归档产物与文档不符等问题，削弱了构建的可复现性与漏洞早期发现能力，建议作为工程化改进项处理。

> 需要再次强调：本报告是**配置与构建链的静态审计成果**，不等同于对真实设备的动态渗透测试结论。所有发现的实际可利用性需在获得明确授权、具备真实运行环境后进一步验证。

---

## 附录

### 附录 A：审计覆盖的主要配置类别

- 通用加固 / 编译器缓解（栈保护、FORTIFY、STRUCTLEAK、INIT\_STACK）
- 内存与执行权限（RWX、CFI、LTO、影子栈、VMAP\_STACK）
- 架构缓解（KPTI、PAN、SSBD、Spectre、KASLR）
- 模块安全（签名、卸载、强制加载）
- 系统调用与子系统攻击面（BPF、io\_uring、kprobes、perf、userfaultfd）
- 信息泄露（kallsyms、ikconfig、debug\_info、dmesg）
- 完整性（SELinux、IMA、EVM、Lockdown、dm-verity、AVB）
- 文件系统与网络（FUSE、OverlayFS、io\_uring、网络协议栈）
- 调试与 panic 处理（DEBUG\_\*、PANIC\_ON\_OOPS）

### 附录 B：参考标准

- KSPP – Kernel Self Protection Project Recommended Settings
- Android Generic Kernel Image (GKI) 安全要求
- CIS Benchmark – Linux Kernel Hardening
- MITRE ATT&CK – Privilege Escalation / Defense Evasion（内核态技术）
- Linux Kernel `Documentation/admin-guide/sysctl/` 与 Kconfig help 文本

### 附录 C：关键配置状态速查

| 配置 | 状态 | 评级 |
| --- | --- | --- |
| `CONFIG_MODULE_SIG` | not set | 高危（F-01） |
| `CONFIG_BPF_UNPRIV_DEFAULT_OFF` | not set | 中危（F-02） |
| `CONFIG_KALLSYMS_ALL` / `IKCONFIG_PROC` | y | 中危（F-03） |
| `CONFIG_IO_URING` | y | 中危（F-04） |
| `CONFIG_STRICT_KERNEL_RWX` | y | 良好 |
| `CONFIG_CFI_CLANG` | y | 良好 |
| `CONFIG_STACKPROTECTOR_STRONG` | y | 良好 |
| `CONFIG_SHADOW_CALL_STACK` | y | 良好 |
| `CONFIG_UNMAP_KERNEL_AT_EL0` | y | 良好 |
| `CONFIG_SECURITY_SELINUX` | y | 良好 |
| `CONFIG_DEVMEM` | not set | 良好 |
| `CONFIG_HARDENED_USERCOPY` | y | 良好 |

---

*报告结束 — 本文件为公开脱敏版本，仅供防御性安全研究与学术分析使用。*
