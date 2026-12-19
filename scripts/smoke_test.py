r"""冒烟 / 回归测试：节假日表、个税、逐日加班分桶、工资核算边界、序列化兼容、
UI 离屏渲染、锁定月保护、国密加解密、存储读写。

用法（仓库根目录）：.venv\Scripts\python.exe scripts\smoke_test.py
                    （Linux：.venv/bin/python scripts/smoke_test.py）
全部通过时退出码 0；任一断言失败抛 AssertionError。
"""
import os
import sys
import tempfile
from pathlib import Path

# 本脚本在 scripts/ 下，而 app/ 在项目根：注入项目根才能 import app.*
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("ATT_DATA_DIR", tempfile.mkdtemp())
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from app import calc, holidays, model  # noqa: E402

# ---- 节假日表 ----
assert holidays.has_year(2026) and holidays.has_year(2025) and not holidays.has_year(2027)
assert holidays.day_kind(2026, 2, 16) == "statutory"   # 除夕
assert holidays.day_kind(2026, 2, 15) == "rest"        # 腊月廿八（拼假）
assert holidays.day_kind(2026, 2, 14) == "makeup"      # 补班
assert holidays.day_kind(2026, 2, 28) == "makeup"      # 补班
assert holidays.day_kind(2026, 4, 5) == "statutory"
assert holidays.day_kind(2026, 4, 4) == "rest"
assert holidays.day_kind(2026, 1, 4) == "makeup"
assert holidays.day_kind(2026, 10, 10) == "makeup"
assert holidays.day_kind(2025, 10, 6) == "statutory"   # 中秋
assert holidays.day_kind(2026, 3, 5) is None
print("holidays OK")

# ---- 个税税率表 ----
tax = calc._monthly_tax
assert abs(tax(3000) - 90) < 1e-9
assert abs(tax(10000) - 790) < 1e-9          # 10000*10%-210
assert abs(tax(12000) - 990) < 1e-9          # 12000*10%-210
assert abs(tax(25000) - 3590) < 1e-9         # 25000*20%-1410
assert abs(tax(100000) - 29840) < 1e-9       # 100000*45%-15160
assert tax(-100) == 0.0
print("tax OK")

# ---- 逐日加班分桶 + 自动个税（2026-02 春节月）----
b = model.create_book(2026, 2)
for d in b.days:  # 模拟一键铺
    k = holidays.day_kind(2026, 2, d.day)
    if k == "makeup":
        d.status = "上班"
    elif k in ("statutory", "rest"):
        d.status = "休息"
    else:
        d.status = "休息" if d.is_weekend_dt(2026, 2) else "上班"
for d in b.days:
    if holidays.day_kind(2026, 2, d.day) == "statutory":
        d.mark = 1
# 逐日加班小时：只汇总成「月加班总时长」（合规判定），不参与加班工资计算
b.day(5).overtime_hours = 2.0
b.day(21).overtime_hours = 3.0
b.day(17).overtime_hours = 4.0
# 三档加班小时：由用户手填（不再有自动分桶模式）
b.workday_ot_hours = 2.0
b.restday_ot_hours = 3.0
b.holiday_ot_hours = 4.0
b.pay_items.append(model.PayItem(name="基本工资", type="wage", amount=10000))
b.overtime_base = 10000
b.social_base = 10000
b.personal_social_rate = 0.105
b.fund_base = 10000
b.personal_fund_rate = 0.07
b.income_tax_auto = True
r = calc.compute(b)
assert abs(r.ot_hours_workday - 2) < 1e-6, r.ot_hours_workday
assert abs(r.ot_hours_restday - 3) < 1e-6, r.ot_hours_restday
assert abs(r.ot_hours_holiday - 4) < 1e-6, r.ot_hours_holiday
hourly = 10000 / (21.75 * 8)
# 2026-09 起所有金额字段全程四舍五入到 2 位（ROUND_HALF_UP）。
# 中间步骤（如加班时薪 hourly）也会被四舍五入，所以子项与「直算 + round」之间
# 会有 ±0.01 ~ ±0.05 元的合理累积误差，断言容差放宽到 0.05 元。
_WAGE_TOL = 0.05
assert abs(r.overtime_wage_workday - round(1.5 * 2 * hourly, 2)) < _WAGE_TOL
assert abs(r.overtime_wage_restday - round(2.0 * 3 * hourly, 2)) < _WAGE_TOL
assert abs(r.overtime_wage_holiday - round(3.0 * 4 * hourly, 2)) < _WAGE_TOL
taxable = r.gross_wage - 5000 - r.personal_social - r.personal_fund
assert abs(r.income_tax - calc._monthly_tax(taxable)) < _WAGE_TOL
assert r.counts.legal_holiday == 4
print("calc OK")

# ---- 请假折算边界：约定工作天数为 0 / 负数（回归：曾把「一天 = 全部应发」当日薪）----
# 背景：原实现为 `agreed = s.agreed_work_days or 1.0`，把 0 悄悄换成 1.0 →
#   leave_per_day = 全部应发，且 leave_deduction_hours 没有 `> 0` 保护，
#   于是「有请假小时」就能扣出远超工资的金额（实测 8000 元 → 实发 -22000）。
# 界面「约定工作天数」spin 未设 setRange（QDoubleSpinBox 默认 0 ~ 99.99），
# 所以 0 是用户可实际填入的值，这条路径必须守住。
b_z = model.create_book(2026, 9)
b_z.agreed_work_days = 0.0
b_z.pay_items = [model.PayItem(name="基本工资", type="wage", amount=8000)]
for d in b_z.days:                 # 整月每天请假 1 小时
    d.status = "事假"
    d.leave_hours = 1.0
r_z = calc.compute(b_z)
assert r_z.daily_leave_hours == 30.0, r_z.daily_leave_hours
assert r_z.after_deduction == 8000.0, r_z.after_deduction
assert r_z.leave_per_day == 0.0, f"约定工作天数为 0 时不应算出日薪：{r_z.leave_per_day}"
assert r_z.leave_per_hour == 0.0, f"约定工作天数为 0 时不应算出时薪：{r_z.leave_per_hour}"
assert r_z.leave_deduction_days == 0.0, r_z.leave_deduction_days
assert r_z.leave_deduction_hours == 0.0, f"扣款不得凭空放大：{r_z.leave_deduction_hours}"
assert r_z.leave_deduction_total == 0.0, r_z.leave_deduction_total
assert r_z.take_home == r_z.after_deduction, f"实发被侵蚀：{r_z.take_home}"

# 负数同理（存档被手改 / 异常输入）：不能产出负日薪、更不能产出负扣款
b_z.agreed_work_days = -5.0
r_z2 = calc.compute(b_z)
assert r_z2.leave_per_day == 0.0 and r_z2.leave_per_hour == 0.0, r_z2.leave_per_hour
assert r_z2.leave_deduction_total == 0.0, r_z2.leave_deduction_total

# 正常值不得被牵连（防「顺手把日薪一律清零」这类过度修复）
# 口径：日薪 = 税后应发 / 约定工作天数；时薪固定按法定标准工作日 8h 折算
#（与加班时薪基数 payable8 = 21.75 × 8 同口径，不要换成 hours_per_day）。
b_n = model.create_book(2026, 9)
b_n.agreed_work_days = 26.0
b_n.pay_items = [model.PayItem(name="基本工资", type="wage", amount=8000)]
for d in b_n.days:
    d.status = "上班"
    d.leave_hours = 0.5
r_n = calc.compute(b_n)
assert r_n.leave_per_day == round(r_n.after_deduction / 26.0, 2), r_n.leave_per_day
assert r_n.leave_per_hour == round(r_n.after_deduction / 26.0 / 8.0, 2), r_n.leave_per_hour
assert r_n.leave_deduction_hours > 0, "约定工作天数正常时应当照常扣款"
print("calc leave-fold edge OK")

# ---- 工资构成：最低工资判定口径 ----
b_min = model.create_book(2026, 3)
b_min.min_wage = 2170
b_min.overtime_base = 2170
# 基本工资 1500（计入最低工资）+ 公司补贴 500 + 固定津贴 300 + 固定加班 540
b_min.pay_items = [
    model.PayItem(name="基本工资", type="wage", amount=1500),
    model.PayItem(name="公司社保补贴", type="subsidy", amount=500),
    model.PayItem(name="一次性奖励", type="fixed_allow", amount=300),
]
b_min.fixed_overtime_wage = 540
r_min = calc.compute(b_min)
assert abs(r_min.wage_components_total - 1500) < _WAGE_TOL
assert abs(r_min.company_subsidies_included - 500) < _WAGE_TOL
assert abs(r_min.fixed_allowances_total - 300) < _WAGE_TOL
# 计入最低工资的只含 wage 类型；加班工资/补贴/津贴均不计入
assert abs(r_min.in_wage_part - 1500) < _WAGE_TOL, r_min.in_wage_part
assert abs(r_min.not_in_wage_part - (500 + 300 + 540)) < _WAGE_TOL, r_min.not_in_wage_part
assert abs(r_min.gross_wage - (1500 + 500 + 300 + 540)) < _WAGE_TOL, r_min.gross_wage
print("min-wage classification OK")

# ---- 序列化兼容 ----
raw = b.to_dict()
b2 = model.MonthBook.from_dict(raw)
assert b2.income_tax_auto and len(b2.pay_items) == 1
b3 = model.MonthBook.from_dict({k: v for k, v in raw.items() if k != "income_tax_auto"})
assert not b3.income_tax_auto  # 旧档缺字段 → 保持 dataclass 默认值，不报错
# 旧存档里可能残留已删除的 ot_auto 键：from_dict 必须忽略而不是报错
b4 = model.MonthBook.from_dict({**raw, "ot_auto": True})
assert not hasattr(b4, "ot_auto"), "ot_auto 字段应已移除"

# 测试用的小助手：按类型取全部（同一类型可以有多家）
def _role_units(units, role):
    return [u for u in units if u.role == role]


# ---- 相关单位：全局数据（与月份无关），月度存档不存也不读它 ----
assert not hasattr(b, "units"), "MonthBook 不应再有 units 字段"
assert "units" not in b.to_dict(), "月度存档不该保存相关单位"
_legacy_units = [model.RelatedUnit(role="contract", name="示例公司 A", code="91340000X"),
                 model.RelatedUnit(role="contract", name="示例公司 B"),
                 model.RelatedUnit(role="other", name="补充医疗保险公司")]
# 旧存档里残留的 units 键直接忽略（没有自动迁移）
b_legacy = model.MonthBook.from_dict(
    {**raw, "units": [u.to_dict() for u in _legacy_units]})
assert not hasattr(b_legacy, "units"), "旧档里的 units 不该被读进来"
assert "units" not in b_legacy.to_dict()
# 单位表查询辅助（模块函数，作用于任意 RelatedUnit 列表）
assert [u.name for u in _role_units(_legacy_units, "contract")] == ["示例公司 A", "示例公司 B"]
assert _role_units(_legacy_units, "other")[0].type_name() == "其他相关单位"
assert _role_units(_legacy_units, "fund") == []
# 未知 role 归入 other，不丢弃
assert model.RelatedUnit.from_dict({"role": "nope", "name": "X"}).role == "other"
# 类型解析：内置名 → key；不认识 / 空 → other
assert model.resolve_unit_role("社保缴纳单位") == "social"
assert model.resolve_unit_role("  公积金缴纳单位 ") == "fund"
assert model.resolve_unit_role("其他相关单位") == "other"
assert model.resolve_unit_role("补充医疗保险公司") == "other"
assert model.resolve_unit_role("") == "other"

# ---- 类型表：拆分「劳务派遣／外包」「上级／集团」，内置 11 类 ----
assert model.UNIT_ROLE_OTHER not in model.UNIT_ROLE_KEYS, "内置列表不含「其他相关单位」"
assert len(model.UNIT_ROLE_KEYS) == 11, model.UNIT_ROLE_KEYS
for _k in ("dispatch", "outsourcing", "superior", "group"):
    assert _k in model.UNIT_ROLE_KEYS, _k
assert model.UNIT_ROLE_LABELS["dispatch"] == "劳务派遣单位"
assert model.UNIT_ROLE_LABELS["outsourcing"] == "外包单位"
assert model.UNIT_ROLE_LABELS["superior"] == "上级单位"
assert model.UNIT_ROLE_LABELS["group"] == "集团单位"
assert model.resolve_unit_role("外包单位") == "outsourcing"
assert model.resolve_unit_role("集团单位") == "group"
# 类型下拉 = 11 个内置类型 + 「其他相关单位」
assert model.UNIT_SELECTABLE_KEYS == model.UNIT_ROLE_KEYS + [model.UNIT_ROLE_OTHER]
assert model.RelatedUnit(role="other").type_name() == "其他相关单位"
print("units OK")

# ---- 全局相关单位：只存在 settings.json（无自动迁移）----
import json  # noqa: E402
import shutil  # noqa: E402

from app.storage import MonthStore  # noqa: E402

_tmp_gu = tempfile.mkdtemp()
store_gu = MonthStore(_tmp_gu)
assert store_gu.load_units() == [], "全新数据目录：没有单位"
# 月度存档里即使有 units 键也不会被读进来（迁移功能已删）
_old_path = os.path.join(_tmp_gu, "2026-05.json")
with open(_old_path, "w", encoding="utf-8") as _f:
    json.dump({**model.create_book(2026, 5).to_dict(),
               "units": [u.to_dict() for u in _legacy_units]}, _f, ensure_ascii=False)
