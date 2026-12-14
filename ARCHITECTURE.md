# 架构说明（`app/`）

本文件描述代码层面的设计：模块职责、关键数据流、扩展点。
配合 [`README.md`](README.md) 使用 —— README 是用户视角，本文是开发者视角。

> 目录说明：源码已在仓库根目录，入口为根目录的 `main.py`，业务代码都在 `app/` 包内。
>
> 仓库同时包含 **鸿蒙版**（HarmonyOS PC）源码，在 [`harmony-app/`](harmony-app/README.md)：
> `harmony-app/core/*.ts` 是与 `app/calc.py` 等价的纯 TS 实现（同一套核算口径，含 54 个用例的数值对拍），
> `harmony-app/harmony/entry/src/main/ets/` 是 ArkTS/ArkUI 界面层。
> 两端**各自独立实现**，不共享代码文件，只共享「口径」与「数据表」。

---

## 模块总览

```
main.py                    # 应用入口（仓库根：创建 QApplication / MonthStore / MainWindow）
app/
├── __init__.py              # 仅一行包说明（实际导入都在各模块显式写）
├── model.py                 # 数据类：MonthBook, PayItem, RelatedUnit, DayEntry, ...
├── calc.py                  # 工资核算引擎（compute(book) -> Result）
├── storage.py               # 月份存档 + Settings（读取缓存 + 文件权限收紧）
├── crypto.py                # 敏感字段加解密：DPAPI / 国密双后端 + 令牌格式
├── gm.py                    # 国密算法封装（SM2/SM3/SM4/KDF/HMAC-SM3）+ 自证清单
├── holidays.py              # 法定节假日 / 调休表（按年查，本地表与 API 两个独立入口）
├── i18n.py                  # Qt 内置文案汉化（右键菜单 / 对话框标准按钮；启动时装一次）
├── wages.py                 # 最低工资查询（省/市/县区三级；本地表与 API 两个独立入口）
├── wage_table.py            # 省级/地级市最低工资档位表（纯数据：PROVINCES / PROVINCE_TIERS）
├── divisions.py             # 省 → 市 → 县区名录（项目自行整理；公开行政区划名称）
├── county_wages.py          # 县区级差异表：只记录与市档不同的县区（同档合并；未列出继承市档）
├── worker.py                # 后台任务（QThreadPool）：网络请求不阻塞界面
├── single_instance.py       # 单实例保护（QLocalServer/Socket）：第二次启动只唤醒已有窗口
├── excel_style.py           # Excel 导出的统一样式（HEADER_FILL/BODY_FONT/...）
├── style.py                 # Qt 样式表（QSS）
├── config.py                # 应用级常量（按钮文案、tooltip、参数名）
├── main_window.py          # 主窗口骨架：多继承各 pages_* mixin、月份切换、锁定状态机、状态栏
├── ui.py                    # 通用 widget 工具（NumberSpin、PAGES 表、锁按钮、
│                            #   字段级锁 / 只读横幅 / 忙碌按钮 / 导出默认路径等共享小件）
├── pages_*.py               # 每个工作区一个 mixin（被 MainWindow 多继承），共 7 个：
│                            #   overview / units / calendar / salary / params / report / annual
└── widgets/
    ├── card.py              # 统一卡片框架：5 种 variant + set_locked
    ├── salary_strip.py      # 顶部应发/到手/扣除金额条
    ├── overtime_card.py     # 加班工资卡片（三档 + 锁按钮）
    ├── deduction_card.py    # 个人扣除卡片
    ├── pay_item_list.py     # 工资项列表（容器）
    ├── pay_item_row.py      # 工资项单行
    └── pay_item_menu.py     # 添加工资项的分类目录弹窗
```

---

## 设计模式

### 1. Mixin-based 主窗口

`MainWindow` 由 7 个 mixin 组合：

```python
class MainWindow(OverviewPageMixin, UnitsPageMixin, CalendarPageMixin, SalaryPageMixin,
                 ParamsPageMixin, ReportPageMixin, AnnualPageMixin, QMainWindow):
```

每个 mixin 对应**一个工作区**，独占：

- 自己的 root widget（`overview_page` / `units_root` / `calendar_page` / `salary_root` / `params_root` / `report_page` / `annual_page`）
  ⚠️ 页面顺序即导航顺序，索引一律从 `ui.PAGE_INDEX[key]` 取（**不要写死数字**，插页会错位）
  ⚠️ 侧栏的**显示分组**由 `ui.NAV_GROUPS` 单独定义（不改页面索引）：第一组无标题，
  只放「相关单位」（单位档案性质的独立入口，不随月份走）；「功 能」组放其余 6 个页面。
  `_build_sidebar` 按分组渲染，但 `nav_btns` 仍按**页面索引顺序**填（`_show_page` 用 enumerate 反查选中项）。
- `_fill_xxx()` 构造 UI 一次性方法（在 `_go()` 时调用）
- `_render_xxx(r)` 数据更新（懒渲染：只在当前页 + 数据版本号变化时执行）
- 业务回调（`_on_pick_status` / `_on_salary_attr` 等）

> Mixin 之间通过 `MainWindow` 上的共享状态通信（`self._book`、`self._last_result`、
> `self._is_locked`、`self.store`）。

**为什么不用组合 / 多窗口？** 同一个 `book` 需要被 7 个页同时观察，组合式会引入 controller 层来转发事件，重复更高。

### 2. Widget 回调对称模式

页 → widget 的反向通信不靠 "页去枚举 widget tree"，而是：

- **正向（数据→UI）**：页 `set_add_callback(cb)` / `set_remove_callback(cb)` 注册自己
- **反向（UI→数据）**：widget 在内部触发回调，**同时**调用 `changed` 信号

例：删除一条工资项
```python
# pages_salary.py 注册
self.pay_items.set_remove_callback(self._on_pay_item_removed)

# pages_salary.py 实现
def _on_pay_item_removed(self, item):
    try: self._book.pay_items.remove(item)
    except ValueError: pass
```

### 3. 统一卡片框架（Card）

所有页面卡片通过 `widgets.Card` 构造，统一 5 种视觉变体：

- `default` → `QFrame#card`（参数卡、报表卡、合规卡、备注卡……）
- `hero`    → `QFrame#heroCard`（渐变背景大卡）
- `stat`    → `QFrame#statCard`（小统计块）
- `quick`   → `QFrame#quickCard`（快捷入口）
- `row`     → `QFrame#pirow`（工资项单行）

```python
from app.widgets import Card

card = Card("社保 / 公积金", hint="五险一金基数与比例...")
card.add_layout(box)          # 把字段 box 加入内容区
card.set_locked(True)         # 一键禁用卡片内所有交互控件
```

锁定语义统一收口到 `Card.set_locked()`，各 mixin 只需调用 `card.set_locked(locked)`。

### 4. 锁定只读状态机

`MainWindow._is_locked: bool` 是核心状态，由 `book.locked` 派生。

```
切换月份 (_go)
  └── _apply_lock_state(book.locked)        ← 锁定模式入口
      ├── UI 层：禁用 修改类 widget（page.set_locked_mode）
      │            └── 现在由 Card.set_locked() 统一处理卡片内部
      └── API 层：_changed / _flush_changed / _manual_save 入口早返回
              ↑ 锁定时就算用户绕过 UI 也写不进去（双保险）

切换锁定状态 (_toggle_lock_current_month)
  ├── 二次确认
  └── 写 book.locked + store.save + _apply_lock_state + _refresh_history
```

锁定后保留：切换月份 / 查看历史 / **导出 Excel**。

> 导出按钮用 `card.add_widget_untracked(pbtn)` 加入卡片，使其不被 `set_locked()` 禁用，满足"锁定仍可导出"。

**唯一的一类例外：只读动作**（不会被锁定禁用，各页在 `_set_xxx_locked` 里再 `setEnabled(True)`）：

- 报表页「导出 Excel」（`card.add_widget_untracked(pbtn)`）
- 相关单位页的「🔍 去搜索」（只查外部网站）与**页内自己的锁按钮**
  （不放开就再也解不开了）

**「相关单位」页不在 `_is_locked` 的管辖范围内** —— 它的数据是**全局**的
（与月份无关，存在 `settings.json` 的 `units`，见下）。可改性只由它自己那把锁
（`pages_units._units_lock_btn`，锁态持久化在 `settings.json` 的 `units_locked`，
**重启后保持**）控制：

