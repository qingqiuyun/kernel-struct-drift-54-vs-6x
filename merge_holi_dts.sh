#!/bin/bash
# 阶段一 B3：把参考库 kernel-ref2 (LineageOS/android_kernel_oneplus_sm4350)
# 的 holi/SM4350 设备树合并进 CodeLinaro 基线 kernel-base (5.4.210)
# 用法：在 /workspace 下执行  bash merge_holi_dts.sh
set -e

BASE=/workspace/kernel-base
SRC_DTS=/tmp/vendor_full            # 参考库 arch/arm64/boot/dts/vendor/ 全量导出
REF=/tmp/repo_sm4350                # 参考库 git 仓库（用于导出 dt-bindings 头文件）

echo "[1/5] 复制 vendor 设备树 (dts/dtsi) 到基线 ..."
mkdir -p "$BASE/arch/arm64/boot/dts/vendor"
cp -a "$SRC_DTS"/* "$BASE/arch/arm64/boot/dts/vendor/"
echo "      已复制 dts/dtsi: $(find "$BASE/arch/arm64/boot/dts/vendor" -type f \( -name '*.dts' -o -name '*.dtsi' \) | wc -l) 个"

echo "[2/5] 导出并复制 holi 专用 dt-bindings 头文件 ..."
cd "$REF"
for h in $(git ls-tree -r --name-only HEAD -- include/dt-bindings | grep -iE 'holi|sm4350'); do
    out="$BASE/$h"
    mkdir -p "$(dirname "$out")"
    git show "HEAD:$h" > "$out"
done
echo "      已复制 holi 头文件: $(find "$BASE/include/dt-bindings" -iname '*holi*' | wc -l) 个"

echo "[3/5] 写 vendor/Makefile（注册 qcom 子目录）..."
cat > "$BASE/arch/arm64/boot/dts/vendor/Makefile" <<'EOF'
# SPDX-License-Identifier: GPL-2.0
vendor := $(srctree)/$(src)
ifneq "$(wildcard $(vendor)/qcom)" ""
	subdir-y += qcom
endif
ifneq "$(wildcard $(vendor)/dre)" ""
	subdir-y += dre
endif
EOF

echo "[4/5] 写 vendor/qcom/Makefile（注册 holi dtb / dtbo）..."
DTBS="holi-atp holi-cdp holi-cdp-lcd holi-cdp-lcd-pm6125 holi-cdp-pm6125 \
holi holi-mtp holi-mtp-pm6125 holi-mtp-pm6125-nopmi holi-mtp-usbc \
holi-mtp-usbc-pm6125 holi-qrd holi-qrd-pm6125 holi-qrd-pm6125-nopmi holi-rumi"
OVERLAYS="holi-atp-overlay holi-cdp-lcd-overlay holi-cdp-lcd-pm6125-overlay \
holi-cdp-overlay holi-cdp-pm6125-overlay holi-mtp-overlay \
holi-mtp-pm6125-nopmi-overlay holi-mtp-pm6125-overlay holi-mtp-usbc-overlay \
holi-mtp-usbc-pm6125-overlay holi-qrd-overlay holi-qrd-pm6125-nopmi-overlay \
holi-qrd-pm6125-overlay holi-rumi-overlay"
{
    echo "# SPDX-License-Identifier: GPL-2.0"
    echo "dtb-\$(CONFIG_ARCH_QCOM) += $(for f in $DTBS; do echo -n "$f.dtb "; done)"
    echo ""
    echo "ifeq (\$(CONFIG_BUILD_ARM64_DT_OVERLAY),y)"
    echo "dtbo-\$(CONFIG_ARCH_QCOM) += $(for f in $OVERLAYS; do echo -n "$f.dtbo "; done)"
    echo "endif"
    echo ""
    echo "always := \$(dtb-y)"
    echo "targets += dtbs"
} > "$BASE/arch/arm64/boot/dts/vendor/qcom/Makefile"

echo "[5/5] 写 vendor/dre/Makefile（注册 dre dtbo）..."
cat > "$BASE/arch/arm64/boot/dts/vendor/dre/Makefile" <<'EOF'
# SPDX-License-Identifier: GPL-2.0
ifeq ($(CONFIG_BUILD_ARM64_DT_OVERLAY),y)
dtbo-$(CONFIG_ARCH_QCOM) += dre-20818-mtp-overlay.dtbo
endif
always := $(dtb-y)
targets += dtbs
EOF

echo "=== 合并完成 ==="
echo "vendor dts 文件数: $(find "$BASE/arch/arm64/boot/dts/vendor" -type f \( -name '*.dts' -o -name '*.dtsi' \) | wc -l)"
echo "holi 头文件数: $(find "$BASE/include/dt-bindings" -iname '*holi*' | wc -l)"
cat "$BASE/arch/arm64/boot/dts/vendor/qcom/Makefile"