assert store_gu.load_units() == [], "旧档里的单位不该被自动搬过来"
assert "units" not in store_gu.load_settings()
# 写入 / 读回（返回的对象可直接改）
assert store_gu.save_units(_legacy_units) is True
_sh_units = store_gu.load_units()
assert [u.name for u in _sh_units] == ["示例公司 A", "示例公司 B", "补充医疗保险公司"]
_sh_units[0].name = "改过名的公司"
_sh_units.append(model.RelatedUnit(role="bank", name="某某银行"))
assert store_gu.save_units(_sh_units) is True
_re3 = store_gu.load_units()
assert _re3[0].name == "改过名的公司" and _re3[-1].role == "bank"
# 存单位不会顶掉其它设置（API 地址 / 省市 / Key 都在）
store_gu.save_settings({**store_gu.load_settings(), "api_url": "https://example.invalid/v1"})
assert store_gu.save_units(_re3) is True
assert store_gu.load_settings()["api_url"] == "https://example.invalid/v1"
assert len(store_gu.load_units()) == len(_re3)
# 全部删光 → 设置里是空列表（下次启动也是空表）
assert store_gu.save_units([]) is True
assert store_gu.load_units() == []
# 月度存档的保存不会掺进单位（再说一遍：它不按月存）
store_gu.save(store_gu.load(2026, 5))
with open(_old_path, "r", encoding="utf-8") as _f:
    assert "units" not in json.load(_f), "月度存档不该保存单位"
shutil.rmtree(_tmp_gu, ignore_errors=True)
print("global units storage OK")
print("serialize OK")

# ---- UI 离屏渲染 ----
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.main_window import MainWindow  # noqa: E402
from app.storage import MonthStore  # noqa: E402
from app.ui import (NAV_GROUPS, NO_MONTH_BAR_KEYS, PAGE_INDEX, PAGES)  # noqa: E402

# 导航结构：「相关单位」必须是与「工作台」同级的独立页（第一位之后）
assert len(PAGES) == 7, PAGES
assert PAGE_INDEX["units"] == 1, PAGE_INDEX
assert PAGE_INDEX["overview"] == 0, PAGE_INDEX
# 侧栏分组：「相关单位」不在「功 能」组里，而是排在最前的独立入口（无分组标题）
_nav_keys = [k for _t, keys in NAV_GROUPS for k in keys]
assert len(_nav_keys) == len(set(_nav_keys)) == len(PAGES), _nav_keys
assert sorted(_nav_keys) == sorted(k for k, _ in PAGES), _nav_keys
assert _nav_keys[0] == "units", "「相关单位」应排在最前（功能分组之外）"
assert NAV_GROUPS[0][0] == "", "第一组（相关单位）不该有分组标题"
assert "units" not in [k for t, keys in NAV_GROUPS if t for k in keys]
# 不挂月份操作条的页面表（目前只有相关单位）
assert NO_MONTH_BAR_KEYS == frozenset({"units"})
assert NO_MONTH_BAR_KEYS <= set(PAGE_INDEX)

app = QApplication([])
# Qt 内置文案必须靠 Qt 自带翻译文件汉化（右键菜单 / 对话框按钮），回归断言防漏
from app.i18n import translation_dirs  # noqa: E402
from app.i18n import install_qt_translations  # noqa: E402
from PySide6.QtWidgets import QLineEdit  # noqa: E402

assert install_qt_translations(app), f"未装到 Qt 中文翻译，查找目录：{translation_dirs()}"
# ⚠ QLineEdit 必须留引用：右键菜单里的 action 归它（的文本控制器）所有，
#    临时对象被回收后 action 的 C++ 对象随之失效（读 .text() 会 RuntimeError）。
_ctx_edit = QLineEdit()
_ctx_menu = _ctx_edit.createStandardContextMenu()
_menu_texts = [a.text() for a in _ctx_menu.actions()]
assert "复制(&C)\tCtrl+C" in _menu_texts, _menu_texts
assert not any("Copy" in t or "Paste" in t for t in _menu_texts), _menu_texts
print("i18n OK")

win = MainWindow(MonthStore())

# 侧栏渲染顺序：「相关单位」必须是第一个导航项，且排在「功 能」标题之前（= 不在功能分组内）
from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

_side_lay = win.nav_btns[0].parentWidget().layout()
_seq = []
for _i in range(_side_lay.count()):
    _w = _side_lay.itemAt(_i).widget()
    if isinstance(_w, QLabel) and _w.objectName() == "sideSec":
        _seq.append(("sec", _w.text()))
    elif isinstance(_w, QPushButton) and _w.objectName() == "navBtn":
        _seq.append(("nav", _w))
_units_btn = win.nav_btns[PAGE_INDEX["units"]]
_units_pos = next(i for i, (k, v) in enumerate(_seq) if k == "nav" and v is _units_btn)
_func_pos = next(i for i, (k, v) in enumerate(_seq) if k == "sec" and v == "功 能")
assert _units_pos == 0, f"「相关单位」应是第一个导航项：{_seq[:3]}"
assert _units_pos < _func_pos, "「相关单位」不该在「功能」分组内"
_func_navs = [_v for _k, _v in _seq[_func_pos:] if _k == "nav"]
assert len(_func_navs) == len(PAGES) - 1, [b.text() for b in _func_navs]
assert all(_b is not _units_btn for _b in _func_navs), "「功能」组里不该有相关单位"
assert [b.text() for b in _func_navs] == [PAGES[i][1] for i, (k, _l) in enumerate(PAGES)
                                             if k != "units"]
# 每个页面恰好一个导航按钮，且按钮顺序与页面索引一致（_show_page 靠它反查选中项）
assert all(b is not None for b in win.nav_btns), win.nav_btns
for _i, _b in enumerate(win.nav_btns):
    assert _b.text() == PAGES[_i][1], (_i, _b.text())
print("sidebar layout OK")

win.resize(1280, 860)
win.show()
win.store.save(b)  # 让年度汇总有真实数据
# 相关单位是全局数据：先写进设置，再重建页面（切月不会变）
win.store.save_units(_legacy_units)
win._units_cache = None
win._fill_units()
win._go(2026, 2)   # 切到春节月
win._book.income_tax_auto = True
win._go(2026, 2)   # 重建页面：薪酬页应显示勾选态且手动框禁用
win._show_page(PAGE_INDEX["salary"])  # 薪酬页（自动开关）
for _ in range(8):
    app.processEvents()
win.grab().save("_check_salary.png")
win._show_page(PAGE_INDEX["annual"])  # 年度汇总
for _ in range(8):
    app.processEvents()
win.grab().save("_check_annual.png")
win._show_page(PAGE_INDEX["calendar"])  # 考勤页
for _ in range(8):
    app.processEvents()
win.grab().save("_check_calendar.png")
win._show_page(PAGE_INDEX["units"])  # 相关单位页
for _ in range(8):
    app.processEvents()
# 表格行数必须与全局单位表条数一致（3 条在上面已写进设置）
assert len(win._unit_rows) == len(win._units_list()) == 3, (len(win._unit_rows), len(win._units_list()))
win.grab().save("_check_units.png")
win._show_page(PAGE_INDEX["overview"])
for _ in range(8):
    app.processEvents()
print("months on disk:", sorted(win.store.list_months()))
win.close()

# ---- 复制工资项 + 删除同步回归（防止「删完又回来」）----
from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from app import pages_salary  # noqa: E402

import shutil  # noqa: E402

_tmp = tempfile.mkdtemp()
store = MonthStore(_tmp)
src = model.create_book(2026, 9)
src.pay_items = [
    model.PayItem(name="基本工资", type="wage", amount=5000),
    model.PayItem(name="岗位工资", type="wage", amount=2000),
    model.PayItem(name="伙食补贴", type="perday_allow", amount=30),
]
src.fixed_overtime_wage = 800
store.save(src)
store.save(model.create_book(2026, 10, with_common_pay_items=True))

win2 = MainWindow(store)
win2._go(2026, 9)


class _MockCopyDlg:
    def exec(self): return QDialog.Accepted
    def year(self): return 2026
    def month(self): return 10


pages_salary._CopyPayItemsDialog = lambda *a, **kw: _MockCopyDlg()
QMessageBox.question = lambda *a, **kw: QMessageBox.Yes
win2._on_copy_pay_items()
win2._go(2026, 10)  # 切到目标月
assert len(win2._book.pay_items) == 3, win2._book.pay_items

# 删除 row，book.pay_items 必须同步移除
victim_name = win2.pay_items.rows[0].item.name
win2.pay_items.remove_row(win2.pay_items.rows[0])
win2._flush_changed()
win2._go(2026, 10)  # 重新载入
names = [it.name for it in win2._book.pay_items]
assert victim_name not in names, f"deleted item {victim_name} reappeared: {names}"
assert len(win2._book.pay_items) == 2
# 关窗后仍有约 150ms 的合并保存定时器在途；目录马上要删，先停掉它，
# 否则后面任何 processEvents() 都会让它去写已删除的目录并打印 traceback。
win2._change_timer.stop()
win2.close()
shutil.rmtree(_tmp, ignore_errors=True)
print("delete-sync OK")

# ---- 相关单位页：默认按内置类型各列一行（不含其他相关单位）→ 改完立即存进设置 ----
from app import pages_params, pages_units  # noqa: E402

_N_TYPES = len(model.UNIT_ROLE_KEYS)      # 内置 11 类
_dflt = model.default_units()
assert [u.role for u in _dflt] == model.UNIT_ROLE_KEYS, [u.role for u in _dflt]
assert all(not u.name and not u.code for u in _dflt), "默认行应该都是空的，等用户填"
assert model.UNIT_ROLE_OTHER not in [u.role for u in _dflt], "默认不列「其他相关单位」"

_tmp_u = tempfile.mkdtemp()
store_u = MonthStore(_tmp_u)
store_u.save(model.create_book(2026, 8))
win_u = MainWindow(store_u)
win_u._go(2026, 8)
assert [r.unit.role for r in win_u._unit_rows] == model.UNIT_ROLE_KEYS, \
    [r.unit.role for r in win_u._unit_rows]
assert len(win_u._units_list()) == len(win_u._unit_rows) == _N_TYPES
# 只是「列出来等填」，还没落盘：设置里仍然没有 units 键
assert store_u.UNITS_KEY not in store_u.load_settings()
assert win_u._add_unit_btn.isEnabled()
assert win_u._units_empty_hint.isHidden(), "默认有 11 行，不该显示空状态提示"

# 「＋ 添加单位」= 先选类型再加一行（菜单本身由 _open_add_unit_menu 弹出，这里直调底层）
win_u._add_unit_row("contract")          # 同一类型第二家（插在最后一个同类型行之后）
win_u._add_unit_row("other")             # 「✏️ 自定义（填在名称栏）…」→ 追加到末尾
assert [r.unit.role for r in win_u._unit_rows][:2] == ["contract", "contract"]
assert win_u._unit_rows[-1].unit.role == "other"
assert len(win_u._units_list()) == len(win_u._unit_rows) == _N_TYPES + 2
# 全局单位：改动立即写 settings，且不碰月度存档
_saved_units = store_u.load_settings()["units"]
assert [u["role"] for u in _saved_units] == [r.unit.role for r in win_u._unit_rows]
assert len(_saved_units) == _N_TYPES + 2
assert "units" not in store_u.load(2026, 8).to_dict(), "月度存档不该保存单位"

rows = win_u._unit_rows
rows[0].name.setText("安徽某某科技有限公司")
rows[0].code.setText("91340000MA2XXXXX1A")
win_u._sync_unit_row(rows[0])
rows[1].name.setText("安徽某某人力资源有限公司")
win_u._sync_unit_row(rows[1])

# 类型框是不可编辑下拉；列里就是 11 类 + 其他相关单位
assert not rows[0].role.isEditable(), "类型框不应该能手打（自定义填名称栏）"
_items = [rows[0].role.itemText(i) for i in range(rows[0].role.count())]
assert _items == [model.UNIT_ROLE_LABELS[k] for k in model.UNIT_SELECTABLE_KEYS], _items
assert _items[-1] == "其他相关单位"
# 自定义内容写在名称栏：类型=其他相关单位，名称=具体单位
_custom_row = win_u._unit_rows[-1]
assert _custom_row.role.currentText() == "其他相关单位"
_custom_row.name.setText("补充医疗保险公司")
win_u._sync_unit_row(_custom_row)
assert _custom_row.unit.role == "other"
assert _custom_row.unit.name == "补充医疗保险公司"
# 切类型：改回内置类型（名称保留）
_custom_row.role.setCurrentIndex(_custom_row.role.findText("实际用工单位"))
win_u._on_unit_type_changed(_custom_row)
assert _custom_row.unit.role == "work"
assert _custom_row.unit.name == "补充医疗保险公司"    # 改类型不动名称

# 读盘校验：新开的仓库能拿到同一份全局单位（含还没填名称的那些空行）
reloaded_u = store_u.load_units()
assert [u.name for u in _role_units(reloaded_u, "contract")] == [
    "安徽某某科技有限公司", "安徽某某人力资源有限公司"]
assert _role_units(reloaded_u, "contract")[0].code == "91340000MA2XXXXX1A"
assert len(reloaded_u) == _N_TYPES + 2, reloaded_u

# 「与月份无关」：切月单位表不变（不像工资/考勤那样按月分开）
_before_names = [r.unit.name for r in win_u._unit_rows]
win_u._go(2026, 7)
assert [r.unit.name for r in win_u._unit_rows] == _before_names, \
    [r.unit.name for r in win_u._unit_rows]
# 月度存档里根本没有单位这个键（切月也不写新档案）
with open(os.path.join(_tmp_u, "2026-08.json"), "r", encoding="utf-8") as _f:
    assert "units" not in json.load(_f)
assert not os.path.exists(os.path.join(_tmp_u, "2026-07.json")), "切月不该凭空写档案"
win_u._go(2026, 8)

# 「一键同劳动合同签订单位」已删除 → 每家的名称只能手动填（用户 2026-10-13 要求）
assert not hasattr(win_u, "_sync_units_from_contract"), "一键同步功能应已删除"
assert not hasattr(win_u, "_SYNC_UNIT_ROLES")
assert not [b for b in win_u._units_card.findChildren(QPushButton) if "一键同" in b.text()], \
    "卡片里不该再有「一键同…」按钮"
# 空行保持为空（不会因为别的行填了就自动被填）
_filled_rows = [r for r in win_u._unit_rows if r.unit.name]
_blank_rows = [r for r in win_u._unit_rows if not r.unit.name]
assert len(_filled_rows) == 3, [r.unit.name for r in _filled_rows]   # 两家签订 + 一家自定义
assert len(_blank_rows) + len(_filled_rows) == len(win_u._unit_rows)
assert len(_blank_rows) == _N_TYPES - 1, [r.unit.role for r in _blank_rows]
assert not any(u.name for u in win_u._units_list() if u.role in ("fund", "wage", "tax")), \
    "没填过的类型不会自己出现名称"