- `_apply_lock_state` 的钩子里**没有** `_set_units_locked`（只 参数 / 考勤 / 薪酬 三页）；
- 所以整月锁定时本页照常可编辑，改动只写 `settings.json`、**不碰月度存档**
  （`_save_units` → `store.save_units`），底部状态栏会提示「单位表已保存」。
- 该页**根本没有月份操作条**（上月 / 月份 / 锁定 / 下月 / 删除本月）：页面归属由
  `ui.NO_MONTH_BAR_KEYS` 声明（与 `PAGES` / `NAV_GROUPS` 放一起），
  `MainWindow._sync_month_bar()` 在切页与切月时执行 —— 命中该表的页面
  **`layout.removeWidget(bar)` + `hide()`（真摘掉，不是 `setVisible(False)`）**，
  离开时再 `insertWidget(页面栈之前)` + `show()`；
  只读动作与锁按钮由 `pages_units._refresh_units_lock_ui()` 在锁定后重新 `setEnabled(True)`。

### 4.1 全局相关单位（与月份无关）

单位档案（劳动合同签订 / 社保缴纳 / 工资发放 …涉及的公司）**不按月存**：

```
settings.json  { "units": [ {"role": "contract", "name": "…", "code": "…"}, … ], … }
```

- 读写：`MonthStore.load_units()` / `save_units()`（读回来的对象可直接改，改完存回；
  写单位不会顶掉其它设置 —— 内部是「读设置 → 改 `units` 键 → 存回」）；
- **不读也不写月度存档**：`MonthBook` 里**已没有 `units` 字段**，老存档里残留的 `units` 键
  会被直接忽略（**没有自动迁移**，用户 2026-10-13 明确要求删掉）；
- 种子：全新安装（设置里**没有** `units` 键）时页面按 `model.default_units()`
  **内置类型各列一行**（名称 / 编号留空，**不含**「其他相关单位」）；`_units_list()`
  只把这份种子放在内存里，**首次修改才落盘**。设置里一旦有 `units` 键（哪怕只剩空表）
  就以存的那份为准 —— **删掉的行不会自己回来**（`_save_units` 每次改动都会写盘）；
- 页面：`pages_units._units_list()` 是内存里的那一份，行控件绑定其中的 `RelatedUnit`；
- **不参与参数模板**：`pages_params._collect_params()` 不再写 `units`，`_apply_template()`
  也不再调 `_apply_units_from_template`（该方法已删）—— 旧模板里残留的 `units` 键会被忽略
  （用户 2026-10-13：「这个和套用参数模板也无关」）；
- 行尾动作按钮（`_UnitRow.action_btn`）**按类型变**：普通单位是「🔍 去搜索」，
  **工资代发银行**（`model.UNIT_ROLE_BANK`）是「📋 复制」——
  `_on_unit_row_action()` 分流到 `_open_unit_search_menu()` / `_copy_unit_values()`——
  银行那行**一次复制两个值**（银行名称 + 联行号 / 账号，`"\n"` 连接，只填一个就只复制一个），
  `_refresh_unit_row_action()` 在**建行时**与**改类型时**各刷一次图标 / tooltip。
  两个动作都是**只读**的：锁定时仍可用（`_refresh_units_lock_ui` 会把按钮重新打开）；
- 查询辅助：没有了 —— `model.units_of()` / `first_unit_name()` 已删（前者随字段降级、
  后者随「一键同劳动合同签订单位」功能一起移除）；现在每家的名称 / 编号都只能手填。

### 5. 懒渲染 + 150ms 合并保存

`MainWindow` 维护：

- `self._current_page_idx: int`  ← 当前页（哪个 mixin 可见）
- `self._data_version: int`     ← 每次 calc 后 +1
- `self._rendered_versions: dict[int, int]` ← 每页"画到哪个版本号"

切换时：
```python
# 当前页需要重画 ↔ 当前页渲染版本 != 数据版本
```

写入入口：
```python
self._change_timer.start()   # 150ms 单触发
def _flush_changed():
    self._change_timer.stop()
    if self._is_locked: return
    r = calc.compute(self._book)
    self._render_all(r)        # 全页刷一遍（轻量）
    self.store.save(self._book)
```

> 150ms 合并：连续改 5 个字段只触发 1 次 compute + save，避免写盘抖动。

**状态栏提示的驻留期**：`_set_status(text, ok, background=False)` 会给刚设的提示
记一个「驻留截止时间」（成功 3s / 失败 6s，见 `STATUS_HOLD_MS*` 常量）。自动保存
触发的 `_set_status(..., background=True)` 在驻留期内**不覆盖**状态栏 —— 否则用户
刚看到“已按 XX 拉取最低工资”，150 ms 后就被“已保存 12:34:56”顶掉。
用户主动点「保存」时走 `_manual_save`，它会无视驻留期给出回执。

### 6. Excel 样式单一来源
`pages_annual.py` 和 `pages_report.py` 都从 `app/excel_style.py` 取样式常量：

```python
from .excel_style import HEADER_FILL, BODY_FONT, MONEY_FMT, ...
```

改色 / 改字体 → 改 `excel_style.py`，两处导出自动同步。

> 历史：原来 `pages_report.py` 与 `pages_annual.py` 各自维护一套 `_EXCEL_*` / `_XL_*`
> 样式常量，重构后合并到 `excel_style.py` 单一来源。

### 7. 单实例保护（`single_instance.py`）

**为什么必须有**：数据是「一个月一个 JSON」+ 全量内存副本 + 150ms 合并保存。
两个窗口同时打开同一个月时，各自持有独立副本，**后保存的一方会把先保存的覆盖掉**
（用户看到的是"改了没生效/数字跳回去"）。所以同一用户只允许一个窗口。

机制（Qt 自带本地 IPC，无第三方依赖、不写锁文件）：

| 角色 | 动作 |
|---|---|
| 第一个实例 | `InstanceServer.start()` → `QLocalServer.listen(<名字>)`，并**持有引用** |
| 后续实例 | `notify_existing()` 用 `QLocalSocket` 连上 → 发 `activate` → 等旧实例回 `ok` 心跳；收到则**自己退出**（退出码 0），超过 1 秒无应答则视为旧实例卡死，**直接启动新窗口** |
| 第一个实例收到连接 | 先回 `ok` 心跳，再回调 `main.py::_bring_to_front(win)`：清 `WindowMinimized` → `show/raise_/activateWindow` |

要点：

- 服务名 `AttendanceDesktop-instance-v1-<用户名>`：带版本号（将来改通信格式可直接换名，
  新旧版本互不干扰）+ 带用户名（同机不同用户互不抢占）。名字由 `server_name()` 单点定义。
- **`InstanceServer` 被回收 = 监听消失**，所以 `main.py` 里它以 `win` 为 parent 持有；
  测试里也必须存变量。
- **心跳超时自愈**：旧实例进程卡死、事件循环不处理 `newConnection` 时不会回 `ok`；
  新实例等待 `_ACK_TIMEOUT_MS`（1 秒）后返回 `False` 并照常创建窗口，不再出现
  「后台残留一个无窗口进程 → 之后双击 exe 全部静默退出」的假死。
- 「名字被占」分两种情况，`start(probe_existing=False)` 由 `main.py` 在已探测后调用：
  心跳正常 → 返回 `False` 让位；未应答（卡死 / 残留 socket）→ `removeServer()` 清理后重试，
  仍失败也照常启动（退化为可多开）。
- 建不起 IPC 通道**不算致命错**：打印一行提示后照常启动（退化为可多开），
  不让"保护机制"反而把程序卡在打不开。
- 逃生开关：环境变量 `ATT_ALLOW_MULTI=1` 直接关掉保护（对照/调试用）。
- ⚠ 平台差异：Windows 上 Qt 允许同名命名管道再 `listen` 成功（不报 `AddressInUse`），
  所以**不能**依赖"第二个实例 listen 一定失败"来保证唯一 —— 真正生效的是
  「先探后启」这个顺序（`main.py` 里 `notify_existing()` 在 `InstanceServer` 之前）。

---

## 跨平台与加密层

同一份代码要跑 Windows 与 Linux，平台差异集中在下列几处，其余模块不感知平台。

### 分层

```
pages_*.py / main_window.py    只调 store.load_settings() / save_settings()，不感知加密
        │
        ▼
storage.py                     存档与设置：定义「哪些字段敏感」(_SENSITIVE_KEYS)
        │                      并把数据目录/文件权限收紧到 700/600
        ▼
crypto.py                      令牌格式 + 后端分派 + SM2 密钥文件管理
        │
        ├── Windows  → DPAPI（CryptProtectData，密钥由系统账户托管，不落盘）
        └── 其他平台 → 国密（下层 gm.py）
                ▼
            gm.py              SM2 / SM3 / SM4 / SM3-KDF / HMAC-SM3（薄封装 gmssl）
```

