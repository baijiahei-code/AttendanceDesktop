<h1 align="center">工作考勤表（Attendance Desktop）</h1>

一款完全离线的 **月度考勤 + 工资核算** 工具，提供 **Windows / Linux 桌面版**（Python + PySide6）与 **HarmonyOS PC 鸿蒙版**（ArkTS + ArkUI），两端共用同一套核算口径与数据表。

按月记录出勤与工资项，自动计算加班费、社保 / 公积金、请假扣款、应发 / 实发、最低工资与工时合规判定，把每月「填表 + 算工资」从 Excel 公式里解放出来。

## 功能特性

- **考勤日历**：每日 9 种出勤状态 + 法定节假日 / 其他视为提供正常劳动标记 + 日加班 / 请假小时；右键快捷编辑；可按周末 / 法定节假日 / 调休铺设（本地表或自行配置的 API，各自独立）
- **工资核算**：工资项分计入最低工资标准的工资 / 公司补贴 / 固定津贴 / 按出勤津贴四类；三档加班（工作日 ×1.5 / 休息日 ×2 / 法定节假日 ×3）；社保 / 公积金个人与公司部分；个税手动或按月度预扣率表自动计算；请假天数 / 小时扣款；应发、扣除、实发、公司成本自动串联
- **合规判定**：最低工资、月工时 ≤ 220h、月加班 ≤ 36h、上班 ≤ 26 天、单日加班 ≤ 3h，并显示公司每小时成本与非全日制小时最低工资的参考比较
- **工作地与最低工资**：省 → 地级市 → 县区三级选择；内置全国最低工资表（31 省，341 地级 + 2866 县区，含县区级差异表）；也可配置自己的 OpenAI 兼容 API 联网查询（**无内置默认 API**，不配置不会联网）
- **相关单位**：与月份无关的独立页，内置 11 类单位档案（同类型可多家）；每行「🔍 去搜索」复制统一社会信用代码 / 名称并打开公示系统，工资代发银行行为「📋 复制」；可通过页内锁锁定，重启后保持
- **锁定机制**
  - **整月锁定**：整月只读（UI 禁用 + 写入入口拦截），仍可查看、切月、导出 Excel
  - **字段级锁**（参数页三个独立锁）：
    - 月最低工资：锁定 = 禁止手改，仍接受切换地区 / 本地表 / API 自动填充
    - 加班费计算基数、公积金缴费基数：锁定 = 跟随月最低工资（切地区、本地表 / API 取数、最低工资变化时同步）；解锁 = 手动值不联动；重锁只冻结当前值，之后最低工资变化才同步
    - 三把锁的锁态保存在 `settings.json`（`wage_locked` / `ot_base_locked` / `fund_base_locked`）
- **参数模板**：保存通用参数（社保基数与各项比例、24 小时内工时、约定工作天数、备注）用于新建月份 / 换人时套用；**不保存**月最低工资、非全日制小时最低工资、加班费计算基数、公积金缴费基数
- **报表导出**：桌面版导出 `.xlsx`（月度报表 + 年度汇总），鸿蒙版导出 `.csv`（内容结构一致）；导出按钮在锁定月仍可用
- **本地离线与加密**：数据全部保存在本机；桌面端每月一个明文 JSON（POSIX 下 700 / 600 权限），只有 API 凭据加密（Windows DPAPI / Linux 国密 SM2+SM4+HMAC-SM3 / 鸿蒙 HUKS）；单实例保护防止两个窗口互相覆盖存档

## 下载与安装

普通用户可直接使用发布页的安装包（无需 Python 环境），见仓库 **Releases**：

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows | `AttendanceDesktop-Setup-<版本>.exe` | 安装程序，可覆盖安装 |
| Windows | `AttendanceDesktop-v<版本>-win64.zip` | 免安装，解压后运行 `AttendanceDesktop.exe` |
| Linux (deb) | `attendance-desktop_<版本>_amd64.deb` | Debian 系，`sudo apt install ./<包>`（需 x86_64 + glibc ≥ 2.38） |
| Linux (rpm) | `attendance-desktop-<版本>-1.x86_64.rpm` | rpm 系，`sudo dnf install ./<包>`（需 x86_64 + glibc ≥ 2.38；**不要只用 `rpm -ivh`**） |
| HarmonyOS PC | 需自行构建 HAP | 分发需华为开发者签名；构建见 [`harmony-app/README.md`](harmony-app/README.md) |