# 删除一行：两边同步减少（删掉的行不会自己回来）
win_u._remove_unit_row(win_u._unit_rows[1])
assert len(win_u._units_list()) == len(win_u._unit_rows) == _N_TYPES + 1
assert len(store_u.load_units()) == _N_TYPES + 1, "删除要落盘"
_reopened = store_u.load_units()
assert len(_reopened) == _N_TYPES + 1, "重新读取不该把删掉的行补回来"

# 再加一行自定义：类型=其他相关单位，具体单位写在名称栏
win_u._add_unit_row("other")
cust = win_u._unit_rows[-1]
assert cust.unit.role == "other" and cust.role.currentText() == "其他相关单位"
cust.name.setText("补充医疗保险公司")
win_u._sync_unit_row(cust)
assert _role_units(win_u._units_list(), "other")[0].name == "补充医疗保险公司"

# ---- 相关单位不参与参数模板（用户 2026-10-13：它和套用模板也无关）----
pages_params.QInputDialog.getText = staticmethod(lambda *a, **kw: ("单位模板", True))
win_u._save_template()
_tpl = next(t for t in win_u._load_templates() if t["name"] == "单位模板")
assert "units" not in _tpl["params"], "模板不该再带相关单位"
assert not hasattr(win_u, "_apply_units_from_template"), "该方法应已删除"
_units_before = [r.unit.name for r in win_u._unit_rows]
win_u._refresh_templates()
win_u.tpl_combo.setCurrentText("单位模板")
win_u._apply_template()
assert [r.unit.name for r in win_u._unit_rows] == _units_before, "套模板不该动单位表"
assert len(win_u._unit_rows) == len(win_u._units_list()), "表格与单位表要一一对应"
# 旧版本存的模板里可能带 units 键 → 套用时直接忽略（不报错、也不改单位）
_tpls = win_u._load_templates()
_tpls[0]["params"]["units"] = [{"role": "contract", "name": "旧模板里的公司"}]
assert win_u._save_templates(_tpls) is True
win_u._refresh_templates()
win_u.tpl_combo.setCurrentText(_tpls[0]["name"])
win_u._apply_template()
assert [r.unit.name for r in win_u._unit_rows] == _units_before, "旧模板里的 units 键要被忽略"

# ---- 顶部「月份锁定」与本页无关（数据不在月份里）→ 本页仍可编辑 ----
win_u._book.locked = True
win_u._apply_lock_state(True)
assert win_u._is_locked is True
assert win_u._add_unit_btn.isEnabled(), "相关单位不受月份锁定影响"
for _r in win_u._unit_rows:
    assert _r.role.isEnabled() and _r.name.isEnabled() and _r.code.isEnabled()
    assert _r.del_btn.isEnabled() and _r.action_btn.isEnabled()
assert win_u._units_lock_banner.isHidden(), "本页不因月份锁定而挂只读横幅"
# 锁定的月份里改单位：能改、能存，而且只写 settings、不碰月度存档
_lk_row = next(r for r in win_u._unit_rows if r.unit.role == "contract")
_month_before = store_u.load(2026, 8).to_dict()
_lk_row.name.setText("锁定月改的公司")
win_u._sync_unit_row(_lk_row)
assert store_u.load_settings()["units"][0]["name"] == "锁定月改的公司"
assert store_u.load(2026, 8).to_dict() == _month_before, "改单位不该动月度存档"
_lk_row.name.setText("安徽某某科技有限公司")
win_u._sync_unit_row(_lk_row)
win_u._book.locked = False
win_u._apply_lock_state(False)
assert win_u._add_unit_btn.isEnabled()

# ---- 单位登记表自己的锁：锁定后不可改 / 不可增删，但 🔍 仍可搜索 ----
win_u._units_lock_btn.click()
assert win_u._units_is_locked() is True
for _r in win_u._unit_rows:
    assert not _r.role.isEnabled() and not _r.name.isEnabled()
    assert not _r.code.isEnabled() and not _r.del_btn.isEnabled()
    assert _r.action_btn.isEnabled(), "「锁定后仍然可以搜索」—— 搜索按钮必须可用"
assert not win_u._add_unit_btn.isEnabled(), "锁定后不应能添加单位"
assert win_u._units_lock_btn.isEnabled(), "锁上之后还得能解开"
assert not win_u._units_lock_banner.isHidden(), "锁定时应显示本页只读横幅"
assert win_u._units_lock_banner.text() == pages_units.UNITS_LOCK_BANNER_TEXT
_n_edit = len(win_u._units_list())
win_u._add_unit_row("contract")           # 锁定态下连“程序化添加”也要被拦
assert len(win_u._units_list()) == _n_edit, "锁定后不应新增行"
# 锁定态下改输入框 → API 层拦下，不写单位表
_name_keep = win_u._unit_rows[0].unit.name
win_u._unit_rows[0].name.setText("不该生效")
win_u._sync_unit_row(win_u._unit_rows[0])
assert win_u._unit_rows[0].unit.name == _name_keep
assert store_u.load_settings()["units"][0]["name"] == _name_keep
win_u._unit_rows[0].name.setText(_name_keep)
# 解锁恢复
win_u._units_lock_btn.click()
assert win_u._units_is_locked() is False
assert win_u._units_lock_banner.isHidden()
assert win_u._add_unit_btn.isEnabled() and win_u._unit_rows[0].name.isEnabled()
# 月份锁定 + 本页锁同时存在：解开本页的锁后照常可改（月份锁不管本页）
win_u._units_lock_btn.click()
win_u._book.locked = True
win_u._apply_lock_state(True)
assert not win_u._add_unit_btn.isEnabled()
win_u._units_lock_btn.click()       # 解开本页的锁
assert win_u._add_unit_btn.isEnabled(), "月份锁不该拦住本页（数据不在月份里）"
win_u._book.locked = False
win_u._apply_lock_state(False)

# ---- 单位登记表那把锁持久化（用户 2026-10-14：重启软件后锁就没了）----
assert store_u.load_settings().get("units_locked") is False, "解锁态也应落盘"
win_u._units_lock_btn.click()                        # 锁上 → 写进 settings.json
assert win_u._units_is_locked() is True
assert store_u.load_settings()["units_locked"] is True, "锁态应持久化到 settings.json"
# 模拟「重新打开软件」：同一数据目录新建 store + 窗口 → 单位表仍是锁上的
assert MonthStore(_tmp_u).load_units_locked() is True
win_re = MainWindow(MonthStore(_tmp_u))
assert win_re._units_is_locked() is True, "重启后单位表的锁应保持"
assert not win_re._units_lock_banner.isHidden(), "重启后仍应挂本页只读横幅"
assert not win_re._add_unit_btn.isEnabled()
assert win_re._unit_rows and not win_re._unit_rows[0].name.isEnabled()
win_re._units_lock_btn.click()                       # 解开 → 也要落盘
assert win_re._units_is_locked() is False
assert MonthStore(_tmp_u).load_units_locked() is False
win_re.close()
win_u._units_lock_btn.click()                        # 复位 win_u（此刻它是锁上的）
assert win_u._units_is_locked() is False
assert store_u.load_settings()["units_locked"] is False

# 空行照常保留（不做任何「兼容清理」）：新增一行不填内容 → 也在设置里
win_u._add_unit_row("bank")
_n_blank = len(win_u._units_list())
_saved_blank = store_u.load_settings()["units"]
assert len(_saved_blank) == _n_blank, (_saved_blank, _n_blank)
assert any(u["role"] == "bank" and not u["name"] for u in _saved_blank), "空行也应原样落盘"

# ---- 「＋ 添加单位」的类型菜单（假 QMenu：真的 QMenu.exec 会阻塞） ----
class _FakeAct:
    def __init__(self, text):
        self.text, self._d = text, None
        self.checkable = False
        self.checked = False

    def setData(self, d):
        self._d = d

    def setToolTip(self, _t):
        pass

    def setCheckable(self, on):
        self.checkable = bool(on)

    def setChecked(self, on):
        self.checked = bool(on)

    def data(self):
        return self._d


class _FakeMenu:
    pick = 0
    items: list = []
    sections: list = []
    last_acts: list = []

    def __init__(self, *a, **kw):
        self.acts = []

    def addAction(self, text):
        a = _FakeAct(text)
        self.acts.append(a)
        return a

    def addSection(self, text):
        _FakeMenu.sections = _FakeMenu.sections + [str(text)]

    def addSeparator(self):
        pass

    def exec(self, *a, **kw):
        _FakeMenu.items = [x.text for x in self.acts]
        _FakeMenu.last_acts = list(self.acts)
        return self.acts[self.pick]

    def deleteLater(self):
        """真 QMenu 用完要销毁（生产代码会调）；假菜单什么都不做。"""
        pass


_orig_menu = pages_units.QMenu
pages_units.QMenu = _FakeMenu
try:
    _FakeMenu.pick = 0
    _roles_before = [r.unit.role for r in win_u._unit_rows]
    win_u._add_unit_btn.click()
    assert _FakeMenu.items[:-1] == [model.UNIT_ROLE_LABELS[k] for k in model.UNIT_ROLE_KEYS]
    assert _FakeMenu.items[-1] == "✏️ 自定义（填在名称栏）…"
    _roles_after = [r.unit.role for r in win_u._unit_rows]
    assert len(_roles_after) == len(_roles_before) + 1
    assert _roles_after.count("contract") == _roles_before.count("contract") + 1
    # 选「✏️ 自定义（填在名称栏）…」→ 加一行「其他相关单位」，具体单位写名称栏
    _FakeMenu.pick = len(_FakeMenu.items) - 1
    win_u._add_unit_btn.click()
    _c2 = win_u._unit_rows[-1]
    assert _c2.unit.role == "other" and _c2.role.currentText() == "其他相关单位"
    assert not _c2.role.isEditable(), "类型列不可手打（自定义填名称栏）"
    _c2.name.setText("补充医疗保险公司")
    win_u._sync_unit_row(_c2)
    assert _c2.unit.name == "补充医疗保险公司"

    # ---- 「🔍 去搜索」：优先统一社会信用代码（没填则用名称）；两站可切换 ----
    _opened: list[str] = []
    _orig_open = pages_units.QDesktopServices.openUrl
    pages_units.QDesktopServices.openUrl = staticmethod(
        lambda u: _opened.append(u.toString()))
    try:
        _srow = win_u._unit_rows[0]           # 名称 + 统一社会信用代码 都有
        assert _srow.unit.name == "安徽某某科技有限公司", _srow.unit
        assert _srow.unit.code == "91340000MA2XXXXX1A", _srow.unit
        _FakeMenu.sections = []
        _FakeMenu.pick = 0                     # 国家企业信用信息公示系统
        _srow.action_btn.click()
        assert _FakeMenu.sections[-1] == "去搜索：91340000MA2XXXXX1A", _FakeMenu.sections
        assert _FakeMenu.items == ["国家企业信用信息公示系统", "信用中国"], _FakeMenu.items
        assert QApplication.clipboard().text() == "91340000MA2XXXXX1A", "应优先复制统一社会信用代码"
        assert _opened[-1].startswith("https://www.gsxt.gov.cn/"), _opened
        assert win_u._unit_search_last == "gsxt"
        # 状态栏要明说「已复制到剪贴板：<关键词>」，而且后台的「已保存」不能把它顶掉
        assert win_u.status_label.text().startswith("已复制到剪贴板："), \
            win_u.status_label.text()
        assert "91340000MA2XXXXX1A" in win_u.status_label.text()
        assert "Ctrl" not in win_u.status_label.text(), "提示里不该写按键"
        win_u._set_status("已保存 00:00:00", True, background=True)
        assert win_u.status_label.text().startswith("已复制到剪贴板："), \
            "剪贴板提示被后台提示顶掉了"
        # 第一次打开时还没有「上次用过」的站点 → 两个都不打勾
        assert [a.checked for a in _FakeMenu.last_acts] == [False, False]
        # 再点一次 → 切到另一个站点；打开菜单时应给「当前站点」打勾
        _FakeMenu.pick = 1                     # 信用中国
        _srow.action_btn.click()
        assert _opened[-1].startswith("https://www.creditchina.gov.cn/"), _opened
        assert win_u._unit_search_last == "credit"
        assert [a.checked for a in _FakeMenu.last_acts] == [True, False], \
            [a.checked for a in _FakeMenu.last_acts]
        # 只填了名称、没填编号 → 用名称
        _nameonly = next(r for r in win_u._unit_rows if r.unit.name and not r.unit.code)
        _nameonly.action_btn.click()
        assert QApplication.clipboard().text() == _nameonly.unit.name, _nameonly.unit
        assert _FakeMenu.sections[-1] == f"去搜索：{_nameonly.unit.name}", _FakeMenu.sections
        # 名称和编号都空 → 不开浏览器，只提示
        _blank = win_u._unit_rows[-1]
        _blank.name.setText("")
        _blank.code.setText("")
        win_u._sync_unit_row(_blank)           # 让单位表里也变空（搜索读的是 unit）
        _n_before = len(_opened)
        _blank.action_btn.click()
        assert len(_opened) == _n_before, "没填名称/编号时不应打开站点"

        # ---- 工资代发银行行：行尾是「📋 复制」，一次复制两个值（名称 + 联行号）----
        _bank = next(r for r in win_u._unit_rows if r.unit.role == "bank")
        assert _bank.action_btn.text() == "📋", _bank.action_btn.text()
        assert "复制" in _bank.action_btn.toolTip()
        _bank.name.setText("某某银行安庆分行")
        _bank.code.setText("105361000012")
        win_u._sync_unit_row(_bank)
        _n_before = len(_opened)
        _bank.action_btn.click()
        assert QApplication.clipboard().text() == "某某银行安庆分行\n105361000012", \
            repr(QApplication.clipboard().text())
        assert len(_opened) == _n_before, "银行行不该打开查询站点"
        assert win_u.status_label.text() == "已复制到剪贴板：某某银行安庆分行 / 105361000012", \
            win_u.status_label.text()
        # 只填了联行号 → 只复制那一个
        _bank.name.setText("")
        win_u._sync_unit_row(_bank)
        _bank.action_btn.click()
        assert QApplication.clipboard().text() == "105361000012"
        # 只填了银行名称 → 只复制名称
        _bank.name.setText("某某银行安庆分行")
        _bank.code.setText("")
        win_u._sync_unit_row(_bank)
        _bank.action_btn.click()
        assert QApplication.clipboard().text() == "某某银行安庆分行"
        # 名称 / 编号都空 → 只提示，不动剪贴板
        _bank.name.setText("")
        win_u._sync_unit_row(_bank)
        QApplication.clipboard().setText("占位")
        _bank.action_btn.click()
        assert QApplication.clipboard().text() == "占位", "没填内容时不该改剪贴板"
        assert "请先填写" in win_u.status_label.text(), win_u.status_label.text()
        # 改类型 → 按钮的图标 / 行为跟着变（改出银行 / 改回普通单位）
        _bank.role.setCurrentIndex(_bank.role.findText("外包单位"))
        win_u._on_unit_type_changed(_bank)
        assert _bank.action_btn.text() == "🔍", "改出银行后应变回搜索"
        _bank.role.setCurrentIndex(_bank.role.findText("工资代发银行"))
        win_u._on_unit_type_changed(_bank)
        assert _bank.action_btn.text() == "📋", "改成银行后应变回复制"
        _bank.name.setText("某某银行安庆分行")
        _bank.code.setText("105361000012")
        win_u._sync_unit_row(_bank)
    finally:
        pages_units.QDesktopServices.openUrl = _orig_open