### 令牌三形态（`settings.json` 里字段的值）

| 形态 | 含义 |
| --- | --- |
| `dpapi:<b64>` | Windows DPAPI 密文（历史数据，继续可解） |
| `gm1:<b64>.<b64>.<b64>.<b64>` | 国密混合加密：`ek . iv . ct . mac` |
| 无前缀 | 更早版本的明文 —— **原样返回**，永不改写 |

### `gm1` 的构造（Encrypt-then-MAC）

```
k_master = 16 随机字节                      # SM4 主密钥
k_enc    = SM3(k_master ‖ 0x01)[:16]        # 加密密钥
k_mac    = SM3(k_master ‖ 0x02)             # MAC 密钥
iv       = 16 随机字节
ct       = SM4-CBC-PKCS7(k_enc, iv, 明文)
mac      = HMAC-SM3(k_mac, iv ‖ ct)
ek       = SM2-公钥加密(k_master)            # 密文顺序 C1C3C2
```

- **为什么还要外层 HMAC**：`gmssl` 的 `CryptSM2.decrypt()` 算出完整性哈希却**不比较 C3**，
  而 SM4-CBC 自身也没有完整性保护 —— 于是机密性交给 SM4-CBC、完整性交给 HMAC-SM3。
- **为什么给随机数源打补丁**：`gmssl.func.random_hex` 用的是 `random.choice`（非密码学安全），
  而 `CryptSM2.encrypt()` 的随机数 k 正由它生成 → `gm.py` 在导入时把它换成 `os.urandom` 版本；
  SM2 签名也一律显式传入 `os.urandom`。
- **`CryptSM2(private_key, public_key, ...)` 的位置参数顺序与直觉相反**（私钥在前），
  因此代码里一律用关键字参数调用。

### 密钥与权限

- SM2 私钥：`<数据目录>/keys/sm2_private.hex`，`O_EXCL` 原子创建，权限 `0600`
- 密钥缓存**按密钥文件路径分桶**（`crypto._keypairs`）—— 同进程多个 `MonthStore` 互不干扰
- 数据目录 `700`、数据文件 `600`（`storage.secure_path()`；`ATT_PERMS=off` 可关闭）
- Windows 不走国密，因此**没有密钥文件**（DPAPI 的密钥由系统托管）

### 三端加密描述的统一句式

「关于」对话框里展示的加密描述（不含任何密钥材料）三端统一为「算法（密钥托管位置，无密钥文件）」：

| 平台 | 描述 | 密钥在哪 | 有密钥文件吗 |
| --- | --- | --- | --- |
| Windows | `Windows DPAPI（由当前用户账户托管密钥，无密钥文件）` | Windows 账户（CryptProtectData） | 无 |
| 信创 / Linux | `SM2(C1C3C2) + SM4-CBC + HMAC-SM3（私钥存 <数据目录>/keys/，权限 0600）` | `<数据目录>/keys/sm2_private.hex` | 有（随数据目录） |
| 鸿蒙 | `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）` | HUKS 系统密钥库（别名 `attendance_store_key`） | 无 |

⚠ 鸿蒙**不能**照搬 Windows 那句「无密钥文件」就完事：DPAPI 是密钥交给系统账户托管、
同账户同机器可解；HUKS 的密钥在系统密钥库内且**不可导出**，所以额外写了「不可导出」——
代价是换机 / 云恢复后 Key 解不开（需重填），账本因为是明文不受影响。
对应代码：桌面 `app/crypto.py::describe()`、`app/main_window.py::_crypto_summary()`；
鸿蒙 `pages/Index.ets::cryptoSummary()`。

### 平台分支清单（改动时注意）

| 位置 | 分支依据 | 说明 |
| --- | --- | --- |
| `crypto.dpapi_available()` | `sys.platform == "win32"` | 决定默认后端 |
| `crypto._dpapi_call()` | 同上 | **必须函数内延迟 import** `ctypes.wintypes` |
| `storage.default_data_dir()` | 同上 | `%LOCALAPPDATA%` vs `$XDG_DATA_HOME` |
| `storage.secure_path()` | `os.name == "posix"` | 权限收紧只在 POSIX 生效 |
| `main.py` 图标路径 | `sys._MEIPASS` | 开发 / PyInstaller 两种布局 |
| `scripts/pack_all.py` | `os.name` | 统一打包入口：按平台 / 格式分派（`win` / `deb` / `rpm` / `all`），平台不符直接拒绝（退出码 2） |
| `scripts/pack_windows.py` | `sys.platform` | Windows 用 Inno Setup |
| `scripts/pack_deb.py` / `pack_rpm.py` | `sys.platform` | Linux 分别用 `dpkg-deb` / `rpmbuild`；**两者共用同一套 PyInstaller 产物与裁剪逻辑**（`pack_rpm.py` 直接复用 `pack_deb.py` 的函数） |

### 国密自证（交付取证）

`python -m app.gm`（或 `gm.selftest()`）打印 10 项：SM3 两个 GB/T 32905 标准向量、
SM4 的 GB/T 32907 A.1 向量、SM3-KDF、HMAC-SM3、**与 OpenSSL 的 SM3/HMAC-SM3 逐字节对拍**、
SM2 往返与签名负向用例、私钥范围、随机数源加固 —— 需要“使用国密算法”的可复现证据时用它，
不靠口头声明。

### Linux 兼容性基线（glibc）

PyInstaller **不能交叉编译**，而且会把构建机的 `libpython`、`libstdc++`、GTK/GLib 等
动态库一并收进包内 —— 这些库的**符号版本**就是产物的安装下限。也就是说，一个 deb
「能装到哪些系统」由**构建机**决定，与项目代码无关。

实测（2026-09-20，构建机 Deepin 25 / glibc 2.38）：

| 项目 | 值 |
| --- | --- |
| 产物最高 GLIBC 符号 | `GLIBC_2.38`（24 个文件引用；另有 2.36×4、2.35×5、2.34×34） |
| 产物最高 GLIBCXX 符号 | `GLIBCXX_3.4.32` |
| `Architecture` | `amd64`（仅 x86_64） |

各系统基线对照（麒麟取自其官方源 `dists/<代号>/main/binary-amd64/Packages.gz` 里
`libc6` 的版本；Deepin / openEuler / Ubuntu 取自 DistroWatch）：

| 系统 | glibc | 能否安装本包 |
| --- | --- | --- |
| 银河麒麟 V10 | 2.23 | ❌ |
| 银河麒麟 4.0.2 SP3 | 2.23 | ❌ |
| 银河麒麟 V10 SP1 | 2.31 | ❌ |
| 统信 UOS 20 | ≈ 2.28（公开资料；源需授权，未实测） | ❌ |
| Ubuntu 20.04 / 22.04 | 2.31 / 2.35 | ❌ |
| Deepin 20.9 | 2.28 | ❌ |
| openEuler 24.03-SP3 / 25.09 | 2.38 | ✅ |
| Deepin 23.1 / 25.2 | 2.38 | ✅ |

**要覆盖旧基线，必须同时做两件事**（缺一不可）：

1. **在低 glibc 容器内构建**：`python:3.11-slim-bullseye`（glibc 2.31）、
   `python:3.11-slim-buster`（glibc 2.28）；
2. **把 PySide6 降到 ≤ 6.7** —— PySide6 6.11 的 wheel 标签是 `manylinux_2_34`，
   在 2.31 / 2.28 的容器里连 `pip install` 都过不去，只换构建环境是无效的：

   | 框架 | wheel 标签 | 最低 glibc |
   | --- | --- | --- |
   | PySide6 6.11.2（当前） | `manylinux_2_34` | 2.34 |
   | PySide6 6.7.0 / 6.5.0 | `manylinux_2_28` | 2.28 |
   | PyQt6 6.7.0 | `manylinux_2_28` | 2.28 |
   | PyQt5 5.15.11 | `manylinux_2_17` | 2.17 |

麒麟 V10 的 glibc 2.23 低于 Qt6 全家（≥ 2.28）的下限 —— 要支持它只能换 Qt5 技术栈。

目标机自查：`getconf GNU_LIBC_VERSION`、`ldd --version | head -1`、`uname -m`。

### Linux 包格式（deb / rpm）

同一份产物要投递到两类包管理体系，因此有两个**平级**的组装脚本。PyInstaller 构建与运行时
裁剪**只做一次**——`pack_rpm.py` 直接复用 `pack_deb.py` 里的函数（`trim_bundle` /
`normalize_perms` / `read_version` / `sm3_of` 等），避免两处逻辑漂移。

