# 架构说明

本文面向开发者，说明 `app/` 桌面版与 `harmony-app/` 鸿蒙版的模块职责、数据流、关键约束与扩展入口。用户使用说明见 [`README.md`](README.md)。

## 1. 总体结构

- **桌面版**：Python 3.10+ / PySide6 6.11，入口 `main.py`，业务代码在 `app/`。
- **鸿蒙版**：纯 TS 逻辑层 `harmony-app/core/` + ArkUI（状态管理 V2）工程 `harmony-app/harmony/`。
- 两端**各自独立实现，不共享代码文件**，共同契约是：
  - 同构的 `MonthBook` 数据结构（`app/model.py` / `harmony-app/core/model.ts`）
  - 同一套核算口径（`app/calc.py` / `harmony-app/core/calc.ts`，由 `tests/parity.test.ts` 对拍）
  - 同源数据表（最低工资、节假日、工资项目录；由脚本从桌面端导出到 `harmony-app/core/`）

## 2. 源码布局

```
main.py                         桌面版入口：QApplication / 图标 / Qt 中文翻译 / 单实例 / MonthStore / MainWindow
app/
  model.py                      MonthBook / PayItem / DayEntry / RelatedUnit 等数据类与安全反序列化
  calc.py                       核算引擎：compute(book) -> Result（纯函数）
  storage.py                    MonthStore：月度 JSON、settings、模板、原子写、备份、POSIX 权限收紧
  crypto.py / gm.py             敏感字段加密：令牌格式、后端分派、SM2/SM3/SM4 封装与自证
  wages.py                     最低工资查询（省 / 市 / 县区三级）与 API 取数
  wage_table.py / divisions.py / county_wages.py
                               省级档位表 / 行政区划名录 / 县区差异表（纯数据）
  holidays.py                   内置节假日 / 调休表 + classify_day() 日型判定 + API 取数
  worker.py                     后台异步任务（QThreadPool + AsyncCall）
  single_instance.py            QLocalServer/QLocalSocket 单实例保护
  i18n.py                       安装 Qt 中文翻译（右键菜单、标准按钮等）
  main_window.py                主窗口骨架：多继承页面 mixin、月份切换、锁定状态机、状态栏
  pages_*.py                    7 个页面 mixin（overview / units / calendar / salary / params / report / annual）
  widgets/                      Card 卡片框架与专用组件（salary_strip / overtime_card / deduction_card / pay_item_*）
  ui.py / style.py / config.py / excel_style.py
                                共享控件与响应式布局 / QSS / 高频常量 / Excel 样式常量
scripts/                        检查、冒烟测试、打包、验证、最低工资维护脚本
harmony-app/
  core/                         纯 TS 逻辑层（与桌面版口径一致，可在 Node 测试）
  tests/                        Vitest 单测 + parity.test.ts 数值对拍
  scripts/                      数据导出、对拍基准、HAP 构建脚本
  harmony/                      DevEco Studio 工程（ArkTS 源码在 entry/src/main/ets/）
```

## 3. 桌面端

### 3.1 主窗口与页面

`MainWindow` 由 7 个页面 mixin 多继承组合：

```python
class MainWindow(OverviewPageMixin, UnitsPageMixin, CalendarPageMixin, SalaryPageMixin,
                 ParamsPageMixin, ReportPageMixin, AnnualPageMixin, QMainWindow):
```

- 页面顺序与索引集中在 `ui.PAGES` / `ui.PAGE_INDEX`；侧栏显示分组用 `ui.NAV_GROUPS`（不改页面索引）；无月份操作条的页面由 `ui.NO_MONTH_BAR_KEYS` 声明（当前仅「相关单位」）。
- 每个 mixin 独占自己的页面 root 与 `_fill_xxx()` / `_render_xxx()` / `_set_xxx_locked()`。
- `MainWindow` 持有共享状态：`self._book`、`self._last_result`、`self._is_locked`、`self.store`。
- `Card`（`app/widgets/card.py`）统一所有卡片：5 种 variant、统一标题 / hint / 工具槽，`set_locked()` 递归禁用卡片内追踪到的交互控件（`add_widget_untracked` 可排除只读动作，如导出按钮）。
- 响应式布局：`ui.ResponsiveColumns` 按滚动区视口宽度在并排 / 堆叠间切换（参数页用 `ReflowScrollArea` 回调重排两列 / 单列）。判断宽度必须用滚动区**视口宽度**，不能看内容自身宽度。