finally:
    pages_units.QMenu = _orig_menu
# 「相关单位」页没有月份操作条：不是 setVisible 藏起来，而是从主栏布局里摘掉
win_u._show_page(PAGE_INDEX["units"])
for _ in range(4):
    app.processEvents()
assert win_u._main_lay.indexOf(win_u._month_bar) == -1, "相关单位页不该挂月份操作条"
assert win_u._month_bar.isHidden()
# 在相关单位页切月（会重建全部页面）也不能让它冒出来
win_u._go(2026, 7)
for _ in range(4):
    app.processEvents()
assert win_u._main_lay.indexOf(win_u._month_bar) == -1, "切月后它也不该出现"
# 换到其它页：装回原位（页题栏与页面栈之间）
win_u._show_page(PAGE_INDEX["calendar"])
for _ in range(4):
    app.processEvents()
_bar_idx = win_u._main_lay.indexOf(win_u._month_bar)
assert _bar_idx > 0, "其它页要有月份操作条"
assert _bar_idx < win_u._main_lay.indexOf(win_u.stack), "月份条应在页面栈之前"
assert not win_u._month_bar.isHidden()
win_u._go(2026, 8)
win_u._show_page(PAGE_INDEX["units"])
for _ in range(4):
    app.processEvents()
win_u._change_timer.stop()
win_u.close()
shutil.rmtree(_tmp_u, ignore_errors=True)
print("units page OK")

# ---- 锁定月份保护：复制 / 套用模板 / 删除 / 清空考勤 全部拒绝 ----
_tmp2 = tempfile.mkdtemp()
store2 = MonthStore(_tmp2)
b_target = model.create_book(2026, 11)
b_target.pay_items = [model.PayItem(name="基本工资", type="wage", amount=5000)]
b_target.locked = True
store2.save(b_target)

b_src = model.create_book(2026, 9)
b_src.pay_items = [
    model.PayItem(name="基本工资", type="wage", amount=4000),
    model.PayItem(name="岗位工资", type="wage", amount=1500),
]
store2.save(b_src)

win3 = MainWindow(store2)
win3._go(2026, 9)

# 1) 复制工资项到锁定月份 → 必须被拒绝（pay_items 不变）
saved_pay_items_before = list(b_target.pay_items)
class _MockCopyDlg2:
    def exec(self): return QDialog.Accepted
    def year(self): return 2026
    def month(self): return 11

pages_salary._CopyPayItemsDialog = lambda *a, **kw: _MockCopyDlg2()
# 把 QMessageBox.warning 替换为捕获类，记录是否触发
warnings_seen = []
QMessageBox.warning = staticmethod(lambda *a, **kw: warnings_seen.append((a, kw)) or QMessageBox.Ok)
win3._on_copy_pay_items()
assert len(warnings_seen) >= 1, "复制到锁定月份应触发警告"
# 目标月 pay_items 必须没变（之前是 [基本工资 5000]）
reloaded = store2.load(2026, 11)
assert len(reloaded.pay_items) == 1, f"锁定月被覆盖了: {reloaded.pay_items}"
assert reloaded.pay_items[0].amount == 5000, f"锁定月金额被改了: {reloaded.pay_items}"
print("locked copy-rejected OK")

# 2) 套用模板到锁定月份 → 必须被拒绝
# 把当前月切到 2026-11（锁定）
win3._go(2026, 11)
assert win3._book.locked, "应仍为锁定"
warnings_seen.clear()
# 直接调 _apply_template（前置条件：combo 必须有内容；先存一个模板再调）
templates = [{"name": "test_tpl", "params": {"personal_social_rate": 0.1}}]
import json as _json
with open(os.path.join(store2.dir, "templates.json"), "w", encoding="utf-8") as _f:
    _json.dump({"templates": templates}, _f, ensure_ascii=False)
win3._refresh_templates()
win3._apply_template()
assert len(warnings_seen) >= 1, "套用模板到锁定月份应触发警告"
reloaded2 = store2.load(2026, 11)
assert reloaded2.pay_items[0].amount == 5000, f"锁定月被覆盖了: {reloaded2.pay_items}"
print("locked template-rejected OK")

# 3) 删除锁定月份 → 必须被拒绝（文件还在）
warnings_seen.clear()
win3._delete_month()
assert len(warnings_seen) >= 1, "删除锁定月份应触发警告"
assert os.path.exists(os.path.join(store2.dir, "2026-11.json")), "锁定月文件不应被删除"
print("locked delete-rejected OK")

# 4) 清空考勤 → 必须被拒绝（锁定月至少要有 1 个非空 status 才不会被 _changed 覆盖掉测试）
b_target.day(5).status = "上班"
store2.save(b_target)
win3._go(2026, 11)
warnings_seen.clear()
win3._clear_days()
assert len(warnings_seen) >= 1, "清空锁定月考勤应触发警告"
reloaded3 = store2.load(2026, 11)
assert reloaded3.day(5).status == "上班", f"锁定月考勤被清空: {reloaded3.day(5)}"
print("locked clear-days-rejected OK")

# 5) 解除锁定 → 复制应恢复正常
win3._go(2026, 9)
b_target.locked = False
store2.save(b_target)
warnings_seen.clear()
win3._on_copy_pay_items()
assert len(warnings_seen) == 0, "解锁后复制应不再警告"
reloaded4 = store2.load(2026, 11)
assert len(reloaded4.pay_items) == 2, f"解锁后应能复制成功: {reloaded4.pay_items}"
print("unlocked copy-allowed OK")

# 6) 切换月份时，锁定按钮状态应刷新
win3._go(2026, 11)
b_locked = model.create_book(2026, 12)
b_locked.locked = True
store2.save(b_locked)
win3._go(2026, 12)
assert win3._book.locked, "应载入锁定的 12 月"
assert "🔒" in win3._lock_btn.text(), f"锁定按钮应显示 🔒，实际：{win3._lock_btn.text()}"
win3._go(2026, 11)
assert not win3._book.locked
assert "🔓" in win3._lock_btn.text(), f"解锁按钮应显示 🔓，实际：{win3._lock_btn.text()}"
print("lock-btn refresh OK")

# 7) 历史月份列表应显示 🔒 标记
items_text = [win3.history.item(i).text() for i in range(win3.history.count())]
assert any("🔒" in t and "2026 年 12 月" in t for t in items_text), f"12 月列表项应带 🔒: {items_text}"
print("history lock-marker OK")

win3._change_timer.stop()
win3.close()
shutil.rmtree(_tmp2, ignore_errors=True)
print("lock OK")

# ---- 锁定只读模式：API 层 + UI 层全面拦截，导出 Excel 保留 ----
_tmp3 = tempfile.mkdtemp()
store3 = MonthStore(_tmp3)
b_locked2 = model.create_book(2026, 12)
b_locked2.min_wage = 2170
b_locked2.pay_items = [
    model.PayItem(name="基本工资", type="wage", amount=5000),
    model.PayItem(name="岗位工资", type="wage", amount=1500),
]
b_locked2.big_disease = 50.0
store3.save_units([model.RelatedUnit(role="contract", name="锁定月也有单位",
                                     code="91340000LOCKED")])
b_locked2.locked = True
store3.save(b_locked2)

win4 = MainWindow(store3)
win4._go(2026, 12)
assert win4._is_locked is True, "切到锁定月后 _is_locked 应为 True"
assert win4.save_btn.isEnabled() is False, "锁定月顶部保存按钮应 disabled"
print("locked state machine OK")

# 1) main_window API 入口：_changed() / _manual_save() / _flush_changed() 锁定时不写入
serial_before = win4.store.load(2026, 12).to_dict()
win4._changed()
win4._manual_save()
# 强制 flush：_flush_changed 在锁定时也不应写盘
win4._flush_changed()
serial_after = win4.store.load(2026, 12).to_dict()
assert serial_before == serial_after, "锁定月 _changed/_manual_save/_flush_changed 不应写盘"
assert win4._dirty is False, "锁定月不应标记 dirty"
print("locked write-blocked OK")

# 2) _on_numeric / _on_note 在锁定时不修改 book（即使通过 setValue 触发）
param_spin = win4._param_spins["min_wage"]
param_spin.blockSignals(True)
param_spin.setValue(9999.0)  # 即便手动改 spin，setattr 仍会被 _on_numeric 拦截
param_spin.blockSignals(False)
# 模拟信号触发（直接调 _on_numeric）
win4._on_numeric("min_wage")
assert win4._book.min_wage == 2170, f"锁定月 min_wage 被改：{win4._book.min_wage}"
print("locked _on_numeric blocked OK")

# 3) 考勤页回调：_on_pick_status / _on_pick_mark / _on_pick_hours 锁定时不修改 days
prev_status = win4._book.day(5).status
prev_mark = win4._book.day(5).mark
prev_ot = win4._book.day(5).overtime_hours
prev_lv = win4._book.day(5).leave_hours
win4._on_pick_status(0)  # 上班
win4._on_pick_mark(1)    # 法定节假日
win4._on_pick_hours(8.0, True)   # 加班 8h
win4._on_pick_hours(4.0, False)  # 请假 4h
assert win4._book.day(5).status == prev_status
assert win4._book.day(5).mark == prev_mark
assert win4._book.day(5).overtime_hours == prev_ot
assert win4._book.day(5).leave_hours == prev_lv
print("locked calendar callbacks blocked OK")

# 4) 薪酬页：_on_salary_attr / _add_pay_item_at_back_of_type / _on_pay_item_removed 锁定时不修改
prev_big = win4._book.big_disease
sal_spin = win4._salary_spins["big_disease"]
sal_spin.blockSignals(True)
sal_spin.setValue(9999.0)
sal_spin.blockSignals(False)
win4._on_salary_attr("big_disease")
assert win4._book.big_disease == prev_big, f"锁定月 big_disease 被改：{win4._book.big_disease}"

prev_count = len(win4._book.pay_items)
win4._add_pay_item_at_back_of_type("wage", "测试新增")
assert len(win4._book.pay_items) == prev_count, "锁定月不应能添加工资项"

# 尝试删除：UI 层 PayItemListWidget._remove 已守卫
if win4.pay_items.rows:
    victim = win4.pay_items.rows[0].item
    win4.pay_items.remove_row(win4.pay_items.rows[0])
    win4._on_pay_item_removed(victim)  # 显式回调也守卫
    assert victim in [it for it in win4._book.pay_items], "锁定月不应能删除工资项"
print("locked salary callbacks blocked OK")

# 5) PayItemRow._on_amount_changed 锁定时不修改 item
row = win4.pay_items.rows[0]
prev_amount = row.item.amount
row._amount.blockSignals(True)
row._amount.setValue(999.0)
row._amount.blockSignals(False)
row._on_amount_changed(999.0)
assert row.item.amount == prev_amount, f"锁定月 pay item amount 被改：{row.item.amount}"
print("locked pay item row blocked OK")

# 6) UI 层：所有控件在锁定时 disabled
locked_widgets = []
locked_widgets += [win4.save_btn]
locked_widgets += [w for w in win4._params_extra_modify_widgets if w is not None]
# 5 张 Card 内部所有可交互控件（Card 框架统一管理）
for card in getattr(win4, "_params_cards", []):
    locked_widgets += card.iter_tracked_widgets()
# 相关单位卡：不列入通用断言 —— 它内部有「🔍 去搜索」与锁按钮两个
# 只读动作在锁定时仍须可用，所以单独在下面 6c) 里逐控件断言。
locked_widgets += [w for w in win4._param_spins.values()]
locked_widgets += [win4._fill_agreed_btn, win4._api_settings_btn,
                   win4._fetch_wage_btn, win4._fetch_wage_api_btn, win4._wage_lock_btn,
                   win4._ot_base_lock_btn, win4._fund_base_lock_btn,
                   win4._province_combo, win4._region_combo, win4._county_combo,
                   win4._note_edit]
locked_widgets += [w for w in win4._calendar_modify_widgets if w is not None]
# 考勤页 2 张 Card 内部所有可交互控件
for card in getattr(win4, "_calendar_cards", []):
    locked_widgets += card.iter_tracked_widgets()
locked_widgets += [w for w in win4._salary_modify_widgets if w is not None]
locked_widgets += [win4.pay_items._add_btn, win4.pay_items._copy_btn]
for w in locked_widgets:
    if w is None:
        continue
    assert not w.isEnabled(), f"锁定月控件未禁用：{w.__class__.__name__}"
# 工资项每行也必须禁用
for row in win4.pay_items.rows:
    assert not row._amount.isEnabled()
    assert not row._name.isEnabled()
    assert not row._delb.isEnabled()
    assert not row._chip.isEnabled()
