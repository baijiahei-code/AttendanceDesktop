<h1 align="center">工作考勤表（Attendance Desktop）</h1>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/baijiahei-code/AttendanceDesktop?label=License&style=flat" alt="License"></a>
</p>

一款完全离线的 **月度考勤 + 工资核算** 工具：**Windows / Linux / HarmonyOS PC 三端同一套核算口径**
（桌面版 Python + PySide6，鸿蒙版 ArkTS + ArkUI，源码在 [`harmony-app/`](harmony-app/README.md)）。
按月记录出勤与工资项，自动核算加班费、社保 / 公积金、请假扣款、应发 / 实发、
**最低工资与工时合规判定** —— 把每月「填表 + 算工资」从 Excel 公式里解放出来。

## 下载

普通用户可直接取打包好的安装包（**无需 Python 环境**）：见仓库 **Releases** 页面。

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| **Windows** | `AttendanceDesktop-Setup-<版本>.exe` | 安装程序，可覆盖安装旧版 |
| | `AttendanceDesktop-v<版本>-win64.zip` | 免安装，解压后双击 `AttendanceDesktop.exe` |
| **Linux** | `attendance-desktop_<版本>_amd64.deb` | Debian 系：`sudo dpkg -i …`（**要求 x86_64 + glibc ≥ 2.38**）|
| | `attendance-desktop-<版本>-1.x86_64.rpm` | rpm 系：`sudo dnf install ./…`（**别用 `rpm -ivh`**，见下文）|
| **HarmonyOS PC** | 暂无预编译 HAP | 分发需华为开发者证书签名，需自行构建；见 [`harmony-app/README.md`](harmony-app/README.md) 或直接执行 `一键打包.bat harmony` |

> 本仓库**不含**打包产物（`release/` 已被 `.gitignore` 忽略）；需要自行构建见下文「打包发行」。

## 特性

- 📅 **彩色月历**：逐日 9 种出勤状态，右键格子快捷改状态 / 标记
- 🌐 **节假日铺设**：「📋 铺本地表」用内置年表（不联网）、「🌐 API 一键铺」走自己在参数页配的 API；
  铺表**只覆盖周末 / 法定节假日 / 调休三类日期**，手填的请假不受影响；「法定节假日」标记整月重写
- 💰 **完整核算引擎**：加班（工作日 ×1.5 / 休息日 ×2 / 法定 ×3）、社保 / 公积金（基数 × 比例）、请假扣款、应发 / 实发自动串联
- 📊 **工资项管理**：类型 / 名称 / 金额可增删；按出勤津贴自动 × 上班天数；模板二级菜单快速添加
- 🏢 **相关单位**（独立页，**与月份无关**，全月共用一份，存在应用设置里）：内置 11 类各列一行
  （劳动合同签订 / 社保缴纳 / 公积金缴纳 / 工资发放 / 个税扣缴 / 实际用工 / 劳务派遣 / 外包 / 上级 / 集团 / 工资代发银行），
  可改类型、可增删、**同一类型可以有多家**；不在 11 类里的选「其他相关单位」，具体单位写在「单位名称」栏
- 🔍 **单位信息查证**：每行「🔍 去搜索」会把**统一社会信用代码**（没填则用单位名称）复制到剪贴板并打开
  国家企业信用信息公示系统 / 信用中国（菜单里可切换）；**工资代发银行**那行是「📋 复制」——一次复制银行名称 + 联行号 / 账号
- 🔐 **单位表自己的锁**：卡片标题栏的 🔒 锁定后名称 / 编号 / 增删全冻结，但「🔍 去搜索」仍可用；
  这把锁**会记住**，下次打开仍是锁上的（与顶部月份锁定无关）
- 🧮 **个税自动**：月度预扣率表（应发 − 5000 − 个人社保 − 公积金 计税）
- ✅ **合规判定**：月最低工资、月工时 ≤ 220h、单日加班 ≤ 3h、月加班 ≤ 36h、每小时雇佣成本
- 🔒 **月份锁定**：整月只读（UI 禁用 + 写入拦截双保险）；参数页另有「跟随月最低工资」的字段级锁（最低工资 / 加班费计算基数 / 公积金缴费基数）
- 📤 **报表导出**：桌面版导出 `.xlsx`（单月报表：汇总 + 明细分组 + 合规判定；年度汇总：12 个月一张表）；
  鸿蒙版导出 `.csv`（内容结构相同，Excel / WPS 双击即可打开）
