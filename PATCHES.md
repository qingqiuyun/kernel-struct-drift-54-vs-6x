# Holi 设备树跨版本合并：报错与补丁全记录

> 基线：CodeLinaro `msm-5.4` @ `LA.UM.9.15.r1-06300-KAMORTA.QSSI13.0`（内核 5.4.210）
> 参考：LineageOS `android_kernel_oneplus_sm4350` @ `lineage-24.0`（内核 5.4.302）
> 结果：**15/15 个 holi dtb 全部编译成功，0 错误**

---

## 一、编译测试方法（重要前提）

只编译设备树、不编译整个内核：

```bash
cd /workspace/kernel-base
export CC="clang --target=aarch64-linux-gnu"   # 必须带 --target，否则 Kconfig 解析失败
export CROSS_COMPILE=aarch64-linux-gnu-
export ARCH=arm64
make O=out-dtbs ARCH=arm64 CC="$CC" vendor/holi_defconfig
make -j$(nproc) O=out-dtbs ARCH=arm64 CC="$CC" CROSS_COMPILE="$CROSS_COMPILE" \
    vendor/qcom/holi-atp.dtb vendor/qcom/holi-mtp.dtb ...   # 逐个列出 holi dtb
```

> 不要直接 `make dtbs`：那会编译所有厂商（allwinner/hisilicon 等）的设备树，与 holi 无关且会引入无关错误。

---

## 二、遇到的全部错误与对应补丁

按出现顺序排列。前两个是**环境/工具链问题**，后面是**跨版本 API 不匹配**。

### 错误 1：`scripts/gcc-wrapper.py: SyntaxError: Missing parentheses`
- **原因**：5.4 内核脚本用 Python2 的 `print "..."` 语法，系统只有 Python3。
- **补丁**：
  ```python
  # scripts/gcc-wrapper.py 第34行
  - print "error, forbidden warning:", m.group(2)
  + print("error, forbidden warning:", m.group(2))
  ```

### 错误 2：`init/Kconfig:17: syntax error` / `invalid option`
- **原因**：未设置 `CC` 时，Kconfig 的 `$(success,$(CC) --version | ...)` 宏因 CC 为空而解析失败。
- **解决**：所有 make 命令都带 `CC="clang --target=aarch64-linux-gnu"`（见上）。

### 错误 3：`unknown register name 'x1' in asm`、`register 'sp' unsuitable`
- **原因**：系统 clang 默认 target 是 x86，编译 arm64 内核 prepare0 时汇编失败。
- **解决**：`CC="clang --target=aarch64-linux-gnu"` + `CROSS_COMPILE=aarch64-linux-gnu-`（需 `apt install gcc-aarch64-linux-gnu`）。

### 错误 4：`fatal error: 'dt-bindings/...h' file not found`（共 74 个头文件）
- **原因**：5.4.302 新增大量 dt-bindings 头文件，5.4.210 基线没有。
- **补丁（已最小化）**：从参考库按 holi 设备树的**依赖闭包**精确导出所需头文件：
  - 对 252 个基线已有但被覆盖的头文件：只保留闭包内 **25 个**，撤销其余 **227 个**（`git checkout HEAD -- <file>`），不影响其他平台。
  - 对新增头文件：只保留闭包内 **80 个**，删除闭包外 **91 个**。
  - 依赖闭包 = 所有 holi dts/dtsi 的 `#include <dt-bindings/...>` + 这些头文件内部的递归 include，共 118 个头文件路径。
  - 每轮删减后均清空产物重新编译验证，15/15 dtb 仍全部通过。
- 闭包内关键头文件包括：
  - `clock/qcom,gcc-holi.h`、`dispcc-holi.h`、`gpucc-holi.h`
  - `interconnect/qcom,holi.h`、`qcom,cpucp-l3.h`、`qcom,icc.h`
  - `iio/qcom,spmi-vadc.h`（含 159 个 `ADC5_*` 宏，基线为 0）
  - `phy/qcom,holi-qmp-usb3.h`