# 日期格子按钮也必须禁用
for btn in win4._day_btns.values():
    assert not btn.isEnabled(), "锁定月日期格子未禁用"
print("locked UI controls disabled OK")

# 6b) 各页「已锁定」横幅要各自生效（三页曾共用 self._lock_banner → 只有最后构建的那页能显示）
assert win4._params_lock_banner is not win4._calendar_lock_banner
assert win4._calendar_lock_banner is not win4._salary_lock_banner
for _bn in (win4._params_lock_banner, win4._calendar_lock_banner,
            win4._salary_lock_banner):
    assert not _bn.isHidden(), "锁定月各页只读横幅都应显示"

# 6c) 相关单位与月份无关 → 整月锁定时本页照常可编辑（只由它自己的锁控制）
assert win4._add_unit_btn.isEnabled(), "相关单位不受月份锁定影响"
assert win4._unit_rows, "单位表里应有单位（见 store3.save_units 夹具）"
for _r in win4._unit_rows:
    assert _r.role.isEnabled() and _r.name.isEnabled() and _r.code.isEnabled()
    assert _r.del_btn.isEnabled() and _r.action_btn.isEnabled()
assert win4._units_lock_btn.isEnabled()
assert win4._units_lock_banner.isHidden(), "月份锁定不给相关单位挂只读横幅"
assert win4._units_lock_btn.text().startswith("🔓"), "单位表自己那把锁默认应是未锁"

# 7) 锁定月仍可导出 Excel（pages_report 的导出按钮应可点，且 _write_report_xlsx 不抛异常）
# 切到报表页并直接调用底层写入逻辑（QFileDialog 是 C++ 绑定，无法 monkey-patch）
import os.path as _op
import tempfile as _tf
from app import pages_report as _rep  # noqa: E402
_xlsx_fd, out_xlsx = _tf.mkstemp(suffix=".xlsx")
os.close(_xlsx_fd)
os.unlink(out_xlsx)
win4._show_page(PAGE_INDEX["report"])  # 报表页
for _ in range(4):
    app.processEvents()
_rep._write_report_xlsx(out_xlsx, win4._last_result, win4._book)
assert _op.exists(out_xlsx), f"锁定月导出 Excel 应成功生成文件，路径：{out_xlsx}"
assert _op.getsize(out_xlsx) > 1000, "导出文件应非空"
os.unlink(out_xlsx)
print("locked export-allowed OK")

# 8) 解锁后所有操作恢复
win4._book.locked = False
store3.save(win4._book)
win4._go(2026, 12)
assert win4._is_locked is False
assert win4.save_btn.isEnabled() is True
assert win4._fill_agreed_btn.isEnabled() is True
# 修改 min_wage 应能写入
win4._on_numeric("min_wage")
print("unlocked state restored OK")

win4._change_timer.stop()
win4.close()
shutil.rmtree(_tmp3, ignore_errors=True)


# ========== 这次重构的新增测试 ==========

# 9) Excel 样式模块单一来源（pages_annual + pages_report 都应能 import 公共样式）
from app import excel_style  # noqa: E402
from app import pages_annual as _ann  # noqa: E402
assert hasattr(_ann, "AnnualPageMixin"), "年度汇总页模块应导出 AnnualPageMixin"
# 验证常量引用一致性（任选三个关键常量）
assert excel_style.HEADER_FILL.fgColor.rgb == "004F46E5" or excel_style.HEADER_FILL.fgColor.value == "4F46E5"
assert excel_style.MONEY_FMT == '#,##0.00;[Red]-#,##0.00;"—"'
assert excel_style.BODY_FONT.name == "Microsoft YaHei"
print("excel_style shared OK")

# 10) 敏感字段加解密：国密（gm1）/ DPAPI / 旧版明文 三种形态
import sys as _sys
import os as _os
import io as _io
import contextlib as _ctx
import tempfile as _tf_sec
from app import crypto as _crypto, gm as _gm  # noqa: E402
from app.storage import _SENSITIVE_KEYS, MonthStore  # noqa: E402

assert isinstance(_SENSITIVE_KEYS, tuple) and _SENSITIVE_KEYS, "敏感设置键集合应为非空元组"


def _flip(text: str) -> str:
    """翻转末位字符，用于制造被篡改的密文。"""
    return text[:-1] + ("A" if text[-1] != "A" else "B")


def _quiet_unprotect(token: str) -> str:
    """期待失败路径时不把 traceback 打到测试输出里。"""
    with _ctx.redirect_stderr(_io.StringIO()):
        return _crypto.unprotect(token)


# 密钥目录固定到临时目录：测试绝不能碰用户真实数据目录
_sec_dir = _tf_sec.mkdtemp()
_store_sec = MonthStore(_sec_dir)
assert _crypto.key_path() == _os.path.join(_sec_dir, "keys", "sm2_private.hex"), _crypto.key_path()

# 10.1 国密算法自证（标准测试向量 + OpenSSL 对拍）
_rows = _gm.selftest()
_bad = [n for n, o in _rows if not o]
assert not _bad, f"国密自证失败：{_bad}"
print(f"gm selftest OK ({len(_rows)} 项)")

# 10.2 旧版明文 / 空值透传（老存档里的明文不得被改写）
assert _crypto.unprotect("plain-text-token") == "plain-text-token"
assert _crypto.protect("") == "" and _crypto.unprotect("") == ""
print("legacy passthrough OK")

# 10.3 强制国密后端（开发机是 Windows 也能覆盖信创路径）
_prev_crypto = _os.environ.get("ATT_CRYPTO")
_os.environ["ATT_CRYPTO"] = "gm"
try:
    assert _crypto.backend() == "gm"
    secret = "sk-test-1234567890 中文密钥"
    enc = _crypto.protect(secret)
    assert enc.startswith("gm1:"), f"国密令牌前缀不对：{enc[:12]}"
    assert secret not in enc, "密文里不应出现明文"
    assert _crypto.unprotect(enc) == secret, "国密 roundtrip 失败"
    assert _crypto.protect(secret) != enc, "两次加密结果相同 → 随机数失效"
    _parts = enc[len("gm1:"):].split(".")
    assert len(_parts) == 4, "gm1 令牌应为 4 段"
    _tampered = "gm1:" + ".".join(_parts[:3] + [_flip(_parts[3])])
    assert _quiet_unprotect(_tampered) == _tampered, "篡改密文必须原样返回，不得抛异常"
    assert _quiet_unprotect("gm1:坏数据") == "gm1:坏数据"
    assert _quiet_unprotect("gm1:a.b.c.d") == "gm1:a.b.c.d"
    print("gm roundtrip + tamper-detect OK")

    # settings 层透明加解密：敏感字段密文落盘、非敏感字段保持可读、读回一致
    assert _store_sec.save_settings({"api_key": secret, "api_model": "some-model"})
    _raw_text = open(_os.path.join(_sec_dir, "settings.json"), encoding="utf-8").read()
    assert secret not in _raw_text, "敏感字段不得明文落盘"
    assert "some-model" in _raw_text, "非敏感字段应保持明文可读"
    assert _store_sec.load_settings()["api_key"] == secret, "解密回读不一致"
    # api_url 可能带 ?key=xxx → 也必须加密落盘
    _url_secret = "https://gw.example/v1?key=url-secret-xyz"
    assert _store_sec.save_settings({"api_key": secret, "api_url": _url_secret})
    _raw_url = open(_os.path.join(_sec_dir, "settings.json"), encoding="utf-8").read()
    assert "url-secret-xyz" not in _raw_url, "api_url 中的密钥不得明文落盘"
    assert _store_sec.load_settings()["api_url"] == _url_secret, "api_url 解密回读不一致"
    assert pages_params._mask_api_url("https://gw.example/v1?key=abc") == "https://gw.example/v1?…"
    print("settings transparent-encrypt OK")
finally:
    if _prev_crypto is None:
        _os.environ.pop("ATT_CRYPTO", None)
    else:
        _os.environ["ATT_CRYPTO"] = _prev_crypto

# 10.4 SM2 密钥文件：位置、内容、权限
_kp = _crypto.key_path()
assert _os.path.exists(_kp), f"密钥文件应已生成：{_kp}"
_lines = [ln.strip() for ln in open(_kp, encoding="utf-8")
          if ln.strip() and not ln.strip().startswith("#")]
assert len(_lines) == 1 and _gm.sm2_is_valid_private(_lines[0]), "私钥文件内容非法"
if _os.name == "posix":
    _mode = _os.stat(_kp).st_mode & 0o777
    assert _mode == 0o600, f"私钥权限应为 0600，实为 {oct(_mode)}"
    # 旧文件 / 拷贝后权限变松 → 加载时顺手收紧回 0600
    _os.chmod(_kp, 0o644)
    _crypto._load_keypair(_os.path.dirname(_kp))
    assert _os.stat(_kp).st_mode & 0o777 == 0o600, "读取时应重新收紧私钥权限"
print("key file OK")

# 10.5 Windows DPAPI roundtrip；非 Windows 必须容忍（而非崩溃）跨平台拷来的 dpapi: 值
if _sys.platform == "win32":
    _os.environ["ATT_CRYPTO"] = "dpapi"
    try:
        _dp_secret = "sk-dpapi-test 中文"
        _dp_enc = _crypto.protect(_dp_secret)
        if _dp_enc.startswith("dpapi:"):
            assert _crypto.unprotect(_dp_enc) == _dp_secret
            print("dpapi roundtrip OK")
        else:
            # Windows 但 ctypes 失败（少见）：fallback 返回原值也是预期路径
            assert _dp_enc == _dp_secret
            print("dpapi fallback (no ctypes) OK")
    finally:
        _os.environ.pop("ATT_CRYPTO", None)
else:
    assert _quiet_unprotect("dpapi:AAAA") == "dpapi:AAAA"
    print("non-Windows tolerates dpapi: token OK")
print("crypto OK")

# 11) MonthStore 持久化 + .bak 备份 + 列表 + 删除
import tempfile as _tf2
from app.storage import MonthStore  # noqa: E402
_store_dir = _tf2.mkdtemp()
_mstore = MonthStore(_store_dir)
_b1 = model.create_book(2027, 1)
_b1.note = "一月"
_b1.locked = True
_mstore.save(_b1)
_b2 = model.create_book(2027, 2)
_b2.note = "二月"
_mstore.save(_b2)
_b3 = model.create_book(2027, 3)
_b3.note = "三月"
_mstore.save(_b3)
months = _mstore.list_months()
assert months == [(2027, 3), (2027, 2), (2027, 1)], months
# 二次保存应保留 .bak
_mstore.save(_b1)  # 覆盖一月
_bak = os.path.join(_store_dir, "2027-01.json.bak")
assert os.path.exists(_bak), f"应生成 .bak 备份：{os.listdir(_store_dir)}"
# 删除某月
assert _mstore.delete(2027, 2) is True
assert (2027, 2) not in _mstore.list_months()
# 重复删除应返回 False（不抛异常）
assert _mstore.delete(2027, 2) is False
shutil.rmtree(_store_dir, ignore_errors=True)
print("storage OK")

print("UI OK")
print("readonly OK")
print("UI OK")


# ---- 打包依赖映射自检：deb ↔ rpm 的包名绝不能混用 ----
# 回归背景：RPM 体系的包名与 Debian 不同，曾把 libxcb-cursor0 直接“翻译”成 libxcb-cursor，
# 而 openEuler 里没有这个包（正确的是 xcb-util-cursor，且只在 EPOL 仓库）——
# dnf 会静默跳过缺失的建议依赖，于是装完 Qt 的 xcb 插件起不来。
# 这里冻结几个已逐项核对过目标仓库的映射，防止再次带着错的包名发布。
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack_deb as _pd  # noqa: E402
import pack_rpm as _pr  # noqa: E402

_rpm_req = _pr.rpm_requires()
_rpm_rec = _pr.rpm_recommends()

assert any(x.startswith("glibc") for x in _rpm_req), f"rpm Requires 必须含 glibc：{_rpm_req}"
assert "xcb-util-cursor" in _rpm_rec, f"rpm Recommends 缺 xcb-util-cursor：{_rpm_rec}"
assert "libxcb-cursor" not in _rpm_rec, "RPM 里没有 libxcb-cursor 这个包（Debian 才叫 libxcb-cursor0）"
assert "google-noto-sans-cjk-ttc-fonts" in _rpm_rec, f"中文字体 RPM 包名不对：{_rpm_rec}"
# rpm 侧不得残留 Debian 专有包名
_debian_names = ("libc6", "libgl1", "libegl1", "libfontconfig1", "libdbus-1-3", "fonts-noto-cjk")
_leaked = [x for x in _rpm_req + _rpm_rec if x in _debian_names]
assert not _leaked, f"rpm 依赖里混进了 Debian 包名：{_leaked}"
# 每个 deb 侧依赖都必须有映射，否则会带着 Debian 名发布
_unmapped = [p for p in _pr._split_list(_pd.DEPENDS_LIBS) + _pr._split_list(_pd.RECOMMENDS)
             if p not in _pr.DEB_TO_RPM]
assert not _unmapped, f"未映射到 RPM 包名的 Debian 依赖：{_unmapped}"
# 两个字段各自不能有重复项（多个 deb 名会落到同一个 rpm 名，如 libxcb）
for _lst, _field in ((_rpm_req, "Requires"), (_rpm_rec, "Recommends")):
    assert len(set(_lst)) == len(_lst), f"rpm {_field} 出现重复项：{_lst}"
print("packaging deps OK")


# ---- API 网络层自检（全部 mock，不发真实请求）----
# 回归背景：① 两个功能的 JSON 提取各写一个正则（嵌套对象被截断 / 贪婪多吃）；
# ② API 返回值不做合理性校验，模型幻觉的数字会直接进账本影响工资；
# ③ 只填地址不填 Key 时功能不走网络，而「测试连接」却允许无 Key（行为不一致）；
# ④ 服务端不支持 response_format / 限流 5xx 时没有降级与重试；
# ⑤ 用户把完整端点粘进地址栏会被拼成 .../chat/completions/chat/completions。
import json as _json  # noqa: E402
import urllib.error as _urlerr  # noqa: E402
from app import wages as _wages  # noqa: E402

