# CVE-2026-43499 PoC → holi/SM4350 (5.4) 适配说明

## 1. 调研结论：最接近的 ARM64 PoC 仓库

按"与漏洞最接近 + 完整度 + 可用性"排序：

| 仓库 | 架构 | 内核 | 许可 | 完整度 | 备注 |
|---|---|---|---|---|---|
| **NebuSec/CyberMeowfia** (`IonStack/CVE-2026-43499`) | ARM64 | 6.x GKI (Pixel 6/7/8) | Apache-2.0 | ⭐⭐⭐⭐⭐ 完整武器化 | **本次采用**。含 preload.so、su_daemon、多机型 target.h、slide/fops/pipe/root 全链 |
| Linuxoid-cn/CVE-2026-43499-Poc-Analysis | ARM64 | 6.x | AGPL-3.0 | ⭐⭐⭐⭐ | 含 `generate_target.py` (boot.img→target.h)，分析价值高 |
| 233laoliu/mt6985-cve-2026-43499 | ARM64 | 5.15 MT6985 | — | ⭐⭐⭐ | 联发科平台，从两版固件提符号，方法论可参考 |
| 4.19 Qualcomm 适配版 (sploitus A7E4D6DB) | ARM64 | 4.19.157 | Apache-2.0 | ⭐⭐⭐⭐ | **高通平台，最接近你的环境**，见下 |
| MobiusM/CVE-2026-43499 | 通用 | — | — | ⭐ | 仅 `trigger.c` 触发 PoC，会 panic，无提权 |
| tc3650/CVE-2026-43499-armv7 | ARM32 | 5.4.161 | — | ⭐⭐ | 华为 Watch 4 Pro，只到触发，核心阻塞未解 |
| gitchw/ghostlock-cve-2026-43499 | ARM32 | 5.4.210 | — | ⭐⭐⭐ | 华为 Watch 4 Pro，**完整 root 实现**，含 ARM32 shellcode |

**给你的建议**：你的设备是高通 5.4，最有借鉴价值的是两个：
1. **CyberMeowfia**（我们已移植其工程骨架）
2. **4.19 Qualcomm 适配版**——它专门做了"6.x→高通老内核"的降维，补丁思路直接适用。可在 sploitus 搜 ID `A7E4D6DB-C924-5C16-A433-AC9FEC2F012D` 获取其 `adaptation-4.19.patch`。

---

## 2. 关于 ARM32 → ARM64 shellcode 移植

你问的"如果只有华为 Watch 的 ARM32 版本，如何把 ARM32 shellcode 换成 ARM64"——这里有个**重要认知需要先纠正**：

> CyberMeowfia 的 ARM64 利用链**根本不用内核态 shellcode 提权**。
> 它的做法是：通过 physmap 任意读写，**直接把 `init_cred` 的地址写进 `current->real_cred`/`cred`**，并清零 SELinux enforcing 和 seccomp——完全靠数据改写，不执行任何注入指令。
> 因此也就绕开了 ARM64 的 PXN（内核不可执行用户态代码）和 CFI（间接跳转校验）问题。

只有华为 Watch 的 ARM32 版本（gitchw 仓库）才用 `commit_creds(prepare_kernel_cred(0))` 的 shellcode 方式，因为那台设备 `PXN` 未启用、内核栈可执行。

### 若你确实需要 ARM32→ARM64 shellcode 移植（教学参考）

| 维度 | ARM32 (AAPCS) | ARM64 (AAPCS64) | 移植要点 |
|---|---|---|---|
| 参数传递 | `r0,r1,r2,r3` + 栈 | `x0-x7` + 栈 | `commit_creds(prepare_kernel_cred(0))` 第一参数从 r0 改 x0 |
| 返回地址 | `lr` (r14) | `x30` (lr) | 用 `blr` 而非 `blx` |
| 间接调用 | `blx r3` | `blr x3` | 目标地址需先 `ldr x3, =addr` |
| 指令集 | ARM/Thumb | AArch64 (固定 4 字节) | 全部重写，不能二进制翻译 |
| 立即数 | 受 8 位旋转限制 | 16 位 + 移位 (`movz/movk`) | 64 位地址用 `movz/movk` 分 4 段加载 |
| 栈对齐 | 8 字节 | **16 字节强制** | 入口需 `sub sp,sp,#16` 保持对齐 |
| 内存保护 | 该设备 PXN 关 | 全机 PXN/PAN 开 | **shellcode 放内核态可执行页**，不能直接跳用户态 |
| CFI | 无 | Pixel 6.x 有 | 间接调用需绕过 CFI（或像 PoC 那样完全不用间接调用） |

