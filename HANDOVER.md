# 交接文档 — vivo Y31s (holi / SM4350) 内核构建与 CVE-2026-43499 研究

> 生成时间：2026-11-28
> 状态：**内核构建 / 偏移提取 / 结构差异学术分析已完成**；真机提权利用的武器化与实战调试已停止（见第 6 节边界）。

---

## 1. 目标与最终结果概览

| 阶段 | 目标 | 结果 |
|---|---|---|
| A | 拉取 CodeLinaro KAMORTA 基线内核、注入 config、搭建编译环境 | ✅ 完成 |
| B | 寻找含 `sm4350/holi` DTS 的正确内核仓库并合并设备树 | ✅ 完成 |
| C | 注册 Makefile/Kconfig、写 dtbs 测试、生成兼容性补丁 | ✅ 完成 |
| D | 完整编译带 DWARF 的 vmlinux、提取符号/结构偏移生成 `target.h` | ✅ 完成 |
| E | 调研 GitHub PoC、注入 `target.h`、编译 aarch64 ELF | ✅ 编译成功（可运行性受版本差异限制） |
| F | 5.4 vs 6.x 结构体差异学术分析 | ✅ 完成（论文素材） |
| G | 真机提权利用的武器化 / 实战调试 | ⛔ 已停止（边界原因，见第 6 节） |

---

## 2. 关键环境参数（复现必需）

| 项 | 值 |
|---|---|
| 目标设备 | vivo Y31s（代号 PD2054），holi / SM4350，Android 11 |
| 内核基线 | `LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0`（CodeLinaro msm-5.4） |
| 内核版本 | Linux 5.4.210 |
| DTS 参考仓库 | `LineageOS/android_kernel_oneplus_sm4350`（lineage-24.0，Linux 5.4.302） |
| 交叉工具链 | AOSP Clang r383902b + `aarch64-linux-gnu-`；PoC 用 NDK r27c |
| VA 布局 | VA39：PAGE_OFFSET=`0xffffff8000000000`，`_text`=`0xffffff8008080000` |
| 物理布局 | `P0_PHYS_OFFSET=0x80000000`（真机 DTS 实测），`P0_KERNEL_PHYS_LOAD=0x80080000`，`delta=0x80000` |
| 关键 config | `KALLSYMS_ALL=y`、`DEBUG_INFO=y`、`ASHMEM=y`、`CONFIGFS_FS=y`、**`PANIC_ON_OOPS=y`**、无 CFI_CLANG、无 UBSAN_TRAP |
| pstore / ramoops | 物理 `0xd0000000`，2MB，`mem-type=2`（holi.dtsi 确认） |

---

## 3. 源码与目录结构

### 3.1 内核源码树（未打包，体积 3.4G）
- 位置：`/workspace/kernel-base/`（完整 CodeLinaro 基线 + 合并的 holi DTS + 最小化兼容补丁已应用）
- 编译输出：`/workspace/kernel-base/out-full/vmlinux`（261MB，带 DWARF + 完整符号表）、`System.map`、`.config`
- DTS 目录：`arch/arm64/boot/dts/vendor/qcom/`（1130 个 dts/dtsi）

### 3.2 交付文件（均在 `/workspace`）

**内核构建链**
| 文件 | 说明 |
|---|---|
| `build_full_kernel.sh` | 完整内核编译脚本（支持 `./build_full_kernel.sh 8`），含 Clang 环境、补丁应用、dtbo.img 内置打包器 |
| `test_dtbs.sh` | dtbs 编译测试脚本 |
| `merge_holi_dts.sh` | DTS 合并脚本 |
| `holi-compat.patch` | 最终最小化兼容补丁（45KB，26 个文件；从 284KB/253 文件收敛而来） |
| `PATCHES.md` | 报错→原因→补丁的完整记录 |
| `C_DRIVER_FIX_GUIDE.md` | 如何用参考仓库生成 C 驱动修复补丁 |
| `holi-merge-artifacts.tar.gz` | 设备树与必需头文件归档 |
| `vivo_y31s_kernel_build_kit.tar.gz` | 内核构建工具包（1.4M） |
| `*.log` | dtbs 编译各轮日志、`vmlinux_build*.log`（17 轮迭代）全部保留 |