### 3.2 数据流与保存

```
控件信号 / 回调
  → _on_*（_loading / _is_locked 守卫）
  → 修改 self._book
  → _changed()：立即 calc.compute + 刷新可见统计，启动 150ms 防抖定时器
  → _flush_changed()：calc.compute + 渲染当前页 + store.save(book)
```

- `self._loading`：载入 / 程序化回填期间抑制回写；`self._is_locked`：整月锁定时的 API 层写拦截。
- 懒渲染：`_data_version` 每次 calc 后 +1，重数据页记录 `_rendered_versions`，切页时按版本决定是否重画。
- `_go(year, month)` 切月时：先 flush 未保存改动 → 重置版本号 → 加载或新建 `MonthBook` → `_region_fill_on_build = book is None`（仅新建月份允许用内置表覆盖最低工资）→ 重建页面 → `_apply_lock_state`。
- `MonthBook.from_dict()` 按声明类型走 `_safe_float/_safe_int/_safe_bool`，手改存档不会把类型错误带进内存；`units` 不在月度存档中。
- 网络请求走 `worker.run_async()`，回调在主线程执行；切换月份或锁定后回来的结果需校验 `(year, month)` 与 `_is_locked` 再落值。`AsyncCall` 的 `cancel()` 只拦结果回调，`on_finished` 仍执行。

### 3.3 锁定模型

**整月锁定**（`book.locked`）：

- 入口 `_apply_lock_state(locked)` 设置 `self._is_locked`，依次调用 `_set_params_locked` /
  `_set_calendar_locked` / `_set_salary_locked`；卡片内部由 `Card.set_locked()` 处理，
  工资项行由 `PayItemListWidget.set_locked_mode()` 处理。
- API 层：`_changed` / `_flush_changed` / `_manual_save` 及各页面写回调在锁定时早返回；锁定月仍可查看、切月、导出 Excel。
- 解除整月锁后必须重放字段级锁（`_apply_param_field_locks` / `_sync_ot_base_locked_ui_salary` / `_apply_auto_states`），因为 `Card.set_locked(False)` 会恢复卡片内所有控件为可用。
- **相关单位页不受整月锁定管理**：数据是全局的（`settings.json` 的 `units` / `units_locked`），只受本页自己的锁控制；整月锁定时仍可编辑，改动只写 settings、不写月度存档。

**字段级锁**（参数页 3 个独立锁）：

| 字段 | 锁定 🔒 语义 | 解锁 🔓 语义 | 持久化键 |
| --- | --- | --- | --- |
| 月最低工资 + 非全日制小时最低工资 | 禁止手改；仍接受切换地区 / 本地表 / API 自动填充 | 可手动修改 | `wage_locked` |
| 加班费计算基数 | 跟随月最低工资（切地区、本地表 / API 取数、最低工资变化时同步） | 手动值，不随最低工资联动 | `ot_base_locked` |
| 公积金缴费基数 | 同加班费计算基数 | 同上 | `fund_base_locked` |

- 重锁只冻结当前值，不立刻用最低工资覆盖；之后最低工资变化时才同步。页面重建时只给「锁定态且 `<= 0`」的空白基数补成最低工资，不覆盖已保存值。
- 三把锁的锁态通过 `storage.load_base_locks()` / `save_base_locks()` 保存在 `settings.json`，重启 / 切月后保持；按钮文字统一为 `🔒 已锁定` / `🔓 已解锁`，语义由各自 tooltip 说明。
- **参数模板不保存最低工资类字段**：`_collect_params()` 排除 `fund_base`、`min_wage`、`parttime_min`、`overtime_base`（这些字段跟随内置表或由用户本地填写）；`_apply_template()` 只套用模板里存在的通用字段。