ARM64 版 `commit_creds(prepare_kernel_cred(0))` 概念性 shellcode（**仅示意，实际利用请用数据改写路线**）：

```asm
// x0 = 0
mov     x0, #0
// 加载 prepare_kernel_cred 绝对地址 (运行时按 slide 重定位)
ldr     x16, =PREPARE_KERNEL_CRED_ADDR
blr     x16              // x0 = new cred
mov     x19, x0          // 保存 cred (callee-saved)
// 加载 commit_creds
ldr     x16, =COMMIT_CREDS_ADDR
blr     x16              // commit_creds(new cred)
ret
```

关键差异：`ldr x16, =literal` 在 ARM64 里是伪指令，汇编器会在附近放 literal pool；若地址超出 ±1MB 需改用 `movz/movk` 逐段构造。而且写入点必须落在**内核可执行页**（PoC 用 physmap 伪造 `file_operations` 达成），否则 PXN 会直接 panic。

---

## 3. 编译进 target.h 的 5.4 适配细节

我已生成 `poc-holi/src/targets/holi/target.h`，映射规则：

- **48 项直接映射**：ashmem 系列、kmalloc_caches、security_hook_heads、init_task、init_cred、task_struct/ cred/file_operations 各字段——全部来自你本地 `target.h`（DWARF 提取），已核对正确。
- **5 项缺失，用 5.4 等价替代并标注 FIXME**：

| PoC 宏 | 5.4 替代 | 说明 |
|---|---|---|
| `CONFIGFS_READ_ITER` | `configfs_read_file` (0x2cccf8) | 5.4 configfs 用 `.read`，不是 `.read_iter`；fops 槽位也不同 |
| `CONFIGFS_BIN_WRITE_ITER` | `configfs_write_bin_file` (0x2cd1b0) | 同上 |
| `COPY_SPLICE_READ` | `noop_llseek` (0x221338) 占位 | 5.4 无此符号，需重新设计 splice 路由 |
| `SELINUX_BLOB_SIZES` | 0 | 5.4 直接 `cred->security` (已设 `SELINUX_CRED_BLOB_OFF=0`) |
| `SLIDE_LOGGERS_0_1` | 0 | 5.4 无 `nf_loggers[]`，用 `nfulnl_logger` 单锚点 |

- **physmap 参数**（`P0_PHYS_OFFSET=0x40000000` 等）用 QSSI 典型值，**必须真机 `/proc/iomem` 核对**。

---

## 4. 剩余工作（要真正在 5.4 上跑通）

1. **重写 CFI 读/写原语**：把 `fops.c` 里对 `configfs_read_iter/write_iter` 的 fops 槽位改写，换成 5.4 `configfs_file_operations` 的 `.read`/`.write` 槽位（偏移见 `target.h` 的 `FOPS_READ_OFF=0x10`/`FOPS_WRITE_OFF=0x18`）。
2. **kmalloc 几何**：common.h 里 `KMALLOC_CACHE_TYPES=4`（含 cgroup）改为 5.4 的 3；`KMALLOC_PIPE_INDEX`、slab 数量按 4.19 适配版的补丁重算。
3. **KASLR 锚点**：用 `kaslr_resolve.c` + `nfulnl_logger` 单锚点替代 `nf_loggers[0]` 双锚点。
4. **pipe_inode_info 布局**：5.4 的 `nrbufs=0x38/curbuf=0x3c/buffers=0x40`（本地已提取），与 PoC  hardcoded 的 6.x 值不同，需核对 `PIPE_HEAD_OFF` 等。
5. **调试**：按 `RUN_AND_DEBUG.md` 抓 pstore，逐项排错。

---

## 5. 参考获取 4.19 高通适配补丁

```bash
# sploitus 页面 (需在浏览器打开)
# https://sploitus.com/exploit?id=A7E4D6DB-C924-5C16-A433-AC9FEC2F012D
# 下载其中的 adaptation-4.19.patch, 这是"6.x PoC → 高通老内核"的现成降维补丁
```