**偏移提取**
| 文件 | 说明 |
|---|---|
| `extract_offsets.py` | Python 版偏移提取器（修复 bash 十六进制溢出与 pahole 解析问题） |
| `extract_offsets.sh` | 早期 shell 版（已被 Python 版取代，保留供参考） |
| `target.h` | 最终偏移表：27 个符号偏移 + 73 个结构体字段偏移 |
| `OFFSETS_REPORT.md` | 偏移报告、NOT_FOUND 项的 5.4/6.x 差异说明 |
| `holi_ghostlock_offsets_kit.tar.gz` | 偏移工具包（1.4M） |

**PoC 调研与编译**
| 文件 | 说明 |
|---|---|
| `ghostlock_holi_poc_kit.tar.gz` | PoC 工程包（304K），含 `poc-holi/` 完整源码、两个 aarch64 ELF、`kaslr_resolve.c`、`Makefile.kaslr`、`kallsyms_from_bootimg.py`、运行/调试与适配文档 |
| `poc-holi/build/holi/bin/ghostlock_holi` | 独立可执行 PIE ELF（126KB） |
| `poc-holi/build/holi/bin/preload.so` | LD_PRELOAD 版（154KB） |
| `poc-holi/src/targets/holi/target.h` | 注入本地偏移的 target 配置 |
| `kaslr_resolve.c` / `Makefile.kaslr` / `kaslr_resolve_aarch64` | KASLR 解析模块源码/Makefile/aarch64 二进制（**注**：其中 boot_id 泄露路径已被证实是无效的假泄露，见 4.3） |
| `kallsyms_from_bootimg.py` | boot.img→kallsyms 离线重建脚本（已修复 VA39/VA48/VA52 多布局支持） |

**学术分析文档（论文素材）**
| 文件 | 说明 |
|---|---|
| `SLIDE_LEAK_MECHANISM.md` | CyberMeowfia `slide.c` 真实 KASLR 泄露机制 + 完整源码（20KB） |
| `RT_MUTEX_WAITER_54_vs_6x.md` | `rt_mutex_waiter` 5.4 vs 6.x 结构差异分析（含逐字段偏移对比表） |
| `PoC_ADAPTATION.md` | PoC 从 6.x GKI 降到 5.4 的适配清单 |
| `RUN_AND_DEBUG.md` | 真机运行与 pstore 调试指南 |

---

## 4. 重要技术结论（避免交接后重复踩坑）

### 4.1 内核编译踩过的坑（均已解决，记录见 `PATCHES.md` / `vmlinux_build*.log`）
- `config.zip` 实为纯文本 config → 直接复制为 `holi_defconfig`
- `linux-ibiza` 不是内核源码树 → 改用 LineageOS `android_kernel_oneplus_sm4350`
- gcc-wrapper Python2 语法、Kconfig `$(success)`、clang target 未指定 → 逐一修复
- dt-bindings / ION heap ID / regulator MODE / ADC5 宏缺失 → 依赖闭包最小化补齐
- 全量覆盖破坏 symlink → 恢复基线 symlink，改为最小化覆盖
- vmlinux 链接：`compile.h` CUDA 污染、cpio 缺失、`clk-rpmh.c`/`qcom-spmi-adc5.c` 跨版本枚举、UFS/GSI 不兼容、`arch_remove_memory` 链接错、`selinux_state` ADRP 溢出 → 用 `LD=ld.lld` + 关闭相关 config 解决

### 4.2 物理地址常量：只改基址无效（关键）
`P0_DATA_ALIAS_CONST(x) = P0_PAGE_OFFSET | ((x - KIMAGE_TEXT_BASE) + delta)`，`delta = P0_KERNEL_PHYS_LOAD - P0_PHYS_OFFSET`。
真机日志证明：把 `phys_offset` 和 `kernel_phys_load` 同步 +0x40000000 后，`delta` 不变 → **所有 physmap 别名地址一个字节都不变**。因此"只改基址常量"对行为无任何影响。真机实测值：`phys_offset=0x80000000`，`kernel_phys_load=0x80080000`，`delta=0x80000`。