|  | deb（`pack_deb.py`） | rpm（`pack_rpm.py`） |
| --- | --- | --- |
| 组装方式 | 组装 `DEBIAN/` 目录树 | 组装安装后文件树 + 自动生成 `.spec` |
| 打包命令 | `dpkg-deb --build --root-owner-group` | `rpmbuild -bb --define "_topdir …"` |
| 架构字段 | `amd64` / `arm64`（`dpkg --print-architecture`） | `x86_64` / `aarch64`（`ARCH_MAP` 映射） |
| 依赖字段 | `Depends:` / `Recommends:`（Debian 包名） | `Requires:` / `Recommends:`（RPM 包名，**由 deb 侧清单自动映射**：`libc6`→`glibc`、`libgl1`→`mesa-libGL`、`libdbus-1-3`→`dbus-libs`、`libxcb-cursor0`→`xcb-util-cursor` …） |
| glibc 版本下限 | `Depends: libc6 (>= 构建机 glibc)` | `Requires: glibc >= 构建机 glibc` |
| 软依赖特例 | `Recommends:` 里的 xcb 组件与 CJK 字体 | `xcb-util-cursor` **只能写 `Recommends`** —— 它仅在 openEuler 的 EPOL 仓库，写成 `Requires` 会让未启用 EPOL 的机器**整包装不上**（该库是 Qt6 xcb 插件的硬需求，故 README 单独说明补装方式） |
| 许可文件 | `/usr/share/doc/<pkg>/copyright`（Debian 政策 §12.5，逐组件声明）+ `THIRD_PARTY_NOTICES.md` | `/usr/share/licenses/<pkg>/COPYING` + `THIRD_PARTY_NOTICES.md`（均 `%license`） |
| 变更记录 | `changelog.gz`（§12.7） | `.spec` 的 `%changelog` 段 |
| 入口 | `./一键打包.sh`（默认） | `./一键打包.sh rpm` |
| 一次出齐 | `./一键打包.sh all`（两者各跑一遍 PyInstaller，耗时翻倍） | |
| 工具链 | `dpkg-deb`（Debian 系自带） | `rpmbuild`（`sudo apt install -y rpm`） |

⚠ **rpm 必须 `AutoReqProv: no`**：PyInstaller 产物内含数十个自带 `.so`，若放任自动依赖探测，
它们会被全部登记成系统依赖，生成一长串目标机必然不满足的 `libX.so.1()(64bit)`，
安装时报「依赖不满足」。关掉后改为显式声明：`Requires` = glibc 版本下限 + 缺了必然起不来的
Qt 运行时库（`libxkbcommon-x11` / `mesa-libGL` / `mesa-libEGL` / `fontconfig` / `dbus-libs`），
可选组件与 `xcb-util-cursor` 放 `Recommends`。

📌 **版权年份自动覆盖**：deb 的 `usr/share/doc/<pkg>/copyright` 里的 `Copyright:` 由
`pack_deb.COPYRIGHT_START_YEAR`（首年 2026）与**构建当年**自动生成 —— 同年写 `2026`，
跨年写 `2026-2027`，发行新版本时不需要手工改（DEP-5 推荐这种 `YYYY[-YYYY]` 写法）。
版权声明是**逐组件**的：项目自身 GPL-3.0-or-later，Qt/PySide6 为 LGPL-3.0-only，
CPython 为 PSF-2.0（随包附 `LICENSE.Python.txt`），其余依赖按实际许可分组声明。

两种格式各有一个免 root 的验证脚本：`verify_deb.sh`（`dpkg-deb -I/-c/-x`）与
`verify_rpm.sh`（`rpm -qpi/-qpl/-qplv` + `rpm2cpio | cpio -idm`；⚠ 不用 `rpm2archive`，
它默认产出 `.tgz`、不保留安装路径树）。

#### rpm 的软依赖与 EPOL 仓库（实测）

Qt 6.5 起 `xcb` 平台插件需要 `libxcb-cursor.so.0`，它在 RPM 体系里叫 **`xcb-util-cursor`**，
且**只存在于 openEuler 的 EPOL 仓库**（`OS` / `everything` 里都没有）—— 这正是它只能写
`Recommends` 的原因：未启用 EPOL 的机器根本取不到它，写成 `Requires` 会让**整包装不上**。

| 安装命令 | 实测结果（openEuler 24.03-LTS） |
| --- | --- |
| `sudo dnf install ./xxx.rpm` | 退出码 0；连 EPOL 一起解析，**自动装入 28 个包**（含 `xcb-util-cursor`、`mesa-libGL/EGL`、`google-noto-sans-cjk-ttc-fonts`），开箱可用 |
| `sudo rpm -ivh xxx.rpm` | 退出码 0 但**不处理 `Recommends`** → 启动报 `ImportError: libGL.so.1: cannot open shared object file`（缺 `mesa-libGL`；缺 `libxcb-cursor` 同理） |

- openEuler 24.03-LTS **默认已启用** `EPOL` 与 `EPOL-update`（`dnf repolist --all` 实测）；
  若被禁用：`sudo dnf --enablerepo=EPOL install xcb-util-cursor`。
- 用 `rpm -ivh` 装完后手动补齐：
  `sudo dnf install mesa-libGL mesa-libEGL libxkbcommon-x11 fontconfig dbus-libs xcb-util-cursor`
- 中文字体对应 RPM 包名是 **`google-noto-sans-cjk-ttc-fonts`**（缺了界面中文会显示成方块；
  注意不是 `...-sans-cjk-fonts`，那个包在 openEuler 里不存在）。

**实测记录（openEuler 24.03-LTS 容器 / glibc 2.38 / x86_64）**：`rpm -ivh` 与 `dnf install`
退出码均为 0；`rpm -V` 完整性校验通过、共 **292 个文件**、属主 root:root；`rpm -e` 卸载无残留；
程序在 `offscreen` 与真实 **`xcb`** 后端下均能正常启动（后者用 Xvfb 虚拟显示验证，持续运行未崩溃）。
deb 侧在 **Deepin 25** 实测 `dpkg -i` 成功安装并可正常运行。

---

## 鸿蒙端（`harmony-app/`）

鸿蒙版是同一款软件的 HarmonyOS PC 实现，**不是**桌面代码的翻译器产物：它把「核算规则」重写为纯 TS，
再在其上搭 ArkUI 界面。两端的唯一契约是「同一份 `MonthBook` 结构 + 同一套公式」。