### 3.4 存储与加密

- 默认数据目录：`ATT_DATA_DIR` > Windows `%LOCALAPPDATA%\工作考勤表\data` / 其它平台 `$XDG_DATA_HOME/工作考勤表/data`。
- 文件：`<数据目录>/YYYY-MM.json`（月度账本）、`settings.json`（工作地 / API / 全局相关单位 / 三把字段锁 / 单位表锁 / 月份锁等）、`templates.json`（参数模板）。
- 写入：`.tmp` → 保留 `.bak` → `os.replace` 原子替换；`load_settings()` 解析失败时尝试从 `.bak` 恢复，不静默返回空设置。
- POSIX 权限：目录 `700`、文件 `600`（`storage.secure_path()`），启动时 `_harden_existing()` 补收紧已有文件；`ATT_PERMS=off` 可临时关闭。
- 敏感字段：`storage._SENSITIVE_KEYS = ("api_key", "api_url")`（`api_url` 可能含 `?key=…` 查询串凭据，一并加密），全部交给 `crypto.protect/unprotect`：
  - Windows 默认 **DPAPI**：`dpapi:<b64>`，密钥由当前用户账户托管，无密钥文件。
  - 其它平台默认 **国密混合加密**：`gm1:<b64(ek)>.<b64(iv)>.<b64(ct)>.<b64(mac)>`；
    `k_master` 随机 16 字节，`SM4-CBC` 加密，外层 `HMAC-SM3(iv||ct)` 做完整性，`SM2(C1C3C2)`
    包裹 `k_master`；SM2 私钥 `<数据目录>/keys/sm2_private.hex`（`0600`）。
  - 旧无前缀明文原样返回；已带 `dpapi:` / `gm1:` 前缀的令牌保存时不再重复加密。换机丢密钥会导致凭据解不开（原样显示，不会自动覆盖）。
  - `ATT_CRYPTO=gm|dpapi|plain` 可强制后端；`gm.selftest()`（`python -m app.gm`）提供国密算法自证。

### 3.5 核算引擎（`app/calc.py`）

`compute(book) -> Result` 是纯函数（只读 `book`），顺序：

```
出勤统计 → 工时 / 加班汇总 → 工资项归并 → 三档加班工资 → 应发
→ 个人扣除 / 公司承担 → 请假扣款 → 实发 → 合规判定 → 报表分组
```

- 金额一律 `_round2()`（`Decimal` + `ROUND_HALF_UP`）保留 2 位；非金额用 `_f()` 保留 6 位。
- 关键常量/公式：
  - 月计薪天数 `PAYABLE_DAYS = 21.75`；加班时薪 = 加班费计算基数 ÷（21.75 × 8 = 174）
  - 三档倍率来自 `config.OT_RATE_WORKDAY/RESTDAY/HOLIDAY`（1.5 / 2.0 / 3.0）
  - 提供正常劳动天数 = 上班 + 婚假 + 丧假 + 产假 + 年假 + 法定节假日 + 其他视为提供正常劳动
  - 出勤状态与 `mark` 标记独立统计：同一天既 `status=上班` 又 `mark=1`（法定节假日）或 `mark=2`（其他视为提供正常劳动）时两字段各加 1，`normal_labor_days` 直接相加（一天算两天）——**这是设计口径，不是 bug，勿去重/改掉**（报表需同时体现「法定日」与「上班」）
  - 应发 = 计入最低工资标准的工资 + 按出勤津贴（×上班天数）+ 固定津贴 + 公司补贴 + 固定加班工资 + 三档加班工资
  - 个人扣除 = 个人社保 + 大病医疗补助 + 个人公积金 + 个税；个税自动时计税基数 = 应发 − 5000 − 个人社保 − 个人公积金
  - 请假扣款：日薪 =（应发 − 个人扣除）÷ 约定工作天数，时薪 = 日薪 ÷ 8；约定工作天数 ≤ 0 时日薪 / 时薪为 0；缺勤天数扣款只对正差值计算
  - 合规阈值：`MAX_MONTHLY_WORK_HOURS=220`、`MAX_MONTHLY_OVERTIME_HOURS=36`、`MAX_MONTHLY_WORK_DAYS=26`、`MAX_DAILY_OVERTIME_H=3`