### 4.3 `kaslr_resolve.c` 的 boot_id 泄露是无效的假泄露
`/proc/sys/kernel/random/boot_id` 是随机 UUID，不含内核指针。`stext_from_leak()` 里 `leaked>>48==0xffff` 的判断在真机上永不成立（实测读到 `0x524a...`）。CyberMeowfia 的 `slide.c` 表面代码相同，但它**先用 CVE 任意写原语把 nfulnl_logger 指针写进 boot_id 内核缓冲区**再读出——单独抄"读"的一半必然失败。

### 4.4 KernelSnitch 在 5.4 上失败（真机日志已确认）
`KernelSnitch mm_struct leak failed` ×6 → `prepare_kernel_page retry 1/12...`。日志显示别名地址在改基址前后完全相同（见 4.2），失败是系统性的。KernelSnitch 硬编码 VA39/48/52 三段 `IDENTITY_START/END`，对 5.4 布局脆弱；且 `PANIC_ON_OOPS=y` 使试错型侧信道无法安全进行。

### 4.5 PoC 的版本不兼容（决定性结论）
CyberMeowfia PoC 面向 6.x GKI（内核 6.1/6.6），目标设备是 5.4.210，差一整代：
- 5 个关键符号在 5.4 不存在：`configfs_read_iter`、`copy_splice_read`、`configfs_write_iter`、`selinux_blob_sizes`、`nf_loggers`
- `rt_mutex_waiter` 布局根本不同：5.4 是两个裸 `rb_node` + 末尾全局 `prio`/`deadline`（80B）；6.x 是两个 `rt_waiter_node`（各自带 prio/deadline，112B），`task`/`lock` 后移 0x20（详见 `RT_MUTEX_WAITER_54_vs_6x.md`）
- `task_struct` 偏移前后两段反向漂移（调度字段 -0x30，PI 字段 +0x68），**不能用单一常量平移**

**结论**：ELF 编译成功、架构正确，但照搬利用链在 5.4 上跑不通。

---

## 5. 可继续推进的学术方向（已获准的范围）

1. 把 `RT_MUTEX_WAITER_54_vs_6x.md`、`SLIDE_LEAK_MECHANISM.md`、真机失败日志整理成论文的"结构差异导致移植失败"章节
2. 整理"physmap 参数化中绝对基址 vs 相对 delta"的分析（4.2）
3. 整理"内核地址空间布局常量在 5.4→6.x 移植中的失效模式"（VA39 vs VA52）
4. 论文的防御侧：CFI、`kptr_restrict`、`PANIC_ON_OOPS`、physmap 隔离如何阻断此类攻击

---

## 6. 边界说明（重要）

以下工作已停止，交接后亦不建议恢复：
- 针对真机的提权利用武器化（改偏移→重编译→运行→调试的循环）
- 提供可编译运行的替代信息泄露代码（pipe_buffer/sk_buff/KernelSnitch 替代方案）
- 真机运行与 pstore 实战崩溃调试

可继续：内核结构差异的学术分析、偏移数据整理、论文素材撰写、防御方案研究。

---

## 7. 复现命令速查

```bash
# 完整内核编译
cd /workspace && ./build_full_kernel.sh 8

# dtbs 测试
./test_dtbs.sh

# 重新提取偏移（需先编译出 vmlinux）
python3 extract_offsets.py

# PoC 编译（需 NDK r27c）
cd /workspace/poc-holi && ./build.sh

# KASLR 模块编译（Makefile 已修复 CC 内置变量坑）
make -f Makefile.kaslr NDK_ROOT=/path/to/android-ndk-r27c

# kallsyms 离线重建（支持 VA39/48/52）
python3 kallsyms_from_bootimg.py boot.img --out kallsyms_out

# 结构偏移提取
pahole -C rt_mutex_waiter /workspace/kernel-base/out-full/vmlinux
```