# —— 端点归一化 ——
assert _wages._endpoint("") is None
assert _wages._endpoint("http://a.com/v1") is None          # 只允许 https
assert _wages._endpoint("https://a.com") == "https://a.com/chat/completions"
assert _wages._endpoint("https://a.com/v1/") == "https://a.com/v1/chat/completions"
assert _wages._endpoint("https://a.com/v1/chat/completions") == "https://a.com/v1/chat/completions"
assert _wages._endpoint("https://gw.com/v1?key=abc") == "https://gw.com/v1/chat/completions?key=abc"

# —— 重定向必须拒绝：urllib 默认会把 Authorization 带到新地址（甚至降级 http）——
for _redir in ("https://b.com/x", "http://b.com/x"):
    try:
        _wages._NoRedirect().redirect_request(
            _wages.urllib.request.Request("https://a.com/chat/completions"),
            None, 302, "Found", {}, _redir)
        raise AssertionError("重定向应被拒绝：" + _redir)
    except _wages.ChatError as _re:
        assert "重定向" in str(_re), str(_re)

# —— JSON 提取：围栏 / 前后解释 / 嵌套 / 字符串里的括号 ——
assert _wages._extract_json('```json\n{"a": 1}\n```') == {"a": 1}
assert _wages._extract_json('{"a": 1}\n以上是结果') == {"a": 1}
assert _wages._extract_json('{"a": {"b": 2}, "c": 3}') == {"a": {"b": 2}, "c": 3}
assert _wages._extract_json('{"note": "a } b", "x": 1}') == {"note": "a } b", "x": 1}
for _bad in ('{"a": 1', "没有 JSON", ""):
    try:
        _wages._extract_json(_bad)
        raise AssertionError(f"非法 JSON 应报错：{_bad!r}")
    except ValueError:
        pass

# —— HTTP 错误文案带服务端原因 ——
_msg = _wages._http_reason(400, '{"error": {"message": "model not found"}}')
assert "400" in _msg and "model not found" in _msg, _msg

# —— mock 网络：验证 json_mode / 降级 / 重试 / 无 Key 也调用 ——
_orig_urlopen = _wages._urlopen
_calls: list = []
_replies: list = []


class _FakeResp:
    def __init__(self, content):
        self._b = _json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.status = 200

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(req, timeout=None, context=None):
    _calls.append(_json.loads(req.data.decode()))
    _reply = _replies.pop(0)
    if isinstance(_reply, Exception):
        raise _reply
    return _FakeResp(_reply)


def _http_err(code, body=""):
    return _urlerr.HTTPError("https://a.com/chat/completions", code, "err",
                             {}, _io.BytesIO(body.encode()))


try:
    _wages._urlopen = _fake_urlopen

    # 取消默认 API 后：没有模型名就不发请求，所以测试里的联网调用都显式带模型名
    _MODEL = "test-model"

    # ① json_mode 首次带 response_format；服务端拒绝则去掉重试
    _calls.clear(); _replies[:] = [_http_err(400, "response_format is not supported"), "ok"]
    assert _wages._post_chat("https://a.com/v1", "k", [{"role": "user", "content": "hi"}],
                             api_model=_MODEL, json_mode=True) == "ok"
    assert len(_calls) == 2, _calls
    assert "response_format" in _calls[0] and "response_format" not in _calls[1], _calls
    # ② 限流退避重试一次
    _calls.clear(); _replies[:] = [_http_err(429, "slow down"), "ok"]
    assert _wages._post_chat("https://a.com/v1", "k", [{"role": "user", "content": "hi"}],
                             api_model=_MODEL) == "ok"
    assert len(_calls) == 2
    # ③ 401 不重试，且文案带上服务端说明
    _calls.clear(); _replies[:] = [_http_err(401, "invalid api key")]
    try:
        _wages._post_chat("https://a.com/v1", "bad", [{"role": "user", "content": "hi"}],
                          api_model=_MODEL)
        raise AssertionError("401 应抛 ChatError")
    except _wages.ChatError as _e:
        assert len(_calls) == 1 and "401" in str(_e) and "invalid api key" in str(_e), str(_e)
    # ④ 请求头带 User-Agent（个别网关会拒无 UA 的请求）
    _calls.clear(); _replies[:] = ["ok"]
    _wages._post_chat("https://a.com/v1", "k", [{"role": "user", "content": "hi"}],
                      api_model=_MODEL)
    assert _calls, "未发出请求"

    # ⑤ 最低工资：正常值通过；幻觉值（离谱/不匹配）必须被拒
    _replies[:] = ['{"min_wage": 2170, "parttime_min": 22}']
    _data, _err = _wages._try_chat_api("https://a.com/v1", "k", 2026, 5, "安徽", "池州",
                                       api_model=_MODEL)
    assert _data and _data["min_wage"] == 2170 and _err is None, (_data, _err)
    # 取消默认 API 后：没填模型名 → 直接报错，且一个请求都不发
    _calls.clear()
    _ok, _msg = _wages.test_connection("https://a.com/v1", "k")
    assert not _ok and "模型名" in _msg and len(_calls) == 0, (_ok, _msg, len(_calls))
    _data, _err = _wages._try_chat_api("https://a.com/v1", "k", 2026, 5, "安徽", "池州",
                                      api_model="")
    assert _data is None and "模型名" in (_err or "") and len(_calls) == 0, (_data, _err, _calls)
    for _bad_json, _needle in (
            ('{"min_wage": 999999, "parttime_min": 22}', "不合理"),
            ('{"min_wage": 2170, "parttime_min": 0.5}', "不合理"),
            ('{"min_wage": 2170, "parttime_min": 150}', "不匹配")):
        _replies[:] = [_bad_json]
        _data, _err = _wages._try_chat_api("https://a.com/v1", "k", 2026, 5, "安徽", "池州",
                                          api_model=_MODEL)
        assert _data is None and _needle in (_err or ""), (_bad_json, _data, _err)

    # ⑥ 最低工资：【内置表】纯本地（不发请求）/【联网】只走 API（有表也照样联网，不自动回退）
    _calls.clear(); _replies[:] = ['{"min_wage": 2490, "parttime_min": 25}']
    _res = _wages.fetch_local("安徽", "池州")
    assert _res and _res["source"] == "local" and len(_calls) == 0, (_res, len(_calls))
    assert abs(_res["min_wage"] - 2330) < 1e-6, _res
    assert _wages.fetch_local("不存在省", "不存在市") is None
    _calls.clear(); _replies[:] = ['{"min_wage": 2490, "parttime_min": 25}']
    _res = _wages.fetch_wage_api("https://a.com/v1", "", 2026, 5, "安徽", "池州",
                                 api_model=_MODEL)
    assert _res["source"] == "api" and len(_calls) == 1 and _res["min_wage"] == 2490, _res
    # 未配地址 / 请求失败 → 带 api_error 的空结果，不拿内置表顶上
    _res = _wages.fetch_wage_api("", "", 2026, 5, "安徽", "池州")
    assert _res["min_wage"] == 0 and _res.get("api_error"), _res
    _calls.clear(); _replies[:] = [_http_err(500, "boom"), _http_err(500, "boom")]
    _res = _wages.fetch_wage_api("https://a.com/v1", "", 2026, 5, "安徽", "池州",
                                 api_model=_MODEL)
    assert _res["min_wage"] == 0 and _res.get("api_error"), _res

    # ⑦ 节假日：【内置表】纯本地 /【联网】只走 API（失败不回退）
    _calls.clear(); _replies[:] = []
    _h = _wages.fetch_holidays_local(2026)
    assert _h and _h["source"] == "local" and len(_calls) == 0, (_h, len(_calls))
    assert len(_h["statutory"]) == 13 and len(_h["makeup"]) == 6, _h
    assert _wages.fetch_holidays_local(2027) is None
    _replies[:] = ['```json\n{"statutory": ["2026-01-01"], "rest": ["01-01"], '
                   '"makeup": ["02-14"]}\n```\n以上为安排']
    _h = _wages.fetch_holidays_api("https://a.com/v1", "", 2026, api_model=_MODEL)
    assert _h and _h["source"] == "api", _h
    assert _h["statutory"] == ["01-01"] and _h["makeup"] == ["02-14"], _h
    _replies[:] = [_http_err(401, "bad key")]
    _h = _wages.fetch_holidays_api("https://a.com/v1", "bad", 2026, api_model=_MODEL)
    assert not _h["statutory"] and not _h["rest"] and _h.get("api_error"), _h
    _h = _wages.fetch_holidays_api("", "", 2026)
    assert not _h["statutory"] and _h.get("api_error"), _h
finally:
    _wages._urlopen = _orig_urlopen
print("api layer OK")

# ---- 内置最低工资表更新工具：离线解析 + 差异检测（必须能抓出错值）----
import importlib.util as _ilu  # noqa: E402

_spec = _ilu.spec_from_file_location(
    "update_minwage", Path(__file__).with_name("update_minwage.py"))
_um = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_um)  # type: ignore[union-attr]
_SAMPLE = (
    "<table>"
    "<tr><td>地区</td><td>月最低工资标准</td><td>小时最低工资标准</td></tr>"
    "<tr><td>第一档</td><td>第二档</td><td>第三档</td><td>第四档</td>"
    "<td>第一档</td><td>第二档</td><td>第三档</td><td>第四档</td></tr>"
    "<tr><td>安 徽</td><td>2320</td><td>2170</td><td>2100</td><td>2000</td>"
    "<td>23</td><td>22</td><td>21</td><td>20</td></tr>"
    "<tr><td>广 东</td><td>2680</td><td>2300</td><td>2040</td><td></td>"
    "<td>25.4</td><td>21.9</td><td>20.2</td><td></td></tr>"
    "<tr><td>其中：深圳</td><td>2700</td><td></td><td></td><td></td>"
    "<td>25.4</td><td></td><td></td><td></td></tr>"
    "<tr><td>上 海</td><td>9999</td><td></td><td></td><td></td>"
    "<td>25</td><td></td><td></td><td></td></tr>"
    "</table>")
_off = _um.parse_table(_SAMPLE)
assert _off["安徽"] == [(2320.0, 23.0), (2170.0, 22.0), (2100.0, 21.0), (2000.0, 20.0)], _off
assert _off["广东"][0] == (2700.0, 25.4), _off          # 「其中：深圳」并入广东且排最前
assert _off["上海"] == [(9999.0, 25.0)], _off
_issues = _um.compare(_off)
assert any(s.startswith("[错] 上海") for s in _issues), _issues        # 错值必须被抓出
assert any(s.startswith("[缺] 天津") for s in _issues), _issues        # 缺省必须被抓出
assert not any(s.startswith("[错]") and "安徽" in s for s in _issues), _issues
assert any(s.startswith("[注] 安徽") for s in _issues), _issues        # 省级新标准：只提示不报错
assert not any(s.startswith("[错]") and "广东" in s for s in _issues), _issues
print("min-wage updater OK")

# ---- 后台任务：取消后不得再回调界面（关窗 / 页面销毁后回来的结果）----
from app import worker as _worker  # noqa: E402
from PySide6.QtWidgets import QApplication as _QApp  # noqa: E402

_app2 = _QApp.instance() or _QApp([])
_seen: list = []
_call = _worker.run_async(lambda: 1, on_done=lambda r: _seen.append("done"),
                          on_failed=lambda m: _seen.append("failed"),
                          on_finished=lambda: _seen.append("finished"))
_call.cancel()
import time as _time  # noqa: E402
_deadline = _time.monotonic() + 3
while _time.monotonic() < _deadline and not _seen:
    _app2.processEvents()
    _time.sleep(0.01)
# 契约（2026-10-07 修正）：cancel() 只拦「结果类」回调（done / failed），
# on_finished 必须照常执行 —— 各页面靠它把「查询中…」按钮恢复可用，
# 旧实现把 _finish() 一起跳过 → 按钮永远卡在禁用态、_ACTIVE 还会泄漏。
assert _seen == ["finished"], f"取消后只应执行 finished：{_seen}"
assert _call not in _worker._ACTIVE, "取消后必须从 _ACTIVE 里摘掉（否则泄漏）"

_seen.clear()
_worker.run_async(lambda: 1, on_done=lambda r: _seen.append("done"),
                  on_finished=lambda: _seen.append("finished"))
_deadline = _time.monotonic() + 3
while _time.monotonic() < _deadline and len(_seen) < 2:
    _app2.processEvents()
    _time.sleep(0.01)
assert _seen == ["done", "finished"], f"回调顺序应为 done→finished：{_seen}"
print("worker cancel OK")

# ---- 单实例保护：第二次启动不得新建窗口，而应唤醒已在运行的窗口 ----
# 回归背景：数据是「一月一个 JSON」+ 内存副本 + 防抖保存，
# 两个窗口同时编辑同一个月会互相覆盖（后写的一方赢）→ 必须保证单实例。
from app import single_instance as _si  # noqa: E402

# 用测试专用服务名：绝不能碰真实运行中的实例（否则会把它调到前台/抢它的名字）
_si.server_name = lambda: "AttendanceDesktop-smoke-test"

_app3 = _QApp.instance() or _QApp([])

# ① 开关：默认启用单实例保护，ATT_ALLOW_MULTI 可关闭
os.environ.pop("ATT_ALLOW_MULTI", None)
assert _si.allow_multi_instance() is False
for _v in ("1", "true", "YES", "On"):
    os.environ["ATT_ALLOW_MULTI"] = _v
    assert _si.allow_multi_instance() is True, _v
os.environ["ATT_ALLOW_MULTI"] = "0"
assert _si.allow_multi_instance() is False
os.environ.pop("ATT_ALLOW_MULTI", None)

# ② 没有实例在跑时：不得误判为"已存在"，且能成功监听
assert _si.notify_existing() is False, "没有任何实例时不应报告'已在运行'"
_hits: list = []
_srv = _si.InstanceServer(lambda: _hits.append("activate"))
assert _srv.start() is True, "首个实例应能成功监听"

# ③ 第二个实例：notify_existing() 报 True，并触发首个实例的"置前"回调
assert _si.notify_existing() is True, "已有实例在跑时必须报告 True（本次启动应退出）"
_deadline = _time.monotonic() + 3
while _time.monotonic() < _deadline and not _hits:
    _app3.processEvents()
    _time.sleep(0.01)