```
harmony-app/
├─ core/                    纯 TS 逻辑层（禁 any/unknown/索引签名/Function，同时满足 Node 与 ArkTS）
│   ├─ model.ts             MonthBook / PayItem / DayEntry / RelatedUnit（与 app/model.py 同构）
│   ├─ calc.ts              compute(book) -> Result（逐项对齐 app/calc.py）
│   ├─ config.ts            计算常量（OT 倍率 / 合规阈值）+ 界面色板
│   ├─ holidays.ts          法定节假日 / 调休（本地表 + 分类入口 classifyDay）
│   ├─ minwage.data.ts      全国最低工资表：341 地级 + 2866 县区（由 scripts/export_minwage.py
│   │                       从 app/wage_table.py / divisions.py / county_wages.py 经 wages 导出）
│   ├─ paycatalog.ts        工资项目录（由 scripts/export_paycatalog.py 从 app/model.py 导出）
│   ├─ units.ts             11 种相关单位类型
│   ├─ api.ts               OpenAI 兼容 API 的纯逻辑（端点拼接 / JSON 提取 / 合理性校验）
│   ├─ csv.ts               月度报表 / 年度汇总的 CSV 生成（桌面版是 xlsx，内容结构一致）
│   ├─ num.ts               与 Python 一致的取整 / 分组格式化（避免 0.01 差异）
│   └─ index.ts             统一出口（便于一次性 import）
├─ tests/                   vitest：93 个纯逻辑用例 + `parity.test.ts` 54 例与 Python 数值 对拍
├─ fixtures/baseline.json   对拍基准（由 scripts/dump_baseline.py 从 Python 版生成；含真实工资，**不入库**）
├─ scripts/
│   ├─ pack_hap.ps1         Windows 一键打包 HAP（找 DevEco → 构建 → 收产物 → 可选安装）
│   ├─ pack_hap.sh          POSIX 版（macOS / Git Bash；注意 hdc 不认 MSYS 路径，要用 cygpath）
│   ├─ build_hap.ps1        只构建（release 失败自动退 debug），pack_hap 调用它
│   ├─ sync_core.ps1        core/ → ets/core/ 的同步（纯 ASCII）
│   ├─ make_harmony_icon.py 用 `app/icon.png` 生成分层图标 + startIcon（勿手改 PNG）
│   └─ export_*/dump_*.py   数据表与基准导出（最低工资 / 工资项目录 / 种子月份 / 对拍基准）
└─ harmony/entry/src/main/ets/
    ├─ core/                上面 core/ 的**自动副本**（build_hap.ps1 / sync_core.ps1 同步，勿手改）
    ├─ model/Crypto.ets     HUKS AES-256-GCM（**只用于 API Key**；GCM 的 AEAD 必须用 HUKS_TAG_AE_TAG 单独传）
    ├─ model/Storage.ets    MonthStorage（月份明文 JSON）+ SettingsStorage（全局设置）
    ├─ model/BookCache.ets  内存月份缓存（LRU，上限 12 个月）
    ├─ model/Snap.ets       界面快照（每次变更整体重算，避免细粒度脏标记）
    ├─ model/ApiClient.ets  网络层（ArkTS http）
    ├─ model/Exporter.ets    CSV 落盘（DocumentViewPicker + 写完 stat 校验大小）
    ├─ pages/Index.ets      外壳（侧栏 / 顶栏 / 月份条）+ 状态与写操作（对应 main_window.py）
    ├─ pages/OverviewPage.ets  工作台（对应 pages_overview.py）
    ├─ pages/CalendarPage.ets  考勤日历（对应 pages_calendar.py）
    ├─ pages/ParamsPage.ets    参数页（对应 pages_params.py）
    ├─ pages/SalaryPage.ets    薪酬构成（对应 pages_salary.py）
    ├─ pages/AnnualPage.ets    年度汇总（对应 pages_annual.py）
    ├─ pages/ReportPage.ets    报表（对应 pages_report.py）
    ├─ pages/UnitsPage.ets     相关单位（对应 pages_units.py）
    ├─ pages/components.ets 复用组件（Chip / StripItem / StatCard / DayCell / 各类行）
    └─ pages/theme.ets      配色常量（BG_PAGE / C_TEXT / C_LINE …，改主题只改这一处）
```

### 存储与设置（鸿蒙）

| 存储 | 键 | 内容 | 加密 |
| --- | --- | --- | --- |
| `MonthStorage` | `YYYY-MM` | 整月的 `MonthBook.toDict()` JSON | 明文（应用沙箱） |
| `SettingsStorage` | `units` | 相关单位表（与月份无关） | 明文 |
| | `units_locked` | 单位表自己的锁（重启后保持） | 明文 |
| | `api_config` | API 配置单键 JSON：`{"u":地址,"m":模型,"k":令牌}` | 只有 `k` 是 **HUKS** AES-256-GCM，其余明文 |
| | `locked_months` | 已锁定月份（逗号分隔的 `YYYY-MM`） | 明文 |
| | `templates` | 参数模板（每行一个：名称\t参数 JSON） | 明文 |
| | `work_region` | 工作地：三行文本（省 / 市 / 县区；县区可空 = 全市） | 明文 |
| | `seed_imported` | 示例数据是否已导入（一次性） | 明文 |

✅ 与桌面版口径一致：只加密 API Key（桌面版是 `storage._SENSITIVE_KEYS`）。
账本 JSON 是明文、靠系统应用沙箱隔离。

⚠ 两个性能/一致性约定：
- 历史月份列表只用 `MonthStorage.listMonths()`（一次 `getAllSync` 取全部键）+ `locked_months`，
  **不逐月解析正文**；正文只在切月 / 年度汇总时读，并进 `BookCache`（LRU 12 个月）。
- API 配置三字段**一次原子写入**（`api_config` 单键）→ 不会出现「URL 写进去了、Key 没写进去」的半成品；
  读取失败原因留在 `SettingsStorage.lastError`，界面用 `⚠` 展示（`apiKeyError`）。

### 两端必须保持一致的地方

| 项 | 桌面版 | 鸿蒙版 |
| --- | --- | --- |
| 核算公式 | `app/calc.py` | `core/calc.ts`（`tests/parity.test.ts` 对拍） |
| 最低工资表 | `app/wage_table.py` + `app/divisions.py` + `app/county_wages.py`（经 `app/wages.py` 查询） | `core/minwage.data.ts`（脚本导出，勿手改） |
| 节假日 / 调休 | `app/holidays.py` | `core/holidays.ts` |
| 工资项目录 | `app/model.py` + `pay_item_menu` | `core/paycatalog.ts`（脚本导出） |
| 应用图标 | `app/icon.png` → `app/icon.ico`（`scripts/make_icon.py`） | 同一张 `app/icon.png` → `harmony-app/scripts/make_harmony_icon.py` 生成的 5 张 PNG |
| 存档结构 | `MonthBook.to_dict()` | `core/model.ts` 同名结构 |

> 「存档结构一致」只到**字段层面**：桌面版是每月独立的明文 JSON 文件（权限 0600），
> 鸿蒙版是 Preferences 键值库里的明文 JSON。**两端存档无法直接互换**，要迁移只能各自重新录入。

### 关键约束（踩过的坑）

- **`core/` 不能加装饰器**：`@ObservedV2/@Trace` 只存在于 ArkTS，加进去 Node 侧测试就跑不了。
- **`ets/core/` 是副本**：改逻辑只改 `core/*.ts`，构建脚本会覆盖；删文件也会同步删。
- **hvigor 不支持中文路径**：仓库必须放在 ASCII 路径下才能构建 HAP。
- **落盘要防抖 + 串行**：连续改动会并发多个 `saveMonth`，完成顺序不定时旧快照会覆盖新快照
  → 400ms 防抖 + 一次只有一个在途写（与桌面版同思路）。
- **业务提示要驻留**：铺设 / 锁定这类操作会顺带落盘，`persist()` 的「保存中… / 已保存」
  会把提示顶掉（实测只活几百毫秒）→ `setBusinessState()` + `statusHoldUntil` 驻留 4 秒。
- **铺表只覆盖三类日期 + 周末**：`applyHolidaySets()` 与桌面版 `_apply_holidays` 同口径，
  普通工作日的状态**不动**（否则手填的请假会被冲成「上班」）；「法定节假日」标记整月重写。
- **HAP 不能在鸿蒙 PC 上构建**：设备上没有 DevEco SDK / hvigor / node，必须在 Windows 或 macOS 上构建。
- **脚本编码**：`.ps1` / `.bat` 一律**纯 ASCII**（PS 5.1 把无 BOM UTF-8 当 ANSI）；`.sh` 必须 **LF**。
- **ArkUI V2 局部刷新只跟踪状态变量**：界面一律读 `@Local snap`（不直接读 `book`），
  改数据后 `book → refresh() → snap = Snap.from(book, selDay)`；`ForEach` key 必须包含所有
  影响显示的字段（含选中态），占位项要带索引，否则重复 key 会让节点直接消失。
- **`@Builder` 按值传参不会随状态刷新**：会变的值一律走 `@Param` 组件（见 `pages/components.ets`），
  `@Builder` 只用于不带变化参数的静态结构。
- **组件内部 `layoutWeight` 不参与父容器分配**：组件内部根节点用 `.width('100%')`，
  在调用处再 `.layoutWeight(1)`；否则父 `Row` 看不到权重。
- **`TextInput` 先写回 `@Local` 再改模型**：否则重绘会用旧值把用户输入顶掉。

---

## 数据流（一次"用户改了一项"）

```
用户拖拽 spin
   │
   ▼
spin.valueChanged  →  `_on_salary_attr(attr)`
                          │
                          ├── setattr(book, attr, value)
                          ├── _changed()         # 立即算 + 更新可见统计 + 启动 150ms 定时器
                          ▼
                     _flush_changed()
                          ├── r = calc.compute(book)         # pure function
                          ├── self._render_all(r)            # 增量更新可见页
                          ├── self.store.save(book)           # 写盘（带 .bak 备份）
                          └── 状态栏 "已保存 HH:MM:SS"
```

`calc.compute(book)` 是纯函数（除常量与 book 外无副作用），单测覆盖良好。

---

## 内置数据更新流程（最低工资 / 节假日）

目标：把「找数据 → 抄数字 → 检查地图」变成一条命令 + 一次人工确认。

### 最低工资