- 📱 **鸿蒙版（HarmonyOS PC）**：与桌面版同一套核算口径（`harmony-app/tests/parity.test.ts` 做数值对拍，包含 54 个对拍用例）；
  ArkUI 界面（状态管理 V2）、Preferences 存储（账本明文、仅 API Key 用 HUKS 加密）、**CSV 导出**（内容结构与桌面版 xlsx 一致：标题 / 备注 / 汇总 / 各核算分组含合规判定；
  月份用 `‹ 上月` `下月 ›` + 左侧历史月份列表跳转）。其余差异见 [`harmony-app/README.md` → 与桌面版的差异](harmony-app/README.md#与桌面版的差异)
- 🎨 **统一 UI 框架**：5 种卡片变体（default / hero / stat / quick / row），QSS 一处切主题

## 环境要求

- **Python 3.10+**（开发 / 打包机，实测 3.14）
- **操作系统**：Windows 10+；Linux **x86_64 且 glibc ≥ 2.38**（预编译安装包 deb / rpm 的实测基线）
- **鸿蒙版**：**DevEco Studio 26.x**（含 HarmonyOS SDK）+ Node.js；仓库路径需为 **ASCII**
  （hvigor 不支持含中文的绝对路径）
- 打包需对应的工具链：Windows 装 **Inno Setup 6**；deb 需 Debian 系的 `dpkg-deb`；
  rpm 需 `rpmbuild`（Debian 系可 `sudo apt install -y rpm` 获取）

> ⚠️ **Linux 版系统要求（重要）**：预编译安装包（deb / rpm）要求 **x86_64 且 glibc ≥ 2.38** ——
> 已验证 Deepin 25（2.38）与 openEuler 24.03+（2.38）。**麒麟 V10（glibc 2.23）、麒麟 V10 SP1（2.31）、
> 统信 UOS 20（约 2.28）等既有信创版本无法直接安装**（原因与解法见下文「Linux / 信创（deb / rpm）」的
> glibc 基线）。安装前自查：`getconf GNU_LIBC_VERSION && uname -m`

> 敏感设置（API 凭据）的加密方式随平台而异，**三端说法统一为「算法（密钥托管位置，无密钥文件）」**：
> Windows `Windows DPAPI（由当前用户账户托管密钥，无密钥文件）`；
> 信创 / Linux `SM2(C1C3C2) + SM4-CBC + HMAC-SM3（私钥存 <数据目录>/keys/，权限 0600）`；
> 鸿蒙 `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）`
> （见 `app/crypto.py`、`app/gm.py`、鸿蒙 `model/Crypto.ets`）。

## 从源码运行

**Windows**：

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py          # 启动桌面应用
.\.venv\Scripts\python.exe scripts\smoke_test.py      # 离屏冒烟测试（QT_QPA_PLATFORM=offscreen）
.\.venv\Scripts\python.exe scripts\check_all.py      # 统一检查：静态检查 + 冒烟 + 最低工资数据 + 鸿蒙单测
```

> `--skip-npm` 可跳过鸿蒙单测。

**Linux（需 glibc ≥ 2.34 —— PySide6 6.11 的 wheel 标签，比预编译安装包的要求低）**：

```bash
bash scripts/setup_linux.sh       # 建 venv + 装依赖 + 跑国密自证
.venv/bin/python main.py
QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/smoke_test.py
.venv/bin/python scripts/check_all.py   # 统一检查（同上；依赖 npm 时先在 harmony-app 执行 npm install）
```

> Debian 系需先 `sudo apt install -y python3.12-venv`（venv 是独立包，缺了报
> `ensurepip is not available`）。另：`gmssl` 在国内镜像常缺，安装时请走默认
> PyPI 源（`scripts/setup_linux.sh` 已自动处理）。

**HarmonyOS（鸿蒙版）**：不依赖 Python，需 DevEco Studio 26.x。跑逻辑层测试不需要鸿蒙工具链：

```powershell
cd harmony-app
npm install
  npm test          # 鸿蒙端逻辑层用例（含与桌面版 Python 的数值对拍，对拍需本地生成基准）
```

构建 / 安装 HAP 见 [`harmony-app/README.md`](harmony-app/README.md)（或仓库根的 `一键打包.bat harmony`）。

桌面版数据默认保存在用户数据目录下（每月一个 JSON 文件）：Windows 为
`%LOCALAPPDATA%\工作考勤表\data\`，其它平台为 `$XDG_DATA_HOME/工作考勤表/data`；
可用环境变量 `ATT_DATA_DIR` 覆盖数据目录。导出的 Excel 默认落在系统「文档」目录。
鸿蒙版的数据只保存在应用沙箱内（Preferences；账本明文、仅 API Key 用 HUKS 加密），不写入外部目录；
导出 CSV 时由你在系统「另存为」对话框里选择保存位置。

### 只能开一个窗口

同一时间只允许运行一个实例：重复双击图标（或再次运行 `main.py`）**不会**再开一个窗口，
而是把已经在运行的窗口调到前台后立即退出。

原因是数据以「一月一个 JSON 文件」为单位整体读入内存、改动后自动保存 ——
两个窗口同时编辑同一个月时，后保存的一方会把先保存的改动覆盖掉。
调试时可用环境变量 `ATT_ALLOW_MULTI=1` 关闭这层保护（允许同时开多个窗口）。

### 敏感字段加密与密钥拷贝风险

- **Windows**：API 凭据由 **DPAPI** 加密 —— `Windows DPAPI（由当前用户账户托管密钥，无密钥文件）`，
  数据目录下**没有** `keys/`，不存在下述拷贝问题。
- **鸿蒙**：API 凭据由 **HUKS** 加密 —— `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）`，
  同样**没有密钥文件**；代价是密钥不随备份走，换机 / 云恢复后 Key 需重填（账本是明文，不受影响）。
- **信创 / Linux**：API 凭据用国密 **SM2 + SM4 + HMAC-SM3** 加密，SM2 私钥存于
  `<数据目录>/keys/sm2_private.hex`（POSIX 权限 `0600`）。拷贝数据时**两个方向都要注意**：

  1. **只拷 `data/` 不拷 `keys/`** → 换台机器后 `settings.json` 里的凭据解不开
     （文件与密文都在，但显示为不可用的原样字符串）；
  2. **`data/` 与 `keys/` 一起拷走** → 加密就**失去保护意义**了（拿到密钥即可解密）。

  也就是说，这里的国密加密防的是「**同机其他用户偷看**」—— 靠数据目录 `700`、
  私钥文件 `600` 的权限隔离；**不防「整个数据目录被拷走」**。若需要后者，
  必须把 `keys/` 移出数据目录（或改用系统密钥环托管）。

### 文件权限（POSIX / 信创）

信创 / Linux 下数据目录与数据文件会**自动收紧到 `700` / `600`**：桌面发行版默认
`umask 002` 会写出 `775`/`664`，那意味着**同机其他用户能直接读到考勤与工资数据**
（多用户机器或公用电脑上是真实泄露面）。启动时还会把已有文件补做一次收紧，
所以从旧版本升级也会自动修正。

Windows 无需处理：`%LOCALAPPDATA%` 的 ACL 本身按用户隔离。

排障时可用环境变量 `ATT_PERMS=off` 临时关闭这套收紧逻辑。

## 打包发行

### Windows（免安装版 + Inno 安装程序）

双击根目录 **`一键打包.bat`**，或运行 `python scripts/pack_all.py`（等价：`python scripts/pack_windows.py`），
会依次完成：**发布前检查（`scripts/preflight.py`，失败则中止）** → 清理旧产物 → PyInstaller（按 `AttendanceDesktop.spec`）→
Inno Setup → 把免安装版复制到 `release\AttendanceDesktop`，安装程序输出到 `release\`，最后启动 3 秒冒烟。

> 发布前检查默认只做快的几项：三处版本号一致（`installer.iss` / `harmony-app/package.json` /
> `harmony-app/harmony/AppScope/app.json5`）、`git diff --check`、最低工资数据一致性
> （`scripts/sync_minwage.py --check`）。确需跳过可在命令后追加 `--skip-preflight`（不推荐）；
> 要连同冒烟测试和鸿蒙单测一起跑，请手动执行 `scripts\check_all.py` 或 `scripts\preflight.py --full`。

等价手动命令：

```powershell
.\\.venv\Scripts\pyinstaller.exe --noconfirm --clean AttendanceDesktop.spec
# Inno Setup 6（按 installer.iss，输出到 release\）
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
# 复制免安装版
xcopy /E /I /H /Y dist\AttendanceDesktop release\AttendanceDesktop
```

> `release/`、`build/`、`dist/`、`build_deb/`、`build_rpm/`、`.venv/` 均被 `.gitignore` 忽略，不入库；
> 发行二进制建议以 **GitHub Releases 附件** 形式发布。

### Linux / 信创（deb / rpm）

```bash
bash scripts/setup_linux.sh       # 首次：建 venv + 装依赖 + 跑国密自证
./一键打包.sh                     # 打 deb（默认）
./一键打包.sh rpm                 # 打 rpm（需先装工具链：sudo apt install -y rpm）
./一键打包.sh all                 # 一次出齐 deb + rpm
```

也可直接调底层：`.venv/bin/python scripts/pack_deb.py`（deb）、`.venv/bin/python scripts/pack_rpm.py`
（rpm）；统一入口是 `scripts/pack_all.py`（`deb` / `rpm` / `all`）。

产物与安装（均附同名 `.sm3` 摘要文件）：

| 格式 | 产物 | 适用系统 | 安装 |
| --- | --- | --- | --- |
| deb | `release/attendance-desktop_<版本>_<架构>.deb` | Debian 系 Linux（如 Deepin 25） | `sudo apt install ./<包>` |
| rpm | `release/attendance-desktop-<版本>-<release>.<架构>.rpm` | rpm 系 Linux（如 openEuler 24.03+） | `sudo dnf install ./<包>` |

卸载：`sudo apt remove attendance-desktop` / `sudo dnf remove attendance-desktop`（均保留用户数据）。
版本号取自 `installer.iss` 的 `AppVersion`，架构自动探测（`amd64` → `x86_64` 等）。
安装内容：`/usr/lib/attendance-desktop/`（程序本体）、`/usr/bin/attendance-desktop`（启动器，
默认设 `QT_QPA_PLATFORM=xcb`）、`.desktop` 入口与 hicolor 图标。

离线验证（免 root、不污染系统）：`bash scripts/verify_deb.sh release/*.deb`、
`bash scripts/verify_rpm.sh release/*.rpm`（后者需 `rpm` + `cpio`）。

> ⚠️ **两点必须注意**
>
> 1. **装到哪些系统由构建机的 glibc 决定，与包格式无关** —— 当前构建基线 glibc 2.38，所以
>    麒麟 V10(2.23) / V10 SP1(2.31) / UOS 20(≈2.28) 等既有信创版本**装了也起不来**；系统对照表
>    与「降基线必须同时做两件事」见 `ARCHITECTURE.md` → **Linux 兼容性基线（glibc）**。
> 2. **rpm 请用 `dnf install`，别只用 `rpm -ivh`** —— 后者不处理 `Recommends`，会缺掉 Qt 运行库
>    与 `xcb-util-cursor`（该包只在 openEuler 的 **EPOL** 仓库）而启动失败；实测数据与补装
>    命令见 `ARCHITECTURE.md` → **Linux 包格式（deb / rpm）**。

> **两个入口，多平台分派**：
> - `一键打包.bat`（Windows）：默认 `scripts/pack_all.py` → `pack_windows.py`（便携目录 + Inno Setup 安装包）；
>   加 `harmony` 子命令转 `harmony-app/scripts/pack_hap.ps1`（鸿蒙 HAP）。
> - `一键打包.sh`（Linux / macOS）：默认 `scripts/pack_all.py` → `pack_deb.py`（`rpm` / `all` 亦然）；
>   加 `harmony` 子命令转 `harmony-app/scripts/pack_hap.sh`（鸿蒙 HAP）。
>
> deb 与 rpm **共用同一套 PyInstaller 产物与运行时裁剪逻辑**（`pack_rpm.py` 复用 `pack_deb.py` 的函数），
> 差别只在最后的包格式组装；PyInstaller 不能交叉编译，所以 Windows 与 Linux **必须各跑一次**。
> `all` 里两个包各跑一遍 PyInstaller（耗时约翻倍）；在 Windows 上误传 `deb` / `rpm` / `all`
> 会被直接拒绝（退出码 2，不会静默失败）。

依赖（`requirements.txt`）：

```
PySide6==6.11.2
openpyxl==3.1.5
gmssl==3.2.2       # 国密算法（本体纯 Python；会带 pycryptodomex 这个 C 扩展）
pyinstaller==6.22.3
```

### HarmonyOS（HAP）

同一套入口，第二个参数选目标：

```powershell
一键打包.bat                    # 桌面版（Windows exe + 安装程序）
一键打包.bat harmony            # 鸿蒙版 HAP → release\AttendanceHarmony-v<版本>-<模式>[-unsigned].hap
一键打包.bat harmony -Install   # 打包 + 安装到已连接的模拟器/真机并启动
一键打包.bat harmony -Clean     # 先清构建缓存
```

macOS / Linux 用 `./一键打包.sh harmony`（参数：`--install` / `--check` / `--clean` / `--debug`）。

脚本会自动定位 DevEco Studio（`-DevEco` → `%DEVECO_STUDIO_HOME%` → 常见安装路径）、
同步 `core/` → `ets/core/`、编译（release，失败自动退回 debug），并优先收集签名版 HAP。
未配签名时产物带 `-unsigned` 后缀（只能装到开了调试授权的设备）。

> **仓库里不含任何证书，可自行签名**（免费，需华为账号）：在 DevEco 里勾选
> `File → Project Structure → Signing Configs → Automatically generate signature` 后重新打包即可。
> 自动签名只对**自己连接过 / 在 AGC 注册过的设备**有效（上限 100 台）；要给别人装必须用
> 发布签名 + AGC 邀请测试或上架。完整步骤（含 bundleName 改名、有效期、常见报错）见
> [`harmony-app/README.md` → 签名与分发](harmony-app/README.md#签名与分发自己签名)。

> ⚠ HAP **不能在鸿蒙 PC 上编译**（设备上无 DevEco SDK / hvigor），必须在 Windows 或 macOS 上构建，
> 再用 `hdc install -r` 装到设备。

细节见 [`harmony-app/README.md`](harmony-app/README.md)。

## 项目结构

```
工作考勤表/
├── main.py                  应用入口（QApplication / 窗口图标 / MonthStore）
├── app/                     业务源码包
│   ├── model.py             数据类：MonthBook / PayItem / DayEntry ...
│   ├── calc.py              工资核算引擎（compute(book) -> Result）
│   ├── storage.py           月份存档 + Settings（敏感字段透明加解密）
│   ├── crypto.py            敏感字段加解密：DPAPI / 国密双后端 + 令牌格式
│   ├── gm.py                国密算法封装（SM2 / SM3 / SM4 + 自证清单）
│   ├── holidays.py          法定节假日 / 调休表（按年查）+ API 调用
│   ├── i18n.py              Qt 内置文案汉化（右键菜单 / 对话框按钮）
│   ├── wages.py             全国最低工资标准查询（省 / 市 / 县区三级 + API 回填）
│   ├── wage_table.py        省级 / 地级市最低工资档位表（纯数据）
│   ├── divisions.py         省 → 市 → 县区名录（项目自行整理）
│   ├── county_wages.py      县区级差异表（只记录与市档不同的县区，其余继承市档）
│   ├── worker.py            后台任务（网络请求不阻塞界面）
│   ├── single_instance.py   单实例保护（QLocalServer 本地 IPC；第二次启动只唤醒已有窗口）
│   ├── excel_style.py       Excel 导出统一样式（openpyxl）
│   ├── style.py             Qt 样式表（QSS）
│   ├── config.py            应用级常量（文案 / tooltip / 参数名）
│   ├── ui.py                通用 widget 工具（NumberSpin、PAGES 表等）
│   ├── main_window.py       主窗口（多继承各页面 mixin）
│   ├── pages_overview.py    「工作台」mixin
│   ├── pages_units.py       「相关单位」mixin
│   ├── pages_calendar.py    「考勤」mixin
│   ├── pages_salary.py      「薪酬构成」mixin
│   ├── pages_params.py      「参数」mixin
│   ├── pages_report.py      「报表」mixin
│   ├── pages_annual.py      「年度汇总」mixin
│   └── widgets/             卡片 / 金额条 / 加班卡 / 扣除卡 / 工资项列表
├── AttendanceDesktop.spec   PyInstaller 打包描述
├── installer.iss            Inno Setup 安装脚本
├── requirements.txt         Python 依赖
├── 一键打包.bat              一键打包（Windows 壳：默认桌面版；`harmony` 子命令打鸿蒙 HAP）
├── 一键打包.sh              一键打包（Linux/macOS 壳：默认 deb，可传 rpm / all；`harmony` 打鸿蒙 HAP）
├── scripts/                 构建与测试脚本（不参与运行时打包）
│   ├── pack_all.py          统一打包入口（按平台 / 格式分派：win / deb / rpm / all；打包前自动 preflight）
│   ├── preflight.py         发布前检查（版本号 / git diff --check / 最低工资数据；--full 含全量检查）
│   ├── check_all.py         统一检查（pyflakes / compileall / 冒烟 / 最低工资 / 鸿蒙单测）
│   ├── sync_minwage.py      最低工资数据校验 + 导出鸿蒙表 + 同步 core → ets/core（--check 只校验）
│   ├── pack_windows.py      Windows 构建实现（PyInstaller + Inno Setup）
│   ├── pack_deb.py          Debian 系 deb 构建实现
│   ├── pack_rpm.py          rpm 系 rpm 构建实现（复用 pack_deb 的产物与裁剪逻辑）
│   ├── setup_linux.sh       Linux 环境准备（venv + 依赖 + 国密自证 + 工具链自检）
│   ├── verify_deb.sh        deb 免 root 验证（内容 / 权限 / 解包试运行）
│   ├── verify_rpm.sh        rpm 免 root 验证（同上，解包用 rpm2cpio | cpio）
│   ├── make_icon.py         app/icon.png → 多尺寸 app/icon.ico（12 帧，面积平均缩放）
│   ├── update_minwage.py    抓人社部最新一期最低工资表并与内置表比对
│   └── smoke_test.py        离屏冒烟测试（60+ 组回归断言）
├── harmony-app/             **鸿蒙版**（HarmonyOS / ArkTS，与桌面版同一套核算口径）
│   ├── core/                纯 TS 逻辑层（模型 / 核算 / 节假日 / 最低工资表 / 单位 / API / CSV）
│   ├── tests/               Vitest 单测 + 与桌面版 Python 的数值对拍（147 例，对拍需本地生成基准）
│   ├── scripts/             对拍导出、数据表导出、HAP 构建脚本
│   └── harmony/             DevEco Studio 工程（2in1 / target API 26，兼容 API 24）
├── ARCHITECTURE.md          架构说明（开发者视角）
├── THIRD_PARTY_NOTICES.md   第三方组件许可与全文（Qt / PySide6、openpyxl 等）
└── LICENSE                  GNU GPL v3.0 or later
```

> 鸿蒙版是同一款软件的 HarmonyOS PC 端实现，详见 [`harmony-app/README.md`](harmony-app/README.md)。
> 两端的核算逻辑、最低工资表、节假日表、报表口径一致（`harmony-app/tests/parity.test.ts` 做数值对拍）。

## 核算口径（内置）

- **提供正常劳动天数** = 上班 + 婚假 + 丧假 + 产假 + 年假 + 法定节假日 + 其他视为提供正常劳动的天数
- **应发（总工资）** = 计入最低工资标准的工资 + 津贴（按上班天数 × 标准）+ 固定津贴 / 奖励 + 加班工资 + 公司补贴
- **加班小时工资** = 加班费计算基数 ÷ 174（月计薪天数 21.75 × 8）；工作日 ×1.5 / 休息日 ×2 / 法定 ×3
  （三档加班小时在薪酬页手工填写，不按考勤自动推算）
- **个人扣除** = 社保基数 × 个人比例 + 公积金基数 × 个人比例 + 大病医疗 + 个税
- **请假扣款**：日薪 = （应发 − 个人扣除）÷ 约定工作天数，时薪 = 日薪 ÷ 8
  （8 为法定标准工作日，与加班时薪基数 174 = 21.75 × 8 同口径）；
  另有「约定工作天数 − 提供正常劳动天数」的天数扣款。约定工作天数为 0 时不计请假扣款
- **合规判定**：计入最低工资标准的工资与月最低工资比较；月工时 > 220h / 单日加班 > 3h / 月加班 > 36h / 上班 > 26 天 等违法项提示

> 提示：若「约定工作天数」大于实际「提供正常劳动天数」（例如约定 26 天但每周双休只上了 22 天），
> 会按天扣款——请按实际用工口径设置「约定工作天数」或标记出勤。

## 数据 / 隐私

- 完全本地离线：月份数据、参数模板、设置均只保存在本机（信创 / Linux 下数据目录与文件会自动收紧到 `700` / `600`，见上文）；
- 桌面版存每月一个 JSON（**明文**，靠文件权限 0600 保护；只有 API 凭据用 DPAPI / 国密加密）；
  鸿蒙版存应用沙箱内的 Preferences：账本 / 模板 / 单位 / 工作地为明文（沙箱隔离），**仅 API Key**（存在 `api_config` 单键里）由 HUKS 加密 —— `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）`；
  ⚠ 两端字段结构同构（`MonthBook.to_dict()`），但**存储格式不同，存档不能直接互换**；
- 内置**全国官方最低工资表**（省 / 市 / 县区三级，341 个地级 + 2866 个县区；数据截至 **2026 年 12 月 1 日**，来源：人社部《全国各省、自治区、直辖市最低工资标准情况》+ 各省人社厅调整通知；县区级以差异表按官方文件录入与市档不同的县区（含省级通知单列的风景区/管理区/实验区/特区/新区），其余县区继承所属市标准）；
  维护/核对用 `python scripts/update_minwage.py`（自动抓人社部最新一期并比对内置表，详见 ARCHITECTURE.md）；
- 可选：配置自有「节假日 / 最低工资」API 地址（**无内置默认 API**，模型名也要自己填；不填就不会发请求），点击「🌐 联网查询 / 🌐 API 一键铺」时才联网拉取（凭据加密落盘，见上文平台与加密说明）；
- 软件不会主动上报任何数据。

## 免责声明

本软件为**免费开源工具**，仅用于工资核算的学习与参考，**不构成任何法律、税务或财务建议**。

- 内置的法定节假日 / 调休、最低工资标准等数据会随国家与地方政策变化，使用前请以官方最新发布为准；
- 社保比例、公积金比例、个税税率、加班 / 请假规则等由使用者自行配置，本软件不代替任何政策判断；
- 自动计算出的金额（应发、扣除、实发、合规判定等）可能因口径、规则或数据更新存在误差；
- **若用于正式发薪或对外出具数据，请务必由财务 / 人事人员按现行法规人工复核后再使用。**

因使用、误用或依赖本软件及其输出而造成的任何直接或间接损失，作者与贡献者概不承担责任；使用即视为同意以上条款。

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

SPDX：`GPL-3.0-or-later`。许可全文见本仓库 [`LICENSE`](LICENSE)；
引用 / 衍生产品请保留本版权与许可声明。

随包分发的第三方组件（PySide6 / Qt、shiboken6、openpyxl、gmssl、pycryptodomex、Python 运行时、
PyInstaller 引导器）按各自许可授权——Qt / PySide6 按 **LGPL-3.0** 使用（可替换、可重新链接）。
组件清单、版权行与许可全文见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)，
安装包 / deb / rpm 中均附有该文件的副本。
