#!/bin/bash
# ============================================================
# 阶段三测试脚本：只编译 holi 设备树（dtb），验证跨版本合并结果
# 目标：kernel-base (5.4.210) + kernel-ref2 (5.4.302 holi dts)
#
# 用法：cd /workspace && bash test_dtbs.sh 2>&1 | tee /workspace/dtbs_build.log
# 前置：已执行 B3 合并（merge_holi_dts.sh）并应用兼容补丁
# ============================================================
set -o pipefail
cd /workspace/kernel-base || exit 1

# 关键：必须设置 CC 为带 --target 的 clang，否则 Kconfig 的 $(success,$(CC) --version) 解析失败
# 用系统 clang + aarch64 target + GNU binutils 即可完成 prepare0 与 dtc 阶段
export CC="clang --target=aarch64-linux-gnu"
export CROSS_COMPILE=aarch64-linux-gnu-
export ARCH=arm64

OUT=out-dtbs
rm -rf "$OUT"

echo "========== [1/2] 生成 defconfig =========="
make O="$OUT" ARCH=arm64 CC="$CC" vendor/holi_defconfig 2>&1 || {
    echo "!!! defconfig 失败"; exit 1;
}

echo "========== [2/2] 编译全部 holi dtb =========="
# 注意：用数组传目标，避免 zsh/bash 对字符串的分词差异
DTBS=(
  vendor/qcom/holi-atp.dtb vendor/qcom/holi-cdp.dtb
  vendor/qcom/holi-cdp-lcd.dtb vendor/qcom/holi-cdp-lcd-pm6125.dtb
  vendor/qcom/holi-cdp-pm6125.dtb vendor/qcom/holi.dtb
  vendor/qcom/holi-mtp.dtb vendor/qcom/holi-mtp-pm6125.dtb
  vendor/qcom/holi-mtp-pm6125-nopmi.dtb vendor/qcom/holi-mtp-usbc.dtb
  vendor/qcom/holi-mtp-usbc-pm6125.dtb vendor/qcom/holi-qrd.dtb
  vendor/qcom/holi-qrd-pm6125.dtb vendor/qcom/holi-qrd-pm6125-nopmi.dtb
  vendor/qcom/holi-rumi.dtb
)
make -j$(nproc) O="$OUT" ARCH=arm64 CC="$CC" CROSS_COMPILE="$CROSS_COMPILE" "${DTBS[@]}" 2>&1
RC=$?

echo "========== 结果 =========="
echo "dtbs 返回码: $RC"
COUNT=$(find "$OUT/arch/arm64/boot/dts/vendor/qcom" -maxdepth 1 -name 'holi*.dtb' 2>/dev/null | wc -l)
echo "生成的 holi dtb 数量: $COUNT / 15"
if [ "$COUNT" -eq 15 ] && [ $RC -eq 0 ]; then
    echo ">>> 编译成功：全部 15 个 holi 设备树已生成"
else
    echo ">>> 编译未完全通过，请检查上方错误"
fi
exit $RC
