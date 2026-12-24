# 工作考勤表 · 鸿蒙版（HarmonyOS / ArkTS）

本目录是「工作考勤表」的 HarmonyOS PC（2in1）实现，与仓库根目录的桌面版（Python / PySide6）共用同一套核算口径。逻辑层是可在 Node 中测试的纯 TS（`core/`），界面是 ArkUI 状态管理 V2（`harmony/`）。

## 目录结构

```
harmony-app/
├─ core/          纯 TS 逻辑层：model / calc / holidays / minwage.data / paycatalog / api / csv / num
├─ tests/         Vitest 单测 + 与桌面版 Python 的数值对拍
├─ fixtures/      对拍基准目录（baseline.json 含真实工资，本地生成、不入库）
├─ scripts/       数据表导出、对拍基准导出、HAP 构建与打包脚本
└─ harmony/       DevEco Studio 工程（AppScope + entry；ArkTS 源码在 entry/src/main/ets/）
```

`core/` 必须同时满足 Node（vitest）与 ArkTS 语法：禁止 `any` / `unknown` / 索引签名 / `Function` 类型，全部使用显式类型。

> `harmony/entry/src/main/ets/core/` 是 `core/` 的自动副本，由 `scripts/build_hap.ps1` 或仓库根 `scripts/sync_minwage.py` 同步；**只改 `core/*.ts`**。

## 跑逻辑层测试（无需鸿蒙工具链）

```powershell
cd harmony-app
npm install
npm test          # vitest：93 个纯逻辑用例 + 对拍（当前共 138；对拍用例随本地 baseline.json 变化）
```

`fixtures/baseline.json` 含真实工资数据，不入库；缺失时对拍分支自动跳过。需要在自己的机器上生成时（只读桌面版存档）：

```powershell
.venv\Scripts\python.exe harmony-app\scripts\dump_baseline.py
npm test
```

最低工资数据与表结构按 `341 地级 + 2866 县区` 校验；改完桌面端最低工资数据后运行 `python scripts/sync_minwage.py` 重新生成并同步 `ets/core/`。

## 构建 HAP

前置：**DevEco Studio 26.x**（含 HarmonyOS SDK）与 Node.js（用 DevEco 自带的即可；`package.json` 要求 `>=18`）。仓库路径须为 **ASCII**（hvigor 不支持中文绝对路径）。

### 一键打包（推荐）

Windows（仓库根目录）：

```powershell
一键打包.bat harmony              # 构建 HAP → release/AttendanceHarmony-v<版本>-<模式>[-unsigned].hap
一键打包.bat harmony -Install     # 构建并安装到已连接的模拟器 / 真机并启动
一键打包.bat harmony -Clean       # 先清理构建缓存
```

macOS / Linux / Git Bash：

```bash
./一键打包.sh harmony             # 构建 HAP
./一键打包.sh harmony --install   # 构建 + 安装并启动
./一键打包.sh harmony --check     # 只自检工具链，不构建
./一键打包.sh harmony --clean     # 先清理缓存
```

脚本会自动查找 DevEco Studio 与 `hdc`、同步 `core/` → `ets/core/`、编译（release 失败自动退回 debug），并优先收集已签名产物；未配置签名时产物文件名带 `-unsigned`。

