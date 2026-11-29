# Nebula Kernel Research — Linux 5.4 与 6.x 内核结构体差异分析

> English version: [`README.en.md`](README.en.md) · English audit report: [`KERNEL_CONFIG_AUDIT.en.md`](KERNEL_CONFIG_AUDIT.en.md)

> 本仓库收录**已完成并可核验**的内核结构分析、偏移提取方法、防御机制观察文档，
> 以及研究者本地提供的 GPU（KGSL）竞态研究样本 `ex.c`（仅作偏移交叉验证用途）。

---

## 1. 研究背景

- **目标平台**：vivo Y31s（PD2054），`holi` / SM4350，Android 11，Linux **5.4.210**（VA39 布局）。
- **对照对象**：面向 Linux **6.x GKI** 的公开内核安全研究代码（内核 6.1/6.6，VA52 布局）。
- **核心问题**：同一内核子系统在相差一代的两代内核之间，结构体布局发生了足以使跨平台分析失效的系统性漂移。

本文目标 Platform 的内核源码由 CodeLinaro KAMORTA 基线（`LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0`）与 LineageOS `android_kernel_oneplus_sm4350` 参考设备树整合而来，全部构建与提取流程可复现。

## 2. 核心发现一：`rt_mutex_waiter` 的结构性重构

两代内核对"RT 互斥锁等待者"控制块采用了根本不同的建模方式：

| 项 | Linux 5.4（本地 vmlinux DWARF 实测） | Linux 6.x（v6.6 公开源码定义） |
|---|---|---|
| 树节点模型 | 两个裸 `struct rb_node`（各 24B），`prio`/`deadline` 集中在结构末尾 | 两个 `struct rt_waiter_node`（各 32B），每个自带 `prio` + `deadline` |
| `task` / `lock` 偏移 | `0x30` / `0x38` | `0x50` / `0x58`（后移 `0x20`） |
| 额外字段 | 无 | `wake_state`(`0x60`)、`ww_ctx`(`0x68`) |
| 结构大小 | 80 B | 112 B |

**根因**：6.x 把排序键从"等待者级别"下移到"树节点级别"（`rt_waiter_node = rb_node + prio + deadline`）。v6.6 源码注释明确给出设计动机："a waiter goes in two separate trees and they need their own copy of the sort keys because of different locking requirements"。逐字段偏移对比表见 [`RT_MUTEX_WAITER_54_vs_6x.md`](RT_MUTEX_WAITER_54_vs_6x.md)。

## 3. 核心发现二：`task_struct` 偏移的反向漂移

| 字段组 | 5.4 vs 6.x 漂移 |
|---|---|
| 调度类字段（`usage` / `prio` / `normal_prio`） | 5.4 比 6.x **靠前 0x30** |
| PI 字段（`pi_lock` / `pi_waiters` / `pi_top_task` / `pi_blocked_on`） | 5.4 比 6.x **靠后 0x68** |

两段漂移方向相反，因此**不能用单一常量平移整张偏移表**——这是朴素移植方法失败的直接原因。

## 4. DWARF 偏移提取与 `target.h` 生成

流程（`extract_offsets.py` 可复现）：

1. 用 `CONFIG_DEBUG_INFO=y` + `KALLSYMS_ALL=y` 编译带 DWARF 的 `vmlinux`；
2. `llvm-nm` 读取符号表，提取符号相对 `_text` 的偏移 → `SYM_*` 宏；
3. `pahole -C <struct> vmlinux` 读取 DWARF，提取结构体成员偏移 → `OFF_*` 宏；
4. 汇总生成 `target.h`（27 个符号偏移 + 73 个结构体字段偏移），生成过程与 NOT_FOUND 项的 5.4/6.x 差异说明见 [`OFFSETS_REPORT.md`](OFFSETS_REPORT.md)。

> 早期 shell 版因 bash 大十六进制算术溢出改为 Python 版；pahole 字段正则与 5.4 字段名差异（如 `buffers/nrbufs/curbuf`）均已修正。

### 4.1 独立交叉验证：`ex.c` 中的 5.4 偏移

仓库收录的 `ex.c`（研究者本地提供，2157 行）是一份针对高通 KGSL（`/dev/kgsl-3d0`）竞态条件的研究样本。它对 `task_struct` 的多次访问使用了硬编码偏移。其中两处与本仓库从 vmlinux DWARF 独立提取的 `target.h` **逐字节吻合**：

| 字段 | `ex.c` 硬编码值 | `target.h`（DWARF 实测） | 结论 |
|---|---|---|---|
| `task_struct.comm` | `0x7F0`（`MARKER_NAME` 定位） | `0x7f0` | 一致 |
| `task_struct.cred` | `0x7e8`（物理读测试） | `0x7e8` | 一致 |

这为第 4 节的 DWARF 提取提供了**独立来源的交叉印证**——两条互不相干的路径（本地 vmlinux DWARF vs. 真机样本中的硬编码常量）对 5.4 `task_struct` 关键字段偏移得出相同结论。

