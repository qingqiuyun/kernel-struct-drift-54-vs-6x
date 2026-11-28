#!/usr/bin/env bash
# =============================================================================
# Holi (SM4350) 完整内核编译脚本 —— Linux 5.4.210 基线 + 5.4.302 设备树
#
# 用法:
#   ./build_full_kernel.sh [并行线程数]       例: ./build_full_kernel.sh 8
#
# 可选环境变量覆盖:
#   TC_DIR=/path/to/clang-r383902b   指定 Clang 工具链目录
#   CROSS_COMPILE=aarch64-linux-gnu- 指定 binutils 前缀
#   MRPROPER=1                       编译前额外执行 make mrproper（彻底清理）
#
# 产物:
#   kernel-base/out-full/arch/arm64/boot/Image      (未压缩内核镜像)
#   kernel-base/out-full/arch/arm64/boot/dtbo.img    (DT overlay 镜像)
#   kernel-base/out-full/vmlinux                     (带符号的内核 ELF)
# =============================================================================

set -euo pipefail

JOBS="${1:-4}"                       # 默认 4 线程，内存有限时请传更小值
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KERNEL_DIR="$SCRIPT_DIR/kernel-base"
PATCH_FILE="$SCRIPT_DIR/holi-compat.patch"
ARTIFACT_TAR="$SCRIPT_DIR/holi-merge-artifacts.tar.gz"
OUT_DIR="out-full"

log() { printf '\n\033[1;32m[%s]\033[0m %s\n' "BUILD" "$*"; }
die() { printf '\n\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# 1. 前置检查
# ---------------------------------------------------------------------------
log "检查源码与依赖"
[ -d "$KERNEL_DIR/.git" ] || die "找不到内核源码: $KERNEL_DIR"
[ -f "$PATCH_FILE" ]      || die "找不到补丁: $PATCH_FILE"

# 定位 Clang 工具链（默认同级 toolchain/clang-r383902b，兼容其他命名）
if [ -z "${TC_DIR:-}" ]; then
    for d in "$SCRIPT_DIR/toolchain"/clang-r383902b \
             "$SCRIPT_DIR/toolchain"/clang-r383902 \
             "$SCRIPT_DIR/toolchain"/clang-*; do
        if [ -x "$d/bin/clang" ]; then TC_DIR="$d"; break; fi
    done
fi
[ -x "${TC_DIR:-/nonexistent}/bin/clang" ] || \
    die "找不到 AOSP Clang。请把 r383902b 解压到 toolchain/ 下，或用 TC_DIR= 指定目录。"
log "工具链: $TC_DIR ($("$TC_DIR/bin/clang" --version | head -1))"

# ---------------------------------------------------------------------------
# 2. 恢复新增文件（补丁只含“修改”，新增的 dts/头文件/defconfig 在归档里）
# ---------------------------------------------------------------------------
if [ ! -f "$KERNEL_DIR/arch/arm64/configs/vendor/holi_defconfig" ]; then
    log "从归档恢复新增的设备树/头文件/defconfig"
    [ -f "$ARTIFACT_TAR" ] || die "缺少 $ARTIFACT_TAR，无法恢复新增文件"
    tar xzf "$ARTIFACT_TAR" -C "$KERNEL_DIR"
fi

# ---------------------------------------------------------------------------
# 3. 应用兼容性补丁（幂等：已应用则跳过）
# ---------------------------------------------------------------------------
log "应用兼容性补丁"
if git -C "$KERNEL_DIR" apply --check --reverse "$PATCH_FILE" 2>/dev/null; then
    log "补丁已应用，跳过"
elif git -C "$KERNEL_DIR" apply --check "$PATCH_FILE" 2>/dev/null; then
    git -C "$KERNEL_DIR" apply "$PATCH_FILE"
    log "补丁应用成功"
else
    die "补丁无法干净应用。请先确认内核源码是干净的基线（git status 无相关改动）。"
fi

# ---------------------------------------------------------------------------
# 4. 环境配置（AOSP Clang 11.0.2 / r383902b）
# ---------------------------------------------------------------------------
cd "$KERNEL_DIR"
export PATH="$TC_DIR/bin:$PATH"
export ARCH=arm64
export SUBARCH=arm64
export CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}"
export CLANG_TRIPLE="${CLANG_TRIPLE:-aarch64-linux-gnu-}"
export CC=clang
export LLVM=1
export LLVM_IAS=1
export KCFLAGS="${KCFLAGS:--Wno-error}"   # 抑制 -Werror 导致的跨版本告警中断

log "环境变量: ARCH=$ARCH CC=$CC LLVM=$LLVM_IAS CROSS_COMPILE=$CROSS_COMPILE"