> `release/` 是本地构建产物目录，已被 `.gitignore` 忽略，不随仓库分发。
>
> Linux 安装包能装到哪些系统由构建机 glibc 决定：当前构建基线为 **glibc 2.38**，已验证 Deepin 25、openEuler 24.03+；麒麟 V10 / V10 SP1（2.23 / 2.31）、UOS 20（约 2.28）无法直接安装。自查命令：`getconf GNU_LIBC_VERSION && uname -m`。

## 从源码运行与测试

### Windows 桌面版

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe scripts\smoke_test.py      # 离屏冒烟测试
.\.venv\Scripts\python.exe scripts\check_all.py       # 统一检查（pyflakes / compileall / 冒烟 / 最低工资 / 鸿蒙单测）
```

`check_all.py` 加 `--skip-npm` 可跳过鸿蒙单测。

### Linux 桌面版

```bash
bash scripts/setup_linux.sh       # 建 venv + 装依赖 + 国密自证
.venv/bin/python main.py
QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/smoke_test.py
.venv/bin/python scripts/check_all.py
```

从源码运行时 PySide6 wheel 要求 Linux x86_64 + glibc ≥ 2.34；预编译 deb / rpm 的要求是 glibc ≥ 2.38（由构建机决定）。

### 鸿蒙版

```powershell
cd harmony-app
npm install
npm test          # 逻辑单测 + 与桌面版的数值对拍（对拍需本地生成 fixtures/baseline.json）
```

构建 / 安装 HAP 见 [`harmony-app/README.md`](harmony-app/README.md)。

### 环境变量

| 变量 | 用途 |
| --- | --- |
| `ATT_DATA_DIR` | 覆盖桌面版数据目录 |
| `ATT_ALLOW_MULTI=1` | 关闭单实例保护（调试用） |
| `ATT_PERMS=off` | 关闭 POSIX 权限收紧（排障用） |
| `ATT_CRYPTO=gm\|dpapi\|plain` | 强制指定桌面版 API 凭据加密后端（测试用） |

桌面版默认数据目录：Windows 为 `%LOCALAPPDATA%\工作考勤表\data`，其它平台为 `$XDG_DATA_HOME/工作考勤表/data`（未设置时回退 `~/.local/share/工作考勤表/data`）。鸿蒙版只保存在应用沙箱内的 Preferences。

## 核算口径（内置）

- **提供正常劳动天数** = 上班 + 婚假 + 丧假 + 产假 + 年假 + 法定节假日 + 其他视为提供正常劳动的天数
  - 注：出勤状态与「法定节假日 / 其他视为提供正常劳动」标记是两个独立字段；同一天既标记「上班」又勾选「法定节假日」时两处各计 1 天（该天计 2 天），属设计口径（报表需同时体现「这天是法定日」与「这天上班」两件事）
- **应发工资** = 计入最低工资标准的工资 + 按出勤津贴（标准 × 上班天数）+ 固定津贴 / 奖励 + 公司补贴 + 固定加班工资 + 三档加班工资
- **加班工资** = 工作日加班小时 × 时薪 × 1.5 + 休息日加班小时 × 时薪 × 2 + 法定节假日加班小时 × 时薪 × 3；加班时薪 = 加班费计算基数 ÷（21.75 × 8 = 174 小时），三档加班小时在薪酬页手工填写（不按考勤自动推算）
- **个人扣除** = 社保基数 × 个人社保比例 + 公积金基数 × 个人公积金比例 + 大病医疗补助 + 个人所得税
- **个税自动**：计税基数 = 应发 − 5000 − 个人社保 − 个人公积金，按月度预扣率表计算（不含专项附加扣除）
- **请假扣款**：日薪 = （应发 − 个人扣除）÷ 约定工作天数，时薪 = 日薪 ÷ 8；缺勤天数扣款 =（约定工作天数 − 提供正常劳动天数，仅正数）× 日薪，另加请假小时 × 时薪；约定工作天数 ≤ 0 时不计算请假扣款
- **实发** = 应发 − 个人扣除 − 请假扣款
- **合规判定**：计入最低工资标准的工资与月最低工资比较；月工时 > 220h / 月加班 > 36h / 上班 > 26 天 / 单日加班 > 3h 分别判定；公司每小时成本与非全日制小时最低工资仅作参考比较
- 金额一律按 `Decimal` + `ROUND_HALF_UP` 保留 2 位小数；月计薪天数固定 21.75 天

> 提示：若「约定工作天数」大于实际「提供正常劳动天数」（例如约定 26 天但每周双休只上了 22 天），会按天数扣款——请按实际用工口径设置约定工作天数或标记出勤。

## 数据与隐私

- **完全本地离线**：月份数据、参数模板、设置都只保存在本机；软件不会主动上报任何数据。
- **桌面版存储**：
  - 每月一个 `YYYY-MM.json`（`MonthBook` 字段结构，明文）；`settings.json` 保存工作地、API 配置、相关单位（`units` / `units_locked`）、三把字段级锁、月份锁定状态等；`templates.json` 保存参数模板
  - 写入采用 `.tmp` → 备份 `.bak` → 原子替换；`settings.json` 解析失败会尝试从 `.bak` 恢复
  - 敏感字段 `_SENSITIVE_KEYS = ("api_key", "api_url")`（`api_url` 可能带 `?key=…`，一并加密）：
    Windows 使用 `Windows DPAPI（由当前用户账户托管密钥，无密钥文件）`；Linux / 非 Windows
    使用 `SM2(C1C3C2) + SM4-CBC + HMAC-SM3（私钥存 <数据目录>/keys/，权限 0600）`。
    令牌形态含 `dpapi:` / `gm1:` / 旧明文，加密失败会退明文（详见 `app/crypto.py`）
  - POSIX 下数据目录收紧到 `700`、文件 `600`（含启动时对已有文件补做收紧）
  - 注意：国密私钥与数据在同一数据目录时，只拷 `data/` 不拷 `keys/` 会导致凭据解不开；连同 `keys/` 一起拷走则加密失去保护意义。该加密主要防同机其他用户读取，不防整个目录被拷走
- **鸿蒙版存储**：应用沙箱 Preferences；账本 / 模板 / 单位 / 工作地 / 锁定状态明文 JSON，只有 API Key 存在 `api_config` 单键里并由 `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）` 加密；两端字段结构同构但存储方式不同，存档不能直接互换
- **最低工资表来源**：人社部《全国各省、自治区、直辖市最低工资标准情况》及各省调整通知；县区级差异按官方文件录入 `app/county_wages.py`，未列出的县区继承市档；维护脚本 `python scripts/update_minwage.py`

## 打包发行

### 一键入口

```powershell
# Windows：桌面版（exe + 安装程序 + 发行用 Setup/zip）
一键打包.bat