需要明确的是：`ex.c` 中的符号地址以 `kbase`（运行时内核基址）为锚点，例如 `init_cred = kbase + 0x24D90D0`；而 `target.h` 的 `SYM_*` 以 `_text` 为锚点（如 `SYM_init_cred = 0x1869b80`）。两者**基准不同、内核 build 也不同**，数值不可直接比较，本仓库不对其做等价换算。

## 5. 防御机制观察（Android 11 / 5.4）

以下均为真机日志或内核配置实测，非推测：

- **KernelSnitch 侧信道失效**：真机日志显示 `KernelSnitch mm_struct leak failed` ×6，且 `prepare_kernel_page retry 1/12...`。该工具硬编码 VA39/48/52 三段 `IDENTITY_START/END`，对新布局脆弱；侧信道扫描在目标内核上无法稳定定位 `mm_struct`。
- **physmap 基址常量抵消**：`P0_DATA_ALIAS_CONST(x) = P0_PAGE_OFFSET | ((x - KIMAGE_TEXT_BASE) + delta)`，其中 `delta = P0_KERNEL_PHYS_LOAD - P0_PHYS_OFFSET`。真机日志证明：同步修改两个基址常量而 `delta` 不变时，所有别名地址精确不变——只改基址对行为无影响。
- **`PANIC_ON_OOPS=y`**：由内核 `.config` 确认。它把探测失败从"静默重试"变为"立即重启"，实质上阻断了需要反复试错的侧信道攻击。
- **`kptr_restrict`**：Android 通常在 init.rc 设为 2，`/proc/kallsyms` 对非 root 全 0，直接读符号路径不可用。
- **VA 布局常量失效**：目标内核 VA39（`PAGE_OFFSET=0xffffff8000000000`），6.x 研究代码普遍按 VA52（`0xffffffc000000000`）硬编码，跨版本直接失配。

从**配置加固**视角看，该内核基线已就位 CFI、影子栈、KPTI、PAN、KASLR、SELinux、HARDENED_USERCOPY 与全套 Spectre 缓解；薄弱点集中在模块签名校验、非特权 BPF 默认值与信息泄露面。完整的 KSPP/GKI/CIS 基线比对、14 项发现与加固路线图见 [`KERNEL_CONFIG_AUDIT.md`](KERNEL_CONFIG_AUDIT.md)（公开脱敏版）。

## 6. 项目状态与边界

| 项 | 状态 |
|---|---|
| 内核基线构建 / DTS 合并 / 兼容补丁 | 完成 |
| 带 DWARF 的 vmlinux 编译 / 偏移提取 / `target.h` | 完成 |
| 5.4 vs 6.x 结构体差异分析 | 完成 |
| 真机提权利用的武器化 / 实战调试 | 不纳入本仓库 |
| GPU（KGSL）竞态研究样本 `ex.c` | 已收录，仅作 5.4 偏移交叉验证（见 4.1 节） |
| 对外宣发材料 | 不纳入 |

`ex.c` 作为研究者本地提供的既有样本归档于此，**仅用于印证 5.4 结构体偏移**。本仓库不提供该样本的编译方法、运行步骤或 weaponization 指引，定位仍为**内核结构差异与防御机制的学术分析资料**。

## 7. 文件清单

| 文件 | 说明 |
|---|---|
| `RT_MUTEX_WAITER_54_vs_6x.md` / `.en.md` | `rt_mutex_waiter` 逐字段偏移对比（论文核心表，中/英） |
| `KERNEL_CONFIG_AUDIT.md` | 内核配置静态审计与加固报告（KSPP/GKI/CIS 基线比对，14 项发现，公开脱敏版） |
| `KERNEL_CONFIG_AUDIT.en.md` | 上述审计报告的英文版 |
| `README.en.md` | 本仓库说明的英文版 |
| `OFFSETS_REPORT.md` | `target.h` 偏移提取报告 |
| `target.h` | 最终偏移表（27 符号 + 73 字段） |
| `ex.c` | GPU（KGSL）竞态研究样本；5.4 偏移交叉验证（见 4.1 节） |
| `extract_offsets.py` | DWARF 偏移提取脚本 |
| `kallsyms_from_bootimg.py` | boot.img → kallsyms 离线重建（支持 VA39/48/52） |
| `SLIDE_LEAK_MECHANISM.md` | 6.x KASLR 泄露机制源码级分析 |
| `PATCHES.md` | 编译报错 → 原因 → 补丁记录 |
| `C_DRIVER_FIX_GUIDE.md` | 跨版本 C 驱动修复方法 |
| `HANDOVER.md` | 项目交接文档 |
| `build_full_kernel.sh` / `test_dtbs.sh` / `merge_holi_dts.sh` | 内核构建与 DTS 工具链 |
| `holi-compat.patch` | 最小化兼容性补丁 |

## 8. 复现命令

```bash
pahole -C rt_mutex_waiter /path/to/vmlinux     # 提取结构体偏移
python3 extract_offsets.py                      # 生成 target.h
python3 kallsyms_from_bootimg.py boot.img --out kallsyms_out
```