### 错误 5：`dt-bindings/arm/msm/msm_ion_ids.h: file not found`
- **原因**：参考库此文件是软链（`../../../uapi/linux/msm_ion_ids.h`），基线无此文件；直接复制会复制成路径字符串导致 dtc 语法错误。
- **补丁**：手工创建真实头文件 `include/dt-bindings/arm/msm/msm_ion_ids.h`：
  ```c
  #ifndef _DT_BINDINGS_ARM_MSM_ION_IDS_H
  #define _DT_BINDINGS_ARM_MSM_ION_IDS_H
  #define ION_SYSTEM_HEAP_ID             0
  #define ION_SECURE_HEAP_ID             1
  #define ION_SECURE_CARVEOUT_HEAP_ID    2
  #define ION_SECURE_DISPLAY_HEAP_ID     3
  #define ION_CP_MM_HEAP_ID              4
  #define ION_USER_CONTIG_HEAP_ID        5
  #define ION_ADSP_HEAP_ID               6
  #define ION_AUDIO_CARVEOUT_HEAP_ID     7
  #define ION_QSECOM_HEAP_ID             8
  #define ION_QSECOM_TA_HEAP_ID          9
  #define ION_SPSS_HEAP_ID               10
  #define ION_AUDIO_ML_HEAP_ID           11
  #define ION_DISPLAY_HEAP_ID            12
  #define ION_TUI_CARVEOUT_HEAP_ID       13
  #endif
  ```

### 错误 6：`holi-regulators-pm6350.dtsi:351 syntax error`（`RPM_SMD_REGULATOR_MODE_*` 未定义）
- **原因**：基线 `qcom,rpm-smd-regulator.h` 只有 `LEVEL_*` 宏，缺 5.4.302 引入的 `MODE_*` 宏。
- **补丁**：在 `include/dt-bindings/regulator/qcom,rpm-smd-regulator.h` 的 `#endif` 前加入：
  ```c
  #define RPM_SMD_REGULATOR_MODE_PASS  0
  #define RPM_SMD_REGULATOR_MODE_AUTO  1
  #define RPM_SMD_REGULATOR_MODE_LPM   2
  #define RPM_SMD_REGULATOR_MODE_HPM   3
  ```

### 错误 7：`pm7250b.dtsi:222 syntax error`（`ADC5_DIE_TEMP` 未定义）
- **原因**：见错误 4，`qcom,spmi-vadc.h` 旧版缺 `ADC5_*` 宏，已随 612 头文件覆盖解决。

### 错误 8：`linux-event-codes.h:1.1-3 syntax error`（无关平台报的）
- **原因**：批量覆盖时把 dtc 的软链 `scripts/dtc/include-prefixes/dt-bindings` 下游文件写成了路径字符串，破坏了软链。
- **解决**：`git checkout HEAD -- scripts/dtc/include-prefixes/` 恢复；并恢复被破坏的 `include/uapi/linux/input-event-codes.h`（`git checkout HEAD -- include/uapi/linux/input-event-codes.h`）。
- **教训**：批量覆盖头文件时，凡是软链目标都要跳过或用 git 恢复。

---

## 三、设备树注册（Makefile）

基线 `arch/arm64/boot/dts/Makefile` 原生支持 vendor 目录（检测 `vendor/Makefile` 存在即 `subdir-y += vendor`），因此新建：

- `arch/arm64/boot/dts/vendor/Makefile`：`subdir-y += qcom`、`subdir-y += dre`
- `arch/arm64/boot/dts/vendor/qcom/Makefile`：注册 15 个 `holi*.dtb` + 14 个 `holi*-overlay.dtbo`
- `arch/arm64/boot/dts/vendor/dre/Makefile`：注册 `dre-20818-mtp-overlay.dtbo`

---

## 四、产物

```
/workspace/kernel-base/out-dtbs/arch/arm64/boot/dts/vendor/qcom/
  holi.dtb, holi-atp.dtb, holi-cdp.dtb, holi-cdp-lcd.dtb,
  holi-cdp-lcd-pm6125.dtb, holi-cdp-pm6125.dtb, holi-mtp.dtb,
  holi-mtp-pm6125.dtb, holi-mtp-pm6125-nopmi.dtb, holi-mtp-usbc.dtb,
  holi-mtp-usbc-pm6125.dtb, holi-qrd.dtb, holi-qrd-pm6125.dtb,
  holi-qrd-pm6125-nopmi.dtb, holi-rumi.dtb
```

dtc 仅有 `avoid_default_addr_size` 之类无害警告，不影响使用。

## 五、注意事项

- **最小化已应用**：初版曾全量覆盖 612 个 dt-bindings（改动 253 个基线文件），后经依赖闭包分析精简——如今仅改动 **26 个**基线文件（25 个必需头文件 + gcc-wrapper.py），新增头文件从 171 个精简到 80 个。对其他平台的影响降到最低，且 15/15 dtb 编译仍全部通过。
- 完整 git diff 见 `/workspace/holi-compat.patch`（45KB，26 个文件）；未跟踪的新文件（1130 个 dts/dtsi + 80 个新增头文件 + defconfig）打包在 `/workspace/holi-merge-artifacts.tar.gz`。