```bash
.venv\Scripts\python.exe scripts\update_minwage.py      # 自动抓最新一期（人社部 IP 镜像）
.venv\Scripts\python.exe scripts\update_minwage.py --list    # 只列出镜像上各期文章
.venv\Scripts\python.exe scripts\update_minwage.py --file saved.html   # 用本地保存的页面（离线/可复现）
```

- **数据源**：人社部《全国各省、自治区、直辖市最低工资标准情况（截至 YYYY-MM-01）》，
  每季度一期；`www.mohrss.gov.cn` 有 WAF，脚本走同一服务器的 **IP 镜像**
  `http://114.255.111.180/SYrlzyhshbzb/laodongguanxi_/fwyd/` 并自动选最新一期。
- **输出**：官方各档的月/时数值 + 与内置表的比对结果（**地级市与县区档都参与比对**）：
  `[错]` = 某市 / 某县区用的数值不在官方档位里（映射写错/过期，**必须修**）；
  `[缺]` = 官方表里没有该省（省名写法变了或解析失败）；
  `[注]` = 官方有但内置没用的低档（一般只适用部分县，属于正常）。
- **退出码**：只在出现 `[错]/[缺]` 时返回 1，适合放进发布前检查。
- 改完数字后照旧跑一遍脚本确认 0 处 `[错]`，再跑 `scripts/smoke_test.py`。
  县区档录入后，官方低档不会再被误报为「未使用」；反过来说，县区值写错也会报 `[错]`。
- **县区档**：地级市取「市区」所在档（`app/wage_table.py` 的 `PROVINCE_TIERS`）；与市档不同的
  县区（含省级通知单列的风景区 / 管理区 / 实验区 / 特区 / 新区）写到 `app/county_wages.py`
  的 `_COUNTY_TIERS`（相同档位的县区合并成一组），未列出的县区自动继承市档。改完运行
  `python scripts/sync_minwage.py`：校验源数据 → 重新生成 `harmony-app/core/minwage.data.ts`
  → 同步 `core/*.ts` 到鸿蒙工程 `ets/core/` → 再校验生成物与文档/测试里的数量
  （341 地级 + 2866 县区）。只检查不改文件用 `python scripts/sync_minwage.py --check`。
- **县区名录**：`app/divisions.py` 为本项目自行整理的省 / 市 / 县区名录（来源为民政部 /
  国家统计局公布的县级以上行政区划名称），剔除开发区 / 示范区 / 工业园区 / 高新区等
  非正式功能区，但保留省级最低工资通知单列的风景区 / 管理区 / 实验区 / 特区 / 新区等。

### 节假日

- 公告：gov.cn「国务院办公厅关于 YYYY 年部分节假日安排的通知」（惯例上年 11 月发布）。
- 内置表：`app/holidays.py` 的 `_YEAR_DATA`（`statutory` 法定日 / `ranges` 放假区间 / `makeup` 补班日），
  未公布的年份不要凭「预测」写进去；日历页的「📋 铺本地表」只认这张表。
- 核对方式：把公告里每个节日的“放假区间”和“X月X日上班”逐条对上 `ranges` / `makeup`，
  法定日按「元旦当夭、除夕+初一到初三、清明当天、5/1&5/2、端午当天、中秋当天、10/1~10/3」核。

---

## 关键不变量

- **写入拦截**：锁定月进入 UI 后，**所有** setattr(write_attr) 入口都会被主窗口或 widget 层拒掉
- **`r.counts.normal_labor_days`** 与左侧"提供正常劳动天数"spin 永远同步（参数页"一键填入"按钮会拉 calc 结果回填）
- **加班费计算基数**：用户锁定时，不再随最低工资变化联动（参数页三个锁按钮独立）
- **节假日**：日历页有「📋 铺本地表」（内置 `holidays.py`，不联网）与「🌐 API 一键铺」（只走 API，失败直接报错不回退）两个独立入口，最终状态可被 UI 改写
- **节假日日型判定只有一处**：`holidays.classify_day()`（优先级：法定 → 补班 → 放假），
  内置表（`day_kind`）与 API 铺设（`pages_calendar._apply_holidays`）都调它；
  要拿原始集合用公开的 `holidays.year_sets()`
- **铺表只覆盖「法定 / 放假调休 / 补班 + 普通周末」**：普通工作日的状态不动（保留手填的请假），
  「法定节假日」标记整月重写。桌面版 `_apply_holidays` 与鸿蒙版 `applyHolidaySets` 必须是同一口径
- **工作地是全局设置**，不在月度账本里：桌面存 `settings.json` 的 `province` / `region` / `county`，
  鸿蒙存 Preferences 的 `work_region`（三行文本）；首次安装默认「安徽 · 池州 · （全市）」
  （桌面 `pages_params` 的兜底）。不兼容旧版二级存档；城市/县区名无效时下拉自动回退首项，
  不影响账本数据打开。

---

## 常见修改场景

| 想做的事 | 去看 |
| --- | --- |
| 调整 Excel 颜色 / 字体 / 边框 | `app/excel_style.py` |
| 加一个工作区（例如"公积金台账"） | 新建 `pages_xxx.py` mixin + `main_window.py` 多继承 |
| 修改最低工资数据 | 先跑 `python scripts/update_minwage.py` 看官方最新一期与内置表的差异，再改 `app/wage_table.py` 的 `PROVINCE_TIERS`（每省一个档位列表，元素为 `(月, 时, (城市...))`）；改完运行 `python scripts/sync_minwage.py` 校验并同步鸿蒙表/核心副本 |
| 添加工资项类型 | `app/model.py:PayItem` + `app/model.py:PAYITEM_TYPES` + 各行 _refresh_chip |
| 改加密后端 / 令牌格式 | `app/crypto.py`（+ `app/gm.py` 算法层）；自证清单在 `gm.selftest()` |
| 改数据目录位置 / 权限 | `app/storage.py` 的 `default_data_dir()` / `secure_path()` |
| 改导出默认目录 | `app/ui.py:default_export_path()`（默认系统「文档」，回退 `~`） |
| 改打包入口 / 格式分派 | `scripts/pack_all.py`（唯一入口，打包前自动运行 `scripts/preflight.py`，失败中止；`--skip-preflight` 跳过）；薄壳：`一键打包.bat`（ASCII）/ `一键打包.sh`（LF，默认 deb） |
| 改检查流程 | `scripts/check_all.py`（统一检查）、`scripts/preflight.py`（发布前检查，`--full` 跑全量）、`scripts/sync_minwage.py`（最低工资校验/导出/同步） |
| 改 Windows 打包 | `scripts/pack_windows.py`（PyInstaller + Inno Setup） |
| 改 Linux 打包 / 验证 | `scripts/pack_deb.py`、`scripts/pack_rpm.py`（构建，后者复用前者）、`scripts/verify_deb.sh` / `verify_rpm.sh`（免 root 验证）、`scripts/setup_linux.sh`（环境） |
| 修改锁定行为 | `main_window._apply_lock_state` + `Card.set_locked()` |
| 改工资计算规则 | `app/calc.py`，单测在 `scripts/smoke_test.py` 的 `calc OK` / `calc leave-fold edge OK` 段 |
| 改鸿蒙端逻辑 | `harmony-app/core/*.ts`（纯 TS，改完 `npm test`；`npm run build` 不需要） |
| 改鸿蒙端界面 | `harmony-app/harmony/entry/src/main/ets/pages/`：外壳与全部状态在 `Index.ets`，七个页面各一个 `*Page.ets`（`@ComponentV2` + `@Param`/`@Event`），复用控件在 `components.ets`，配色在 `theme.ets` |
| 改完 `core/` 后 | 必须让 `ets/core/` 副本同步：`harmony-app/scripts/sync_core.ps1`（build_hap 会自动调用） |
| 改鸿蒙图标 | 换 `app/icon.png` → 跑 `harmony-app/scripts/make_harmony_icon.py`（生成 5 张 PNG，勿手改） |
| 改鸿蒙打包 / 安装 | `harmony-app/scripts/pack_hap.ps1` / `pack_hap.sh`；签名在 DevEco 的 Signing Configs 里配，脚本自动收集签名版 HAP |

---

## 设计权衡