# ---------------------------------------------------------------------------
# 5. 清理
# ---------------------------------------------------------------------------
log "清理旧产物 ($OUT_DIR)"
rm -rf "$OUT_DIR"
if [ "${MRPROPER:-0}" = "1" ]; then
    make mrproper >/dev/null 2>&1 || true
fi
mkdir -p "$OUT_DIR"

# ---------------------------------------------------------------------------
# 6. 加载 defconfig + 打开 DT overlay（dtbo.img 的前提）
# ---------------------------------------------------------------------------
log "加载 vendor/holi_defconfig"
make O="$OUT_DIR" ARCH=arm64 LLVM=1 LLVM_IAS=1 CC=clang vendor/holi_defconfig

log "打开 CONFIG_BUILD_ARM64_DT_OVERLAY / CONFIG_OF_OVERLAY"
./scripts/config --file "$OUT_DIR/.config" \
    -e BUILD_ARM64_DT_OVERLAY -e OF_OVERLAY
make O="$OUT_DIR" ARCH=arm64 LLVM=1 LLVM_IAS=1 CC=clang olddefconfig >/dev/null

# ---------------------------------------------------------------------------
# 7. 编译 Image + 全部 dtb/dtbo
# ---------------------------------------------------------------------------
log "编译内核镜像与设备树（JOBS=$JOBS）"
make -j"$JOBS" O="$OUT_DIR" ARCH=arm64 \
    LLVM=1 LLVM_IAS=1 CC=clang \
    CROSS_COMPILE="$CROSS_COMPILE" CLANG_TRIPLE="$CLANG_TRIPLE" \
    KCFLAGS="$KCFLAGS" \
    Image dtbs

# ---------------------------------------------------------------------------
# 8. 打包 dtbo.img（基线内核无 mkdtimg，内置 Android dt_table 打包器）
# ---------------------------------------------------------------------------
DTBO_DIR="$OUT_DIR/arch/arm64/boot/dts/vendor/qcom"
DTBO_IMG="$OUT_DIR/arch/arm64/boot/dtbo.img"
log "打包 dtbo.img"
python3 - "$DTBO_DIR" "$DTBO_IMG" <<'PY'
import os, struct, sys

dtbo_dir, out_img = sys.argv[1], sys.argv[2]
DT_TABLE_MAGIC = 0xD7B7AB1E
HEADER_SIZE    = 32   # 8 x uint32
ENTRY_SIZE     = 32   # dt_size, dt_offset, id, rev, custom[4]
PAGE_SIZE      = 2048

dtbos = sorted(f for f in os.listdir(dtbo_dir) if f.endswith('.dtbo'))
if not dtbos:
    sys.exit("没有找到 .dtbo 文件，请确认 CONFIG_BUILD_ARM64_DT_OVERLAY=y 已生效")

entries_off = HEADER_SIZE
data_off    = HEADER_SIZE + len(dtbos) * ENTRY_SIZE
payload     = bytearray()
entries     = []

for name in dtbos:
    with open(os.path.join(dtbo_dir, name), 'rb') as fp:
        data = fp.read()
    while data_off % 8:
        data_off += 1
        payload.append(0)
    entries.append((len(data), data_off, 0, 0, (0, 0, 0, 0)))
    payload.extend(data)
    data_off += len(data)
    while data_off % 8:
        data_off += 1
        payload.append(0)

total_size = data_off
header = struct.pack('<8I', DT_TABLE_MAGIC, total_size, HEADER_SIZE,
                     ENTRY_SIZE, len(dtbos), entries_off, PAGE_SIZE, 1)
entry_blob = b''.join(
    struct.pack('<8I', sz, off, ident, rev, *custom)
    for sz, off, ident, rev, custom in entries
)
with open(out_img, 'wb') as fp:
    fp.write(header)
    fp.write(entry_blob)
    fp.write(payload)

print(f"dtbo.img: {len(dtbos)} 个 overlay, {total_size} 字节")
PY

# ---------------------------------------------------------------------------
# 9. 结果汇总
# ---------------------------------------------------------------------------
log "编译完成 ✓"
printf '\n产物清单:\n'
ls -lh \
    "$OUT_DIR/vmlinux" \
    "$OUT_DIR/arch/arm64/boot/Image" \
    "$DTBO_IMG" 2>/dev/null || true
printf '\nDTB 数量: %s\n' \
    "$(find "$OUT_DIR/arch/arm64/boot/dts/vendor/qcom" -maxdepth 1 -name '*.dtb' | wc -l)"
printf 'DTBO 数量: %s\n' \
    "$(find "$DTBO_DIR" -maxdepth 1 -name '*.dtbo' | wc -l)"