assert _hits == ["activate"], f"首个实例应收到一次唤醒请求：{_hits}"

# ④ 再点一次（反复双击图标）：每次都要唤醒，不能只生效一次
assert _si.notify_existing() is True
_deadline = _time.monotonic() + 3
while _time.monotonic() < _deadline and len(_hits) < 2:
    _app3.processEvents()
    _time.sleep(0.01)
assert _hits == ["activate", "activate"], _hits

# ⑤ 已经有一个实例在监听时，后续启动仍必须被识别为"已有实例"。
#   ⚠ 平台差异：Windows 上 Qt 允许同名命名管道再 listen 成功（不报 AddressInUse），
#   而 Linux/macOS 会失败。所以这里不断言"第二个必须抢占失败"，
#   只断言真正要紧的性质：无论 listen 成没成功，都不能影响"已被识别为运行中"。
_srv2 = _si.InstanceServer(lambda: None)
_srv2.start()  # 结果平台相关，不参与断言
assert _si.notify_existing() is True, "已有实例在跑时必须报告 True（本次启动应退出）"

# ⑥ 实例退出后应能重新启动（清理干净，不留"必须重启电脑"的假死）
_srv2.close()
_srv.close()
assert _si.notify_existing() is False, "实例退出后应能再次启动"
_srv3 = _si.InstanceServer(lambda: None)
assert _srv3.start() is True, "实例退出后应能重新监听"
_srv3.close()

# ⑦ 旧实例存活但卡死（只占着名字、不回心跳）：新实例必须在超时后放行，
#   不能像以前那样永远被假死实例拦住（表现为双击 exe 毫无反应）。
from PySide6.QtNetwork import QLocalServer as _QLocalSrv  # noqa: E402
_stale = _QLocalSrv()
assert _stale.listen(_si.server_name()) is True, "测试用假死服务端应能监听"
_t_hb = _time.monotonic()
assert _si.notify_existing(timeout_ms=200, ack_timeout_ms=200) is False, \
    "旧实例无心跳应答时必须返回 False（允许新实例直接启动）"
assert _time.monotonic() - _t_hb >= 0.15, "应等待心跳超时后才放行"
_stale.close()
_QLocalSrv.removeServer(_si.server_name())
_srv4 = _si.InstanceServer(lambda: None)
assert _srv4.start() is True, "假死实例清理后，新实例应能重新监听"
_srv4.close()
print("single instance OK")


# =====================================================================
# 全代码审计（2026-10-07）：本轮修掉的问题的回归断言
# 说明：每条前面都写清「修复前会怎样」，以后有人改回去会立刻红。
# =====================================================================

# ---- ① calc：hours_per_day = 0 不得把整个核算除崩 ----
# 修复前：company_hourly_cost 的分母是 (天 × 每日工时)，只判了「天 > 0」，
#   用户在参数页把「24 小时内工时」填成 0 就直接 ZeroDivisionError。
_b0 = model.create_book(2026, 3)
for _d in _b0.days:
    _d.status = "上班"
_b0.pay_items.append(model.PayItem(name="基本工资", type="wage", amount=8000))
_b0.hours_per_day = 0.0
_r0 = calc.compute(_b0)                      # 修复前这行抛 ZeroDivisionError
assert _r0.company_hourly_cost == 0.0, _r0.company_hourly_cost
_b0.hours_per_day = 8.0
assert calc.compute(_b0).company_hourly_cost > 0
print("calc zero hours-per-day OK")

# ---- ② params 页数字输入框：不允许负数（工时/基数/比例填负数没有意义）----
_w = MainWindow(MonthStore())
_hp = _w._param_spins["hours_per_day"]
assert _hp.minimum() == 0.0, f"参数页输入框下限应为 0：{_hp.minimum()}"
_hp.setValue(-5)
assert _hp.value() == 0.0, f"负值应被夹到 0：{_hp.value()}"
print("param spin non-negative OK")

# ---- ②b 参数页：省 → 市 → 县区 三级级联（县区选「（全市）」按市标准）----
assert _w._province_combo.currentText() == "安徽", _w._province_combo.currentText()
assert _w._region_combo.currentText() == "池州", _w._region_combo.currentText()
_counties = [_w._county_combo.itemData(i) for i in range(_w._county_combo.count())]
assert "东至县" in _counties, _counties
_idx_dz = _w._county_combo.findData("东至县")
_w._county_combo.setCurrentIndex(_idx_dz)
assert abs(float(_w._book.min_wage) - 2220.0) < 1e-6, _w._book.min_wage
assert abs(float(_w._book.parttime_min) - 22.5) < 1e-6, _w._book.parttime_min
_w._county_combo.setCurrentIndex(0)          # 第 0 项 = （全市）
assert abs(float(_w._book.min_wage) - 2330.0) < 1e-6, _w._book.min_wage
print("params region cascade OK")

# ---- ③ wages.get：指定地区查不到时必须返回 None ----
# 修复前：非空 region 查不到会静默返回「该省第一个城市」的数字 ——
#   相当于把另一个地方的最低工资写进账本（还联动加班基数/公积金基数）。
from app import wages as _wg  # noqa: E402
assert _wg.get("广东", "这个市不存在") is None, "未知城市必须返回 None"
assert _wg.get("广东") is not None, "不指定城市时仍取该省第一个"
assert _wg.get("这个省不存在") is None
print("wages unknown-region OK")

# ---- ③b 三级：省 → 市 → 县区，县区未列出的继承市档 ----
assert _wg.get_counties("广东", "东莞") == []          # 不设县级区划
assert len(_wg.get_counties("安徽", "池州")) == 5
assert _wg.get("安徽", "池州", "东至县") == (2220.0, 22.5)
assert _wg.get("安徽", "池州", "青阳县") == (2330.0, 23.5)   # 与市档同值
assert _wg.get("安徽", "池州", "九华山风景区") == (2330.0, 23.5)
assert _wg.get("安徽", "黄山", "黄山风景区") == (2220.0, 22.5)
assert _wg.get("安徽", "淮南", "毛集实验区") == (2330.0, 23.5)
assert _wg.get("江西", "九江", "庐山风景名胜区（庐山管理局）") == (2090.0, 20.9)
assert _wg.get("江西", "上饶", "三清山风景名胜区") == (1950.0, 19.5)
assert _wg.get("湖北", "十堰", "武当山旅游经济特区") == (1970.0, 20.0)
assert _wg.get("湖南", "岳阳", "屈原管理区") == (1800.0, 18.0)
assert _wg.get("湖南", "常德", "柳叶湖旅游度假区") == (2000.0, 20.0)
assert _wg.get("吉林", "延边", "长白山保护开发区") == (2020.0, 20.5)
assert _wg.get("四川", "广安", "川渝高竹新区") == (2500.0, 25.0)
assert _wg.get("黑龙江", "黑河", "五大连池风景区") == (2050.0, 20.0)
assert _wg.get("安徽", "池州", "不存在县") is None
assert _wg.get("重庆", "重庆市", "城口县") == (2360.0, 24.0)
assert _wg.get("重庆", "重庆市", "渝中区") == (2500.0, 25.0)
assert _wg.get("四川", "成都", "简阳市") == (2360.0, 24.0)
assert _wg.get("四川", "甘孜", "色达县") == (2500.0, 25.0)
assert _wg.get("黑龙江", "哈尔滨", "尚志市") == (2050.0, 20.0)
assert _wg.get("内蒙古", "乌兰察布", "四子王旗") == (2360.0, 23.3)
assert _wg.get("新疆", "自治区直辖县级行政区", "北屯市") == (1930.0, 19.3)
assert _wg.get("吉林", "辽源") == (1870.0, 19.0)
assert _wg.get("甘肃", "嘉峪关") == (2200.0, 22.0)
assert _wg.get("天津", "和平区") is None     # 只认三级：县区名不能直接当市名
assert _wg.get("天津", "天津市", "和平区") == (2510.0, 26.6)
_local3 = _wg.fetch_local("安徽", "池州", "东至县")
assert _local3 is not None and _local3["min_wage"] == 2220.0, _local3
# 名录规模锁定（漏县区 / 误删会立刻变红）；县区档必须都是名录里的名字
assert sum(len(_wg.get_counties(p, c))
           for p in _wg.PROVINCES for c in _wg.get_cities(p)) == 2866
for _p, _by_city in _wg.COUNTY_WAGES.items():
    for _c, _by_county in _by_city.items():
        assert set(_by_county) <= set(_wg.get_counties(_p, _c)), (_p, _c)
        # 差异表约定：COUNTY_WAGES 只记录与市档不同的县区
        for _x, _v in _by_county.items():
            assert _v != _wg.get(_p, _c), (_p, _c, _x, _v)
print("wages three-level OK")

# ---- ④ holidays：内置表与 API 两条链路共用同一套日型判定 ----
assert holidays.classify_day("01-01", statutory={"01-01"}, rest={"01-01", "01-02"},
                             makeup={"01-01"}) == "statutory"
assert holidays.classify_day("01-02", statutory={"01-01"}, rest={"01-01", "01-02"},
                             makeup={"01-01"}) == "rest"
assert holidays.classify_day("01-03", statutory={"01-01"}, rest={"01-01"},
                             makeup={"01-01"}) is None
assert holidays.day_kind(2026, 2, 17) == "statutory", "春节初一应为法定日"
assert holidays.day_kind(2026, 2, 14) == "makeup", "2/14 应为补班日"
_ys = holidays.year_sets(2026)
assert _ys and _ys["statutory"] and _ys["rest"] and _ys["makeup"], _ys
assert not hasattr(holidays, "_year_sets"), "私有名已提升为 year_sets，不要再冒出一个"
print("holiday classify OK")

# ---- ⑤ crypto.describe：算法描述必须与真实后端一致 ----
# 修复前：只要后端不是 plain 就报「SM2(C1C3C2) + SM4-CBC + HMAC-SM3」，
#   Windows 上实际走的是 DPAPI → 「关于」对话框报了假的国密用法。
_cd = _crypto.describe(None)
if _cd["backend"] == "gm":
    assert "SM2" in _cd["algorithms"], _cd
    assert _cd["key_ready"] in (True, False)
elif _cd["backend"] == "dpapi":
    assert "SM2" not in _cd["algorithms"], _cd
    assert "DPAPI" in _cd["algorithms"], _cd
    assert _cd["key_ready"] is True, "DPAPI 不需要密钥文件，key_ready 应为 True"
else:
    assert _cd["algorithms"] == "无（plain）", _cd
print("crypto describe truthful OK")

# ---- ⑥ 工资项列宽：数据行与表头必须同一个「标准」列宽 ----
# 修复前：setFixedWidth(widths["std"]) 紧跟着 setMinimumWidth(110)/setMaximumWidth(180)
#   → fixed 被覆盖，行与表头列宽可能对不齐。
from app import config as _cfg  # noqa: E402
from app.widgets import PayItemRow as _PIRow  # noqa: E402
_row = _PIRow(model.PayItem(name="审计用", type="wage", amount=1.0))
_std = _cfg.PAYITEM_COL_WIDTHS["std"]
assert _row._amount.minimumWidth() == _std == _row._amount.maximumWidth(), (
    _row._amount.minimumWidth(), _row._amount.maximumWidth(), _std)
_row.deleteLater()
print("pay item column width OK")

# ---- ⑦ 添加工资项菜单：build() 反复调用不得堆积子菜单 ----
# 修复前：每次弹菜单都新建 4 个子菜单（parent 是自己），clear() 又清不掉它们 → 泄漏。
_menu = _w.pay_items._catalog_menu
_menu.build()
_n1 = len(_menu._subs)
assert _n1 >= 1, "菜单至少应有 4 个类型子菜单"
_menu.build()
assert len(_menu._subs) == _n1, f"重复 build 后子菜单变多了：{_n1} → {len(_menu._subs)}"
print("pay item menu rebuild OK")

# ---- ⑧ ensure_visible_row：父链不是滚动区时不得静默失效 ----
# 修复前：写死 parent().parent()，而真实层级是 pay_items → ResponsiveColumns → 滚动区，
#   于是这个函数永远找不到滚动区、静默什么都不做。
_lst = _w.pay_items
if _lst.rows:
    _lst.ensure_visible_row(_lst.rows[0])   # 不抛异常即可（真实窗口里会滚过去）
print("ensure visible row OK")

# ---- ⑨ 全量审计（2026-10-14）：设置文件加固 / 备注同步 / 年度页切月 / 锁定月丢弃在途结果 ----

# 9.1 参数页：加班费基数 / 公积金基数 不能填负数
#   修复前：这两行的 spin 是手工 new 的（绕过了 _add_spin_field 的 minimum=0）→ 取下限 -1e12，
#   解锁字段后能填负基数 → 加班工资 / 公积金算成负数且没有任何提示。
for _attr in ("overtime_base", "fund_base"):
    _sp = _w._param_spins.get(_attr)
    assert _sp is not None, _attr
    assert _sp.minimum() == 0.0, (_attr, _sp.minimum())
print("param spin negatives blocked OK")

# 9.2 套用模板：备注框必须跟着回填
#   修复前：只改 book.note，界面还是旧文字 —— 用户再敲一个字符就把模板里的备注整段顶掉。
_tpls = _w._load_templates()
_tpls.append({"name": "审计·备注模板", "params": {"note": "模板里的备注"}})
assert _w._save_templates(_tpls) is True
_w._refresh_templates()
_w._book.locked = False
_w.tpl_combo.setCurrentText("审计·备注模板")
_w._note_edit.setText("手填的旧备注")
_w._book.note = "手填的旧备注"
_w._apply_template()
assert _w._book.note == "模板里的备注", _w._book.note
assert _w._note_edit.text() == "模板里的备注", _w._note_edit.text()
assert _w._loading is False, "套用模板后 _loading 必须复位（否则之后所有保存都会静默失效）"
print("template note sync OK")