| 选择 | 替代 | 选它的原因 |
| --- | --- | --- |
| Mixin（7 继承） | 单文件 / Page class 组合 | 单一 book 7 处观察，组合要写 controller，转发重复 |
| `book.locked` 顶层字段 | 单独的 `_locked_months.json` | 跟着月份存档走，无 lock 字段时默认 False 自然回退 |
| 加密分双后端：Windows 用 DPAPI、信创用国密 | 全平台统一用一种 | DPAPI 在 Windows 上是系统级、无需密钥文件；国密满足信创要求且不依赖外部服务 |
| 国密加密不交给系统密钥环（keyring） | 用 Secret Service 托管 | 那把“使用国密算法”这个需求本身消解了；且引入 dbus 依赖、无桌面会话时不可用 |
| 数据目录名保留中文「工作考勤表」 | 目录名用 ASCII | 与 Windows 版一致、用户一眼能认；需要 ASCII 时用 `ATT_DATA_DIR` 覆盖即可 |
| openpyxl 直接写 cell | 用 pandas | 单 sheet / 简单版式够用，pandas 增加 ~30MB 依赖 |
| 150ms 合并保存 | 实时保存 | 连续改 N 个字段只触发 1 次写盘与 1 次重算 |
| rpm 构建**复用** `pack_deb.py` 的函数 | 抽 `_pack_common.py` 三方共用 | deb 链路已实测跑通，抽公共模块要改动它、引入回归风险；`import` 复用则零改动 |
| rpm 关掉自动依赖探测（`AutoReqProv: no`） | 让 rpm 自动生成依赖 | 产物自带数十个 `.so`，自动生成的 Requires 目标机必然不满足 → 安装即报「依赖不满足」 |
| 鸿蒙导出 CSV 而不是 xlsx | 用 ArkTS 自己拼一个 minimal xlsx（zip + XML） | ArkTS 没有 openpyxl；CSV 的内容结构已与 xlsx 一致（标题 / 备注 / 汇总 6 项 / 各核算分组含合规判定），双击就能用 Excel 打开 |
| 鸿蒙只加密 API Key（与桌面版一致） | 整份数据都加密（HUKS） | HUKS 对称密钥不可导出、SDK 无 `backupKeyItem/restoreKeyItem`，而系统备份会带回 Preferences 却不带密钥 → 换机恢复后账本必然解不开。账本明文靠应用沙箱隔离，凭据丢了可重填。描述统一为 `HUKS AES-256-GCM（由系统密钥库托管密钥，不可导出，无密钥文件）` |

---

## 已修复的"采坑点"

1. **Python 内置 `round()` 是银行家舍入** + IEEE 754 浮点误差 → 0.105×4227 期望 443.84 显示 443.83。改用 `Decimal.quantize(..., ROUND_HALF_UP)`（`calc._round2`）
2. **删除工资项后又被加回来**：`pay_item_list._remove` 只移 UI row，没碰 book。引入 `set_remove_callback` 让页同步 `book.pay_items.remove(item)`
3. **复制工资项漏掉固定加班工资 / 大病医疗补助**：这两字段在 `MonthBook` 顶层、不在 `pay_items` 列表。`_on_copy_pay_items` 显式复制
4. **QFileDialog.getSaveFileName 是 C++ 绑定**，不能 monkey-patch（赋值会让进程 SIGTERM）。测试用底层 `_write_report_xlsx(path, r, b)`
5. **`ctypes.windll` / `ctypes.wintypes` 只在 Windows 存在**：早期 `storage.py` 在**模块顶层**就写
   `ctypes.windll.crypt32.CryptProtectData`，导致非 Windows 平台**导入即崩**（注释里声称的
   “退化为明文”其实永远执行不到）。已改为在 `crypto._dpapi_call()` 内**延迟 import** + 平台守卫
6. **权限默认过宽（POSIX）**：`os.makedirs()` / `open()` 不指定 mode 时受 umask 影响，桌面发行版
   （umask 002）会写出 `775`/`664` → 同机其他用户能直接读工资数据。已用 `storage.secure_path()`
   统一收紧（目录 700 / 文件 600），并在启动时补修历史文件
7. **`QStandardPaths` 返回正斜杠路径**：与 `os.path.join` 拼出的 Windows 路径会**混用分隔符**
   （`C:/…/Documents\名.xlsx`）→ 导出默认路径处用 `os.path.normpath` 归一化

### 全量代码审计（2026-10-07）

8. **`calc.company_hourly_cost` 除零**：分母是「提供正常劳动天数 × 每日工时」，却只判了天数 > 0 ——
   参数页把「24 小时内工时」填成 0 就直接 `ZeroDivisionError`，整个核算崩掉。改为对整个乘积判 > 0；
   同时参数页所有数字框统一 `minimum=0`（工时 / 基数 / 比例填负数没有意义）
9. **后台任务被取消后按钮永远卡住**：`worker.AsyncCall._dispatch_done/_failed` 只在「未取消」分支里
   调 `_finish()` → `cancel()` 之后 `on_finished` 永不执行（各页面「查询中…」按钮停在禁用态），
   `_ACTIVE` 还泄漏。改为 `try/finally` 保证 `_finish()` 必跑。**新契约**：`cancel()` 只拦
   结果类回调（`on_done` / `on_failed`），`on_finished` 照常执行
10. **「关于」对话框谎报国密**：`crypto.describe()` 只要后端不是 `plain` 就返回
    「SM2(C1C3C2) + SM4-CBC + HMAC-SM3」，而 Windows 实际走 DPAPI（无密钥文件、不涉及国密）。
    改为按后端给出真实描述；`key_ready` 在非 `gm` 后端恒为 True（不存在的密钥文件不再被当成“未就绪”）
11. **最低工资静默换成别的城市**：`wages.get(省, 市)` 在「指定了市但内置表里没有」时会返回该省**第一个**
    城市的数字 → 相当于把另一个地方的标准写进账本（还联动加班费计算基数 / 公积金基数），用户看不出来）。
    三级改造后同样适用：`get(省, 市, 县区)` 对未知县区也返回 `None`，不静默退回市档之外的任何城市。
    改为返回 `None`（调用方本来就判 `is not None`；顺带去掉这类误报的“与内置表不一致”提醒）
12. **节假日日型判定有两套优先级**：内置表走 `day_kind()`（法定→补班→放假），API 铺设写的是
    （补班→法定→放假）→ 同一天在两处会得到不同结论。抽出 `holidays.classify_day()`（关键字传参，
    防把 rest / makeup 写反）作为全项目唯一判定；`_year_sets` 提升为公开 `year_sets()`
    （`wages` 与 `pages_calendar` 都在用，顺手去掉两个 `# type: ignore`）
13. **添加工资项菜单每次弹出都泄漏一组子菜单**：子菜单的 parent 是本菜单，
    `clear()` 只删“直接属于本菜单”的 action，管不到它们。改为记在 `_subs` 里、rebuild 时
    `deleteLater()`；顺手删掉永远走不到的 `else: self.exec_()`（`exec_` 是弃用别名，走到就 AttributeError）
14. **工资项列宽三处打架**：数据行 `setFixedWidth(150)` 紧接着被 `setMinimumWidth(110)` /
    `setMaximumWidth(180)` 覆盖 → 与表头的固定值对不齐。改为只认 `PAYITEM_COL_WIDTHS["std"]`
15. **「滚到新行」静默失效**：`ensure_visible_row` 写死 `parent().parent()`，而真实层级是
    `pay_items → ResponsiveColumns → salary_root(滚动区)` → 永远找不到滚动区、什么都不做。
    改为沿父链往上找第一个 `ensureWidgetVisible`
16. **`config.py` 里 13 个“改了没效果”的死常量**（chip 字号 / 删除按钮配色 / 输入框边框 /
    列头颜色 / 空提示底色 …）＋ 几处与实现不符的过期注释。
    死常量已删，注释改成真话：QSS 用的是 `style.py` 里的独立字面量，加班倍率写死在 `calc.py`
17. **文档字符串描述不存在的成员**：加班卡片里那个并未保存成属性的“每档总额”、
    个人扣除卡片并未公开的“total”、刷新月小计的签名写多了一个参数、
    卡片框架 `add_layout` 那句“锁定要调用方自己管”（其实会递归）已全部改正

### 全量代码审计（2026-10-14）

18. **`settings.json` 不是原子写、坏了还静默当空**：月份存档走 `.tmp`+`os.replace`，
    设置文件却是直接截断覆写；`load_settings()` 解析失败时**静默返回 `{}`**，之后任意一次保存
    （改相关单位、单位表锁）都会以空字典为基底整文件覆写 → `api_url` / `api_key` / 省份**全被抹掉**。
    已改为：原子写 + 保留 `settings.json.bak` + 解析失败记 `last_error` 并从 `.bak` 恢复。
    顺带修掉「解密失败的令牌被再加密一层」的套娃（`crypto.unprotect` 失败会原样返回令牌，
    保存时若检测到它就以 `dpapi:` / `gm1:` 开头就跳过加密，不再污染）