- 合规判定同时提供布尔（`min_wage_ok` / `work_time_legal`）与展示文案；界面颜色、台账 / Excel 判断一律读布尔，不拿文案做子串匹配。
- 报表行文案与分组只在 `_build_groups()` 定义，UI 报表页与 Excel 导出共用 `r.groups`；其中「加班工资合计 = 三档加班工资 + 固定加班工资」为展示口径，`not_in_wage_part` 已在应发中计入固定加班，避免重复计算。

### 3.6 数据与辅助模块

- `wages.py`：`get(province, region, county)` 查内置表，未知地区返回 `None` 不静默退回其它城市；
  本地入口（`fetch_local` / `fetch_holidays_local`）纯本地不联网，API 入口（`fetch_wage_api` /
  `fetch_holidays_api`）只走 API，互不自动回退。内置表为 31 省、341 地级 + 2866 县区；网络层强制
  HTTPS + 证书校验，并通过 `_NoRedirect` 拒绝跟随重定向（防止 `Authorization` 被转发到其它地址）。
- `holidays.py`：`classify_day()` 是日型判定唯一入口（优先级：法定 → 补班 → 放假）；铺表只覆盖「法定 / 放假调休 / 补班 + 普通周末」，法定节假日标记整月重写。
- `single_instance.py`：先探测已有实例（`notify_existing`）再启动服务端；`ATT_ALLOW_MULTI=1` 关闭保护。
- `i18n.py`：安装 `qtbase_zh_CN` / `qt_zh_CN` 翻译器，解决右键菜单与标准按钮英文问题。

## 4. 鸿蒙端（`harmony-app/`）

- `core/*.ts` 是纯 TS 逻辑层（模型 / 核算 / 节假日 / 最低工资表 / 工资项目录 / API / CSV / 数值格式化），要求同时通过 Node 与 ArkTS：禁 `any`/`unknown`/索引签名/`Function`，全部显式类型。
- `harmony/entry/src/main/ets/core/` 是 `core/` 的自动副本，只改 `core/`，用 `sync_core.ps1` 或 `sync_minwage.py` 同步。
- 界面：`pages/Index.ets` 是外壳与状态 / 落盘中心；7 个页面各一个 `@ComponentV2` 组件（`@Param` 下传、`@Event` 上报），复用控件在 `components.ets`，配色在 `theme.ets`。页面组件不直接碰存储。
- 存储：Preferences 键值库；月份键 `YYYY-MM` 存明文 JSON，`settings` 存 `units` / `units_locked` /
  `api_config` / `locked_months` / `templates` / `work_region` / `wage_locked` 等。只有 API Key
  由 HUKS AES-256-GCM 加密（`api_config` 单键整体写入）。
- 网络：`ApiClient.ets` 强制 HTTPS（`chatEndpoint`）+ 系统证书校验，并设置 `maxRedirects: 0` 拒绝跟随重定向（实测默认会跟随 302 并把 `Authorization` 带到新地址）；遇 3xx 提示「服务端返回重定向，已拒绝跟随」。
- 导出：`Exporter` 通过系统「另存为」导出 UTF-8 BOM CSV，内容结构与桌面版 xlsx 对应（标题 / 备注 / 汇总 / 各分组）。
- 构建：`harmony-app/scripts/build_hap.ps1` / `pack_hap.ps1` / `pack_hap.sh`；HAP 不能在鸿蒙 PC 上编译，需 DevEco Studio（Windows / macOS），仓库路径需 ASCII；未签名产物带 `-unsigned`。
- 测试：`cd harmony-app && npm test`；`tests/` 含逻辑单测与 `parity.test.ts` 对拍（对拍基准 `fixtures/baseline.json` 含真实工资，本地生成、不入库）。