### 手动构建

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_hap.ps1
# 产物：harmony/entry/build/default/outputs/default/entry-default-unsigned.hap
hdc install -r harmony/entry/build/default/outputs/default/entry-default-unsigned.hap
hdc shell aa start -a EntryAbility -b com.keyiming.attendance
```

- DevEco 默认查找 `D:\DevEco Studio` / `C:\Program Files\Huawei\DevEco Studio`，可用环境变量 `DEVECO_STUDIO_HOME` 或脚本参数指定。
- **HAP 不能在鸿蒙 PC 上编译**（设备没有 DevEco SDK / hvigor / node），需在 Windows 或 macOS 开发机构建后再 `hdc install`。
- 只有运行设备侧 `ohosTest` 时才需要 `cd harmony && ohpm install`；正常构建无需 `oh_modules`。

## 签名与分发

仓库不含任何证书，可用自己的华为账号在 DevEco 中签名：

1. **只在模拟器 / 已开调试授权的设备上运行**：不签名也能安装（`一键打包.bat harmony -Install`）。
2. **自己的真机**：DevEco 打开 `harmony/` → `File → Project Structure → Signing Configs` → 勾选 `Automatically generate signature` 并登录华为账号；自动签名只对连接过 / 在 AGC 登记过的设备 UDID 生效（单账号上限 100 台）。
3. **公开分发**：在 AGC 创建应用（`bundleName` 改成自己的反向域名）、申请发布证书与 Profile，手动配置签名后通过邀请测试 / AppGallery / 企业内部分发。

注意：

- 签名文件（`.p12` / `.cer` / `.p7b` / `.csr`）已加入 `.gitignore`，**不要入库**。
- DevEco 自动签名可能把本机证书路径写入 `harmony/build-profile.json5` 的 `signingConfigs`；提交前请还原为 `"signingConfigs": []`。
- 改 `AppScope/app.json5` 的 `bundleName` 等于更换应用身份，已安装旧版本的数据不会迁移。

## 数据与隐私

- 应用数据只保存在应用沙箱内的 Preferences，不写外部目录：
  - 月份账本（键 `YYYY-MM`）、参数模板、相关单位、工作地、锁定状态：**明文 JSON**（其他应用读不到）
  - `api_config` 单键保存 API 配置：地址 / 模型明文，**API Key 由 HUKS AES-256-GCM 加密** —— `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）`；HUKS 不可用时降级明文并在界面提示
- 账本不依赖设备密钥：换机 / 备份恢复后仍可打开；代价是系统备份里的账本为明文。
- 导出 CSV 时由系统「另存为」对话框选择保存位置。
- 以下含真实数据的生成物**不入库**：
  - `harmony/entry/src/main/resources/rawfile/seed_months.json`
  - `harmony/entry/src/main/ets/model/demo.data.ts`（按需生成，当前代码未引用）
  - `fixtures/baseline.json`

## 与桌面版的差异

| 项 | 桌面版 | 鸿蒙版 |
| --- | --- | --- |
| 界面 | PySide6 / Qt | ArkUI（状态管理 V2，`@ComponentV2`） |
| 存储 | 每月独立明文 JSON（`%LOCALAPPDATA%` 或 XDG 数据目录） | Preferences（应用沙箱） |
| API Key 加密 | Windows DPAPI / Linux 国密 SM2+SM4+HMAC-SM3 | HUKS AES-256-GCM |
| 导出 | `.xlsx`（openpyxl） | `.csv`（UTF-8 BOM，内容结构一致） |
| 月份切换 | 月历弹层选择年月 | `‹ 上月` / `下月 ›` + 历史月份列表 |
| 平台 | Windows / Linux | HarmonyOS PC（2in1） |

核算公式、最低工资表（31 省，`341 地级 + 2866 县区`）、节假日表、工资项目录与报表分组与桌面版一致；`tests/parity.test.ts` 负责与 Python 版逐字段对拍。两端字段结构同构但存储方式不同，**存档不能直接互换**。

## 许可证

GNU General Public License v3.0 or later（SPDX：`GPL-3.0-or-later`），全文见仓库根 [`LICENSE`](../LICENSE)；HAP 内 `resources/rawfile/LICENSE` 附有同一份全文。

本平台使用 **HarmonyOS SDK** 开发，适用《HarmonyOS SDK License Agreement》，条款见
[`harmony/licenses/HarmonyOS-SDK`](harmony/licenses/HarmonyOS-SDK)（SHA-256 见同名 `.sha256`）。
HAP 不含第三方运行时库；DevEco Studio、hvigor、TypeScript、Vitest 等构建 / 测试工具不随包分发。

Copyright (C) 2026-present 柯一鸣