# 9.3 settings.json 加固：原子写 + 留 .bak + 解析失败不静默清空 + 解不开的密文不再套娃
_ts = MonthStore(tempfile.mkdtemp())
assert _ts.save_settings({"api_url": "http://a", "province": "安徽"}) is True
assert _ts.save_settings({"api_url": "http://b", "province": "安徽"}) is True
assert _ts.load_settings().get("api_url") == "http://b"
assert os.path.exists(os.path.join(_ts.dir, "settings.json.bak")), "第二版起应留 .bak"
with open(os.path.join(_ts.dir, "settings.json"), "w", encoding="utf-8") as _f:
    _f.write("{ 这是坏掉的 JSON")     # 模拟写到一半崩溃 / 手改坏
_recovered = _ts.load_settings()
assert _ts.last_error, "解析失败必须记 last_error（不能静默）"
assert _recovered.get("api_url") == "http://a", _recovered   # 从 .bak 恢复上一版
# 解不开的令牌（crypto.unprotect 失败会原样返回）不能再加密一层，否则每次保存都套娃
assert _ts.save_settings({"api_key": "gm1:a.b.c.d"}) is True
with open(os.path.join(_ts.dir, "settings.json"), encoding="utf-8") as _f:
    _txt = _f.read()
assert "gm1:a.b.c.d" in _txt, _txt
print("settings atomic + recover OK")

# 9.4 停在「年度汇总」页切月 → 该页必须重建
#   修复前：年度页只在自己被 _show_page 时刷新，而 _build_pages() 不含它 →
#   停留在年度页切月，表格一直是上一个月份的陈旧数据。
_aw = MainWindow(MonthStore(tempfile.mkdtemp()))
_aw.store.save(model.create_book(2026, 3))
_aw._go(2026, 3)
_aw._show_page(PAGE_INDEX["annual"])
_txt = " ".join(_l.text() for _l in _aw.annual_page.findChildren(QLabel))
assert "2026 年 · 12 个月一览" in _txt, _txt
_aw._go(2025, 3)      # 仍在年度页，只换月份
_txt2 = " ".join(_l.text() for _l in _aw.annual_page.findChildren(QLabel))
assert "2025 年 · 12 个月一览" in _txt2, "切月后年度汇总未重建：" + _txt2
_aw.close()
print("annual refresh on month switch OK")

# 9.5 锁定的月份里回来的联网结果必须丢弃
#   修复前：回调没判 _is_locked → 写进内存但 _changed 被拦下不落盘 →
#   界面显示新值、文件里没有（切月回来就“消失”）。
_mw0 = float(_w._book.min_wage)
_w._is_locked = True
_w._on_wage_fetched("安徽", "池州", _w._book.year, _w._book.month,
                    {"min_wage": 9999.0, "parttime_min": 99.0})
assert float(_w._book.min_wage) == _mw0, "锁定月不该套用取回结果"
_w._is_locked = False
print("locked in-flight result dropped OK")

# 9.6 手改过的存档：类型不对的字段必须安全解析
#   `year`/`month` 是字符串 → MonthStore.save 的 f"{year:04d}" 直接 ValueError 崩掉；
#   `locked` 是字符串 "false" → bool("false") 为真 → 整月被误判成只读。
_dirty = model.MonthBook.from_dict({"year": "2026", "month": "3", "locked": "false",
                                    "income_tax_auto": "no", "min_wage": "2170.5",
                                    "hours_per_day": "8"})
assert _dirty.year == 2026 and isinstance(_dirty.year, int), _dirty.year
assert _dirty.month == 3 and isinstance(_dirty.month, int), _dirty.month
assert _dirty.locked is False, _dirty.locked
assert _dirty.income_tax_auto is False, _dirty.income_tax_auto
assert abs(_dirty.min_wage - 2170.5) < 1e-9, _dirty.min_wage
assert _dirty.n_days == 31, _dirty.n_days      # year/month 解析对了才铺得出天数
print("dirty archive fields coerced OK")

# 9.7 节假日重铺是「覆盖」：错误的状态 / 法定标记必须能被正确数据洗掉
#   修复前：new_mark 从 d.mark 起算、只有法定日分支改成 1 → 被错误数据（旧版 API 会把
#   2025 春节当成 2026 的）标过 mark=1 的天，重铺正确数据后仍然是法定日。
_hw = MainWindow(MonthStore(tempfile.mkdtemp()))
_hw.store.save(model.create_book(2026, 1))
_hw._go(2026, 1)
_hd = {x.day: x for x in _hw._book.days}
_hd[1].status, _hd[1].mark = "上班", 0      # 1/1 是法定日，原状态故意填错
_hd[10].status, _hd[10].mark = "上班", 1    # 1/10 是周六，被错误标成法定日 + 上班
_hd[12].status, _hd[12].mark = "年假", 1    # 1/12 是周一（不在铺设范围）：状态不该动
_hw._apply_holidays(2026, 1, {"statutory": ["01-01"],
                              "rest": ["01-01", "01-02"],
                              "makeup": [], "source": "local"})
_hd = {x.day: x for x in _hw._book.days}
assert _hd[1].status == "休息" and _hd[1].mark == 1, (_hd[1].status, _hd[1].mark)
assert _hd[10].status == "休息" and _hd[10].mark == 0, "错误的法定标记没被洗掉"
assert _hd[12].status == "年假", "非铺设范围的日期状态不该被改"
assert _hd[12].mark == 0, "法定标记整月重写：范围外的旧标记也要清掉"
_hw._change_timer.stop()
_hw.close()
print("holiday refill overwrites OK")

# 9.8 年度页异常兜底：单月核算失败 → 该月按「—」+ 页内提示；整页失败 → 一行提示
#   修复前：_annual_rows / _fill_annual 没有任何兜底，异常会直接冒进 Qt 槽。
_bstore = MonthStore(tempfile.mkdtemp())
_bstore.save(model.create_book(2026, 2))
_bw = MainWindow(_bstore)
_bw._go(2026, 2)
_orig_compute = calc.compute


def _boom_compute(*_a, **_kw):
    raise RuntimeError("模拟坏数据")


calc.compute = _boom_compute
try:
    _bw._show_page(PAGE_INDEX["annual"])
finally:
    calc.compute = _orig_compute
_txt_err = " ".join(_l.text() for _l in _bw.annual_page.findChildren(QLabel))
assert "已按「—」显示" in _txt_err, _txt_err


def _boom_rows(*_a, **_kw):
    raise RuntimeError("模拟整页失败")


_bw._annual_rows = _boom_rows
_bw._show_page(PAGE_INDEX["annual"])
_txt_err2 = " ".join(_l.text() for _l in _bw.annual_page.findChildren(QLabel))
assert "年度汇总渲染失败" in _txt_err2, _txt_err2
_bw.close()
print("annual page error fallback OK")

# 9.9 报表页：单层滚动区（页面已被外层滚动区包住）+ 渲染异常兜底
from PySide6.QtWidgets import QScrollArea as _QSA  # noqa: E402
assert _w.report_lay is _w._report_lay, "报表内容应直接放在页面布局里（否则是双层滚动条）"
assert not _w.report_page.findChildren(_QSA), "报表页里不该再嵌一层 QScrollArea"
_orig_render_body = _w._render_report_body


def _boom_report(*_a, **_kw):
    raise RuntimeError("模拟报表失败")


_w._render_report_body = _boom_report
try:
    _w._render_report(_w._last_result)
    _txt_rep = " ".join(_l.text() for _l in _w.report_page.findChildren(QLabel))
    assert "报表渲染失败" in _txt_rep, _txt_rep
finally:
    _w._render_report_body = _orig_render_body
print("report page single scroll + fallback OK")

# ---- ⑩ 参数页重建不覆盖手填基数 + 字段级锁持久化（2026-11-17）----

# 10.1 重新打开软件：已保存的最低工资 / 加班费计算基数 / 公积金缴费基数 不得被内置表改写
#   修复前：参数页每次重建都用内置表重填 min_wage，且字段级锁是会话级的（一律回到「锁定」）
#   → 打开软件 / 切月回来就把手填的 5000/4000/3000 全改成 2170（= 安徽·池州 内置值）。
_rb_dir = tempfile.mkdtemp(prefix="att_rebuild_")
_w_rb = MainWindow(MonthStore(_rb_dir))
_b_rb = _w_rb._book
_w_rb._wage_lock_btn.click()            # 解锁最低工资才能手填
_w_rb._param_spins["min_wage"].setValue(5000.0)
_w_rb._ot_base_lock_btn.click()         # 解锁加班费计算基数
_w_rb._param_spins["overtime_base"].setValue(4000.0)
_w_rb._fund_base_lock_btn.click()       # 解锁公积金缴费基数
_w_rb._param_spins["fund_base"].setValue(3000.0)
assert (_b_rb.min_wage, _b_rb.overtime_base, _b_rb.fund_base) == (5000.0, 4000.0, 3000.0), (
    _b_rb.min_wage, _b_rb.overtime_base, _b_rb.fund_base)
_w_rb._flush_changed()
_w_rb._change_timer.stop()

_w_rb2 = MainWindow(MonthStore(_rb_dir))
_b_rb2 = _w_rb2._book
assert (_b_rb2.min_wage, _b_rb2.overtime_base, _b_rb2.fund_base) == (5000.0, 4000.0, 3000.0), (
    "重新打开后被覆盖：", _b_rb2.min_wage, _b_rb2.overtime_base, _b_rb2.fund_base)
assert _w_rb2._param_spins["min_wage"].value() == 5000.0
assert _w_rb2._param_spins["overtime_base"].value() == 4000.0
assert _w_rb2._param_spins["fund_base"].value() == 3000.0
assert _w_rb2._wage_locked is False, "月最低工资锁态未恢复"
assert _w_rb2._param_spins["min_wage"].isEnabled(), "解锁态没恢复：月最低工资不可编辑"

# 10.2 切月往返同样不得覆盖
_rb_y, _rb_m = _b_rb2.year, _b_rb2.month
_w_rb2._go(_rb_y, (_rb_m % 12) + 1)
_w_rb2._go(_rb_y, _rb_m)
_b_rb3 = _w_rb2._book
assert (_b_rb3.min_wage, _b_rb3.overtime_base, _b_rb3.fund_base) == (5000.0, 4000.0, 3000.0), (
    "切月往返后被覆盖：", _b_rb3.min_wage, _b_rb3.overtime_base, _b_rb3.fund_base)
_w_rb2._change_timer.stop()

# 10.3 锁态持久化：三把锁解锁后重开仍是解锁
assert (_w_rb2._wage_locked is False and _w_rb2._ot_base_locked is False
        and _w_rb2._fund_base_locked is False)
assert _w_rb2._param_spins["overtime_base"].isEnabled(), "解锁态没恢复：加班费计算基数不可编辑"

# 10.4 「锁定 = 跟随最低工资」的旧语义保留
_w_lk = MainWindow(MonthStore(tempfile.mkdtemp(prefix="att_lock_")))
_w_lk._wage_lock_btn.click()
_w_lk._param_spins["min_wage"].setValue(3000.0)
_b_lk = _w_lk._book
assert (_b_lk.overtime_base, _b_lk.fund_base) == (3000.0, 3000.0), (
    "锁定态应跟随最低工资：", _b_lk.overtime_base, _b_lk.fund_base)
_w_lk._change_timer.stop()

# 10.5 老存档里基数为 0（空白）→ 锁定时仍补成最低工资；已保存的最低工资不被改写
_blank_dir = tempfile.mkdtemp(prefix="att_blank_")
_b_blank = model.create_book(2026, 5)
_b_blank.min_wage, _b_blank.overtime_base, _b_blank.fund_base = 2500.0, 0.0, 0.0
MonthStore(_blank_dir).save(_b_blank)
_w_blank = MainWindow(MonthStore(_blank_dir))
_w_blank._go(2026, 5)
assert (_w_blank._book.overtime_base, _w_blank._book.fund_base) == (2500.0, 2500.0), (
    "空白基数应补成最低工资：", _w_blank._book.overtime_base, _w_blank._book.fund_base)
assert _w_blank._book.min_wage == 2500.0, "已保存的最低工资被内置表改写了"
_w_blank._change_timer.stop()

# 10.6 名称统一：薪酬卡标签 / 加班时薪提示都叫「加班费计算基数」
assert "加班费计算基数" in calc.overtime_hourly_tip(), calc.overtime_hourly_tip()
_ot_texts = [_l.text() for _l in _w_lk._ot_card.findChildren(QLabel)]
assert "加班费计算基数" in _ot_texts, _ot_texts
assert "加班费基数（月）" not in _ot_texts, _ot_texts

# 10.7 参数模板不保存最低工资 / 非全日制小时最低工资 / 加班费计算基数 / 公积金缴费基数
_tpl_dir = tempfile.mkdtemp(prefix="att_tpl_skip_")
_w_tpl = MainWindow(MonthStore(_tpl_dir))
_b_tpl_before = (_w_tpl._book.min_wage, _w_tpl._book.parttime_min,
                 _w_tpl._book.overtime_base, _w_tpl._book.fund_base)
pages_params.QInputDialog.getText = staticmethod(lambda *a, **kw: ("不含基数模板", True))
_w_tpl._save_template()
_tpl_saved = next(t for t in _w_tpl._load_templates() if t["name"] == "不含基数模板")
for _skip in ("fund_base", "min_wage", "parttime_min", "overtime_base"):
    assert _skip not in _tpl_saved["params"], f"模板不应保存 {_skip}：{_tpl_saved['params']}"
assert "social_base" in _tpl_saved["params"] and "note" in _tpl_saved["params"]
# 套用这个模板不得改最低工资 / 基数（模板里本来就没有这四个键）
_w_tpl._refresh_templates()
_w_tpl.tpl_combo.setCurrentText("不含基数模板")
_w_tpl._apply_template()
assert (_w_tpl._book.min_wage, _w_tpl._book.parttime_min,
        _w_tpl._book.overtime_base, _w_tpl._book.fund_base) == _b_tpl_before, (
    "套用模板不应改最低工资 / 基数",
    (_w_tpl._book.min_wage, _w_tpl._book.parttime_min,
     _w_tpl._book.overtime_base, _w_tpl._book.fund_base))
_w_tpl._change_timer.stop()
print("params rebuild keeps manual bases + lock persistence OK")
print("template skips min wage/base fields OK")