| 项 | 桌面版 | 鸿蒙版 |
| --- | --- | --- |
| 界面 | PySide6 / Qt | ArkUI（状态管理 V2） |
| 存储 | 每月独立明文 JSON | Preferences 明文 JSON |
| API Key 加密 | DPAPI / 国密（Linux） | HUKS AES-256-GCM |
| 导出 | `.xlsx` | `.csv` |
| 月份切换 | 月历弹层 | 上月 / 下月 + 历史月份列表 |
| 平台 | Windows / Linux | HarmonyOS PC（2in1） |

## 5. 校验、打包与数据维护

| 脚本 | 作用 |
| --- | --- |
| `scripts/check_all.py` | 统一检查：pyflakes（若安装）+ compileall + 冒烟测试 + `sync_minwage.py --check` + 鸿蒙 `npm test`（`--skip-npm` 可跳过） |
| `scripts/preflight.py` | 发布前快检：版本号三处一致（`installer.iss` / `harmony-app/package.json` / `AppScope/app.json5`）+ `git diff --check` + 最低工资数据；`--full` 追加 `check_all.py` |
| `scripts/smoke_test.py` | 桌面版离屏冒烟与回归断言（使用临时数据目录，`ATT_DATA_DIR` 隔离） |
| `scripts/pack_all.py` | 统一打包入口：`win` / `deb` / `rpm` / `all`，自动先跑 preflight；平台不符时拒绝（退出码 2） |
| `scripts/pack_windows.py` / `pack_deb.py` / `pack_rpm.py` | 各平台构建实现；按 `AttendanceDesktop.spec` 的 `_QT_DROP_FILES` 与 `pack_deb.trim_bundle()` 裁剪未用 Qt 模块/插件/翻译、去重库副本；附带 `LICENSE` / `THIRD_PARTY_NOTICES.md` / `LICENSE.Python.txt`；rpm 复用 deb 的产物与裁剪逻辑 |
| `scripts/verify_deb.sh` / `verify_rpm.sh` | 免 root 验证安装包（解包、权限、离屏启动存活、SM3 摘要） |
| `scripts/update_minwage.py` / `sync_minwage.py` | 抓人社部最新一期表并比对内置表 / 校验并把最低工资表导出、同步到鸿蒙工程（`--check` 只校验） |
| `scripts/make_icon.py` | `app/icon.png` → 多尺寸 `app/icon.ico`（面积平均缩放） |
| `一键打包.bat` / `一键打包.sh` | 薄壳：桌面版转发 `pack_all.py`，`harmony` 子命令转发鸿蒙打包脚本 |

**许可与依赖裁剪**：打包只保留 Qt Core / Gui / Widgets / Network（Linux 另含平台插件依赖的
DBus / XcbQpa / WaylandClient / WlShellIntegration / OpenGL / Svg）、`qico` 图标插件与
`zh_CN` 翻译；剔除 GPL-3.0-only 的 Qt Virtual Keyboard、QML/Quick/PDF、Windows 的 OpenGL /
Svg / `opengl32sw.dll` 及未用插件，详见 `THIRD_PARTY_NOTICES.md` §1.1 与 §4。

**许可全文**：`THIRD_PARTY_NOTICES.md` 附录 E.3 收录 CPython 官方许可页 23 节内嵌组件全文，
附录 F 收录随包 Qt 模块（含 Linux 的 Qt D-Bus / Qt SVG）全部内嵌第三方组件的版权行与许可全文；
deb `copyright` 由 `scripts/pack_deb.py` 的 `COPYRIGHT` 模板与 `scripts/deb_copyright_extra.txt`
（依赖链各许可族的独立 `License:` 全文与按库 `Files:` 段）拼合生成。

**Linux 兼容性基线**：PyInstaller 不能交叉编译，产物会携带构建机的 `libpython` / `libstdc++` / GTK 等库；
因此能安装的目标系统由**构建机 glibc**决定。当前构建基线 glibc 2.38，预编译包面向 Deepin 25、
openEuler 24.03+ 等；若要覆盖 glibc 2.28 / 2.31，需要同时在低 glibc 容器中构建，并把 PySide6 降到 ≤ 6.7
（PySide6 6.11 的 wheel 要求 manylinux_2_34）。麒麟 V10 的 glibc 2.23 低于 Qt6 下限，只能换 Qt5 技术栈。