19. **切月时「年度汇总」页不重建**：`_build_pages()` 里只有 overview/units/params/calendar/salary/report，
    年度页只在自己被 `_show_page` 时刷新 → **停留在年度页切月，表格一直显示上个月的陈旧数据**。
    `_go()` 末尾按当前页补一次 `_fill_annual()`
20. **锁定的月份里回来的联网结果仍会写内存**：`_on_wage_fetched`（最低工资）与 `_apply_holidays`
    （节假日铺设）只判了「月份是否切换」，没判 `_is_locked` → 结果写进账本但 `_changed()` 被拦下不落盘，
    表现为「界面显示新值、文件里没有」（切月回来就“消失”）。两个回调都补了锁定守卫；
    `_on_copy_pay_items`（直接写目标月文件）也补上 API 层的锁守卫，与其它写入入口同口径
21. **`QMenu` 泄漏**：「月份 ▾」弹层、历史月份右键菜单、日历格子右键、相关单位的「🔍」与「＋ 添加单位」
    都以常驻的窗口 / 列表为父对象且用完不销毁 → 每次点开都多一个 QMenu。改为
    `WA_DeleteOnClose`（弹层）或读完 `chosen.data()` 后 `deleteLater()`
22. **日历星期表头是幽灵控件**：`_render_calendar` 重绘时只 `takeAt(0)` 不删除 →
    每次重绘泄漏 7 个 QLabel（与 `_clear_layout` 注释里记的是同一个坑）。改为隐藏 + `deleteLater()`
23. **参数页两个手建的 spin 绕过了 `minimum=0`**（加班费计算基数 / 公积金缴费基数）：解锁字段后能填负数，
    负基数会让加班工资 / 公积金算成负数且没有任何提示（同页其它字段在工厂里就挡住了）。
    另：备注框原来用 `textChanged` 且套用模板**不回填** → 界面还是旧文字，用户再敲一个字符
    就把模板里的备注整段顶掉；`_apply_template` 的 `_loading` 也没有 `try/finally`
    （一旦中途抛异常，`_loading` 永久为 True → 之后所有保存静默失效）
24. **「删除本月」会被自己写回来**：`store.delete()` 之后 `_go()` 开头「有未保存改动就先落盘」
    会把刚删掉的月份文件重新写回去（表现为删不掉）。删除前先 `_change_timer.stop()` + 清 `_dirty`。
    另：`_focus_new_row` 丢掉了 `insert_requested_at` 携带的下标、固定滚 `rows[-1]` →
    按类型分组插入时会滚到无关的行
25. **工作台把合规判定重算了一遍**（`r.wage_components_total >= b.min_wage`）—— `calc` 早已把
    `min_wage_ok` 作为唯一真相；同一张卡的第二项却用的是布尔。已改为读 `r.min_wage_ok`。
    顺手删掉永远不成立的 `company_hourly_cost is None` 分支（它的兜底还是个**空标签**）——
    分母为 0 时明确显示「待录入考勤 / 工时后显示」
26. **同一份数字 / 颜色 / 格式在多处手写**：合规色 3 处 → `config.OK_COLOR` / `BAD_COLOR`
    （`excel_style` 从它派生）；金额格式 `¥ {x:,.2f}` 5 处 → `config.MONEY_FMT`；
    「时薪 = 基数 ÷ (21.75 × 8 = 174)」→ `calc.overtime_hourly_tip()`（数字取自 `PAYABLE_DAYS`）；
    `OVERTIME_RATE` 里没人读的“倍率”字段删掉（倍率的唯一出处是 `OT_RATE_*`）；
    表头与数据行的左右内边距 → `config.PAYITEM_ROW_PAD_X`
27. **手改过的存档会把程序带崩 / 误判**：`from_dict` 只对 float 字段做了安全解析 ——
    `year` / `month` 是字符串时 `MonthStore.save` 的 `f"{year:04d}"` 直接 ValueError，
    `locked` 是字符串 `"false"` 时 `bool("false")` 为真 → **整月被误判成只读**。
    改为按声明类型分别走 `_safe_float` / `_safe_int` / `_safe_bool`（`model._typed_fields()`）
28. **死代码 / 只写不读的状态**：`_pi_delete` / `_pi_rename` / `_pi_amount` / `_pi_chtype` 四个空回调、
    `_overview_cards`、`_about_btn`、`params_page`、`_ot_base_lock_btn_salary`、`_annual_table`、
    `_stat_card(hero=)` 死参数、`wages.py` 广东档位被赋值两次的前一组（后者立即覆盖前者）
    已清理；`Card.variant` / `OvertimeCardWidget.total` / `PayItemRow.set_amount` 这类
    **文档化的公开访问器**予以保留（无调用者但属 API 面，删了会动到外部脚本）
29. **节假日「重铺」只增不减**：`_apply_holidays` 的 `new_mark` 从 `d.mark` 起算、只有法定日分支
    改成 1 → 被错误数据（旧版 API 实测把 **2025 春节当成 2026 的**）标过 `mark=1` 的天，
    之后拿**正确**数据重铺也洗不掉，`calc` 的「法定节假日」天数与报表会一直错。
    改为**覆盖**：状态的覆盖范围是「法定 / 放假调休 / 补班 + 普通周末」，
    **「法定节假日」标记整月重写**（只有法定日为 1，其余一律清 0）；范围之外的日期状态不动。
    两个按钮的 tooltip 同步说明「覆盖」
30. **重数据页没有异常兜底**：`_annual_rows` / `_fill_annual`（年度汇总）与 `_render_report`（报表）
    都跑在信号槽里，异常抛出去只会打印 traceback 并留下**半张没画完的页面**。现在是两层兜底：
    `_annual_rows` **每个月单独 try**（坏月按「—」显示 + 页内一行提醒是哪几个月），
    整页失败则由 `MainWindow._render_page_error()` 清空该页并放一行可读提示（其余页面照常）
31. **报表页双层滚动区**：`report_page` 已被 `_init_page_widgets` 的 `_scroll_for()` 包了一层
    `QScrollArea`，`_fill_report` 里又套了一层（外层永远不滚、只有内层滚）。
    内层已删，内容直接放在页面布局里（`report_root` / `report_lay` 现在就是页面本身）

### 鸿蒙端（2026-11-08）

32. **工作地选了却不保存**：`pickProvince` / `pickRegion` 只改界面变量（`@Local fProvince/fRegion`），
    从未写盘 —— 重启就回到「请选择省份」。桌面版本来就存在 `settings.json` 的 `province` / `region`。
    改为写入 `SettingsStorage` 的 `work_region`（三级改造后为三行文本：省 / 市 / 县区）并在启动时读回；
    首次安装默认「安徽 · 池州」（与桌面 `pages_params` 的兜底一致，只影响显示、不改账本）
33. **「铺本地表」把整月都改成上班 / 休息**：`fillOfficial` 对**每一天**都赋状态，
    用户手填的请假（事假 / 病假…）被冲成「上班」。桌面版只在「法定 / 放假调休 / 补班 + 周末」范围内覆盖。
    抽出 `applyHolidaySets()` 与桌面同口径，并补上「影响 N 天」提示与「与内置官方表不一致」警告
34. **铺设结果一闪而过**：铺完要落盘，`persist()` 的「保存中… / 已保存」立刻把业务提示顶掉
    （桌面版用 `STATUS_HOLD_MS` 解决过同一问题）。加 `statusHoldUntil` + `setBusinessState()`，
    业务提示驻留 4 秒，期间不显示保存状态
35. **API 一键铺拿到空数据会清空整月标记**：`fillOfficialByApi` 没判三组集合是否全空 ——
    模型偶尔返回空数组时会把整月 `mark` 清 0。改为全空时报「未返回任何日期（本月未改动）」并直接返回
36. **应用图标是 DevEco 模板默认图**：新建工程自带蓝色方块，与 `app/icon.png` 无关（桌面名还显示 `label`）。
    新增 `scripts/make_harmony_icon.py` 从 `app/icon.png` 生成分层图标（background 纯色 +
    foreground 居中 60% 安全区 + startIcon），`AppScope` 与 `entry` 两处都要换；
    改完 `string.json` 后**只做覆盖安装不会刷新桌面图标名**，必须卸载重装
37. **`sync_core.ps1` 含中文**：PowerShell 5.1 把无 BOM UTF-8 当 ANSI，非 936 代码页下输出乱码。
    已改成纯 ASCII，并在文件头写明约束（`.ps1` / `.bat` 一律纯 ASCII，`.sh` 必须 LF）