# HarmonyOS HAP（Windows）
一键打包.bat harmony
一键打包.bat harmony -Install
```

```bash
# Linux / macOS：桌面版
./一键打包.sh          # deb（默认）
./一键打包.sh rpm
./一键打包.sh all      # deb + rpm

# HarmonyOS HAP
./一键打包.sh harmony
```

### 打包脚本与检查

- `scripts/preflight.py`：版本号三处一致（`installer.iss` / `harmony-app/package.json` / `AppScope/app.json5`）、`git diff --check`、最低工资数据一致性；`--full` 追加 `check_all.py`
- `scripts/pack_all.py`：统一打包入口（`win` / `deb` / `rpm` / `all`，打包前自动跑 preflight；`--skip-preflight` 可跳过）
- `scripts/pack_windows.py`：PyInstaller + Inno Setup（产物含免安装目录、安装程序、`AttendanceDesktop-Setup-<版本>.exe`、`AttendanceDesktop-v<版本>-win64.zip`）
- `scripts/pack_deb.py` / `pack_rpm.py`：Linux 安装包构建（共用 PyInstaller 产物与裁剪逻辑；rpm 复用 deb 的函数）；产物附 `.sm3` 摘要；deb 的 `copyright` 由 `COPYRIGHT` 模板拼上 `scripts/deb_copyright_extra.txt`（依赖链各许可族的 `License:` 全文与按库 `Files:` 段）
- **依赖裁剪**（`AttendanceDesktop.spec` 的 `_QT_DROP_FILES` + `pack_deb.py::trim_bundle`）：
  只保留 Qt Core / Gui / Widgets / Network（Linux 另含平台插件依赖）、`qico` 图标插件与
  中文翻译；剔除 QML/Quick/PDF、GPL-3.0-only 的 Qt Virtual Keyboard、Windows 的
  OpenGL/Svg/`opengl32sw.dll` 及未用插件（见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) §1.1）
- `scripts/verify_deb.sh` / `verify_rpm.sh`：免 root 验证（解包、权限、离屏试运行、SM3 校验，并校验包内不含 Qt Virtual Keyboard）
- `scripts/update_minwage.py` / `scripts/sync_minwage.py` / `scripts/make_icon.py`：最低工资数据核对、同步鸿蒙表、生成多尺寸图标
- 打包前检查默认很快；完整检查用 `scripts/check_all.py` 或 `scripts/preflight.py --full`

> Linux 打包依赖本机 `dpkg-deb` / `rpmbuild`；PyInstaller 不能交叉编译，Windows 与 Linux 必须各自构建。
>
> rpm 请用 `dnf install` 安装（会处理 `Recommends` 中的 Qt 运行库与 `xcb-util-cursor`；后者仅在 openEuler EPOL 仓库，缺失时用 `sudo dnf --enablerepo=EPOL install xcb-util-cursor` 补装）。
>
> 依赖见 `requirements.txt`：`PySide6==6.11.2`、`openpyxl==3.1.5`、`gmssl==3.2.2`、`pyinstaller==6.22.3`。

## 项目结构

```
.
├── main.py                  桌面版入口（QApplication / 图标 / 单实例 / MonthStore）
├── app/
│   ├── model.py             MonthBook / PayItem / DayEntry / RelatedUnit 等数据模型
│   ├── calc.py              核算引擎 compute(book) -> Result（纯函数）
│   ├── storage.py           月度 JSON + settings + 模板 + 权限收紧
│   ├── crypto.py / gm.py    敏感字段加密（DPAPI / SM2+SM4+HMAC-SM3）与国密自证
│   ├── wages.py + wage_table.py / divisions.py / county_wages.py
│   │                        最低工资查询（省 / 市 / 县区）与内置数据表
│   ├── holidays.py          法定节假日 / 调休表 + 日型分类
│   ├── worker.py            后台网络任务；single_instance.py 单实例保护
│   ├── i18n.py              Qt 内置文案中文翻译
│   ├── main_window.py       主窗口（多继承页面 mixin）+ 锁定状态机
│   ├── pages_*.py           7 个页面：工作台 / 相关单位 / 考勤 / 薪酬 / 参数 / 报表 / 年度汇总
│   ├── widgets/             卡片框 / 金额条 / 加班卡 / 扣除卡 / 工资项列表
│   ├── ui.py / style.py / config.py / excel_style.py
│   └── icon.png / icon.ico
├── scripts/                 检查、冒烟、打包、验证、数据维护脚本
├── harmony-app/
│   ├── core/                鸿蒙纯 TS 逻辑层（模型 / 核算 / 表格 / API / CSV）
│   ├── tests/               Vitest 单测 + Python 数值对拍
│   ├── scripts/             数据导出、对拍基准、HAP 构建脚本
│   └── harmony/             DevEco Studio 工程（entry 源码在 src/main/ets/）
├── ARCHITECTURE.md          开发者架构说明
├── THIRD_PARTY_NOTICES.md   第三方组件许可声明与全文
├── LICENSE                  GPL-3.0-or-later 全文
├── AttendanceDesktop.spec   PyInstaller 配置
├── installer.iss            Inno Setup 配置
├── requirements.txt
├── 一键打包.bat / 一键打包.sh
```

## 免责声明

本软件为免费开源工具，仅用于工资核算的学习与参考，**不构成任何法律、税务或财务建议**。

- 内置的法定节假日 / 调休、最低工资标准等数据会随国家与地方政策变化，使用前请以官方最新发布为准
- 社保比例、公积金比例、个税税率、加班 / 请假规则等由使用者自行配置，本软件不代替任何政策判断
- 自动计算的金额与合规判定可能因口径、规则或数据更新存在误差；**用于正式发薪或对外出具数据前，请由财务 / 人事人员按现行法规人工复核**
- 因使用、误用或依赖本软件及其输出造成的任何直接或间接损失，作者与贡献者概不承担责任

## 许可证

Copyright (C) 2026-present 柯一鸣

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.

SPDX：`GPL-3.0-or-later`。许可全文见本仓库 [`LICENSE`](LICENSE)；引用 / 衍生产品请保留本版权与许可声明。

随包分发的第三方组件（PySide6 / Qt、shiboken6、openpyxl、et_xmlfile、gmssl、pycryptodomex、
Python 运行时、PyInstaller 引导器等）按各自许可授权，其中 Qt / PySide6 按 LGPL-3.0 使用；
组件清单、版权行与许可全文见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)，安装包 /
deb / rpm 中均附有该文件的副本。