**数据表维护**：`sync_minwage.py --check` 会校验 `app/divisions.py`、`app/wage_table.py`、
`app/county_wages.py`、生成的 `harmony-app/core/minwage.data.ts`、`ets/core/` 副本、测试断言以及三份文档里的
「341 地级 + 2866 县区」数量说明；改完最低工资数据需运行 `python scripts/sync_minwage.py`。

## 6. 修改入口速查

| 想改什么 | 去看 |
| --- | --- |
| 工资核算规则 / 报表行文案 | `app/calc.py`；鸿蒙 `harmony-app/core/calc.ts`；对拍 `harmony-app/tests/parity.test.ts` |
| 数据模型 / 默认值 | `app/model.py`；鸿蒙 `harmony-app/core/model.ts` |
| 存储 / 设置 / 权限 / 加密 | `app/storage.py`、`app/crypto.py`、`app/gm.py` |
| 加页面 / 改导航 / 改锁定行为 | `app/ui.py`（PAGES / NAV_GROUPS）、`app/main_window.py`、对应 `app/pages_*.py`；`Card.set_locked()` |
| 最低工资数据 | `app/wage_table.py`、`app/divisions.py`、`app/county_wages.py`，然后 `scripts/sync_minwage.py` |
| 节假日表 | `app/holidays.py`；鸿蒙 `harmony-app/core/holidays.ts` |
| 界面样式 / 颜色 / 高频常量 | `app/style.py`、`app/config.py`、`app/excel_style.py` |
| 打包 / 校验 / 发版 | `scripts/preflight.py`、`scripts/check_all.py`、`scripts/pack_*.py`；鸿蒙 `harmony-app/scripts/` |
| 鸿蒙核心逻辑 / UI | `harmony-app/core/*.ts` / `harmony-app/harmony/entry/src/main/ets/pages/` |

## 7. 关键约束与易踩坑

- 月份存档与全局数据分离：`units` 在 `settings.json`，不从月度存档读写；`MonthBook.from_dict()` 必须保留 `days` / `pay_items` 的顺序与重复项。
- `calc.py` 的 `compute()` 不改入参；所有派生金额已按 `_round2` 规整，报表里「计入 / 不计入最低工资」与「计入 / 不计入工资扣除」是同一笔应发的两种拆分，两组相加都应等于 `gross_wage`。
- 三档加班小时由薪酬页手填；逐日 `overtime_hours` 只用于汇总月加班总时长（合规判定），不直接参与三档加班工资。
- 锁定月里所有写入入口都要有 `_is_locked` 守卫；联网回调还要校验 `(year, month)` 与当前页 / 月一致，避免切月或锁定后旧结果写回。
- `Card.set_locked(False)` 会无条件启用卡片内所有控件，解除月份锁定后要重放字段级锁与自动个税禁用态。
- 参数模板不保存最低工资 / 非全日制小时最低工资 / 加班费计算基数 / 公积金缴费基数；模板写入只走 `_collect_params()`，套用走 `_apply_template()`。
- `QMessageBox` 用 `addButton()` 自定义按钮时必须显式 `setEscapeButton()`，否则标题栏 × 与 Esc 关不掉窗口。
- Qt 控件清理：`QMenu` 用完 `deleteLater()`（或 `WA_DeleteOnClose`）；布局重排用 `takeAt()` 时记得删除对应 widget。
- 鸿蒙 `core/` 不能加 ArkTS 装饰器；`ets/core/` 是副本不要手改；仓库和 `harmony-app/` 路径需为 ASCII。
- `harmony-app/harmony/entry/src/main/ets/pages/Index.ets` 的 `PARAM_KEYS` 为 7 项模板字段，和桌面端 `_collect_params()` 的通用字段保持一致。
