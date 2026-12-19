"""计算引擎：工资考勤核算公式（加班费/社保公积金/请假扣款/合规判定）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from . import config, model

PAYABLE_DAYS = 21.75  # 月计薪天数（国家规定，固定值不可改）

# ====== 工时与加班合规阈值 ======
# 法定标准：每日加班不超过 3 小时（《劳动法》第 41 条）；
#           每月工作时长上限 220 小时（含标准工时 + 加班）；
#           每月加班小时不超过 36 小时；每月上班天数不超过 26 天。
MAX_DAILY_OVERTIME_H = 3.0
MAX_MONTHLY_WORK_HOURS = 220.0
MAX_MONTHLY_OVERTIME_HOURS = 36.0
MAX_MONTHLY_WORK_DAYS = 26


def _f(v: float) -> float:
    """只保留 6 位精度的纯数处理。小时数、天数、比例等非金额字段用此函数。"""
    return round(float(v or 0.0), 6)


def compliance_standard_text() -> str:
    """合规判定的「判定标准」文案。

    数字全部取自本模块的 ``MAX_*`` 常量 —— 报表页与导出的 Excel 共用这一份，
    避免多处手写后「常量改了、文案没改」（这四项目前曾是硬编码的 220/36/26/3）。
    """
    return (f"月工时≤{MAX_MONTHLY_WORK_HOURS:g}h / 月加班≤{MAX_MONTHLY_OVERTIME_HOURS:g}h / "
            f"上班≤{MAX_MONTHLY_WORK_DAYS:g}天 / 单日加班≤{MAX_DAILY_OVERTIME_H:g}h")


def overtime_rate_text() -> str:
    """三档加班倍率文案（如「工作日加班×1.5 · 休息日×2.0 · 法定节假日×3.0」）。

    倍率读 ``config.OT_RATE_*``（与 :func:`compute` 算钱时用的是同一份）。
    """
    return (f"工作日加班×{config.OT_RATE_WORKDAY:.1f} · "
            f"休息日×{config.OT_RATE_RESTDAY:.1f} · "
            f"法定节假日×{config.OT_RATE_HOLIDAY:.1f}")


def overtime_hourly_tip() -> str:
    """加班时薪折算方式的提示文案（如「时薪 = 加班费计算基数 ÷（21.75 × 8 = 174 小时）」）。

    数字取自 :data:`PAYABLE_DAYS` —— 这段文案曾以字面量硬写在 config 里，
    改了月计薪天数文案不会跟（与 :func:`compliance_standard_text` 同一思路）。
    """
    return (f"时薪 = 加班费计算基数 ÷（{PAYABLE_DAYS:g} × 8 = {PAYABLE_DAYS * 8:g} 小时）")


def _round2(v: float) -> float:
    """四舍五入保留 2 位小数。

    用 Decimal + ROUND_HALF_UP，避免浮点 + Python 内置 round() 的
    「银行家舍入」误差（如 443.835 因 IEEE 754 实际表示为 443.83499...
    在 round-half-to-even 下变成 443.83 而不是 443.84）。
    所有金额字段（包括派生单价如加班时薪、请假每日扣）均使用此函数，
    保证存储值与 UI 显示 (:,.2f) 完全一致。
    """
    return float(Decimal(str(v or 0.0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@dataclass
class Counts:
    work: int = 0
    rest: int = 0
    personal_leave: int = 0
    sick_leave: int = 0
    marriage_leave: int = 0
    bereavement_leave: int = 0
    maternity_leave: int = 0
    annual_leave: int = 0
    other: int = 0
    weekend: int = 0
    legal_holiday: int = 0
    provided_normal_labor: int = 0      # mark=2「其他视为提供正常劳动」的天数
    normal_labor_days: int = 0          # B15 提供正常劳动天数（口径见 _count_attendance）
    diff_agreed_normal_labor: float = 0.0  # B16 约定工作天数 − 提供正常劳动天数（未 clamp）


@dataclass
class Result:
    counts: Counts = field(default_factory=Counts)
    # 工时
    total_daily_ot_hours: float = 0.0      # B46 月加班总时长（逐日加班之和）
    monthly_work_hours: float = 0.0        # B47 月工作总时长 = 上班天数 × 每日工时 + 加班
    daily_leave_hours: float = 0.0         # SUM(D7:AH7) 当月请假小时合计
    # 工资链
    wage_components_total: float = 0.0     # B34 计入最低工资标准的工资（wage 型工资项）
    perday_allowances_total: float = 0.0   # SUM(D12:AH12) 按出勤津贴（每日标准 × 上班天数）
    fixed_allowances_total: float = 0.0    # SUM(D15:AH15) 固定津贴 / 一次性奖励
    overtime_wage_total: float = 0.0       # 三档加班工资合计（不含固定加班工资）
    overtime_wage_workday: float = 0.0     # 工作日加班 ×1.5
    overtime_wage_restday: float = 0.0     # 休息日加班 ×2
    overtime_wage_holiday: float = 0.0     # 法定节假日加班 ×3
    # 实际参与计算的加班小时（手动或按逐日自动汇总）
    ot_hours_workday: float = 0.0
    ot_hours_restday: float = 0.0
    ot_hours_holiday: float = 0.0
    company_subsidies_included: float = 0.0  # 公司补贴（subsidy 型）合计
    in_wage_part: float = 0.0              # B34 计入最低工资标准的工资
    not_in_wage_part: float = 0.0          # B35 不计入最低工资标准的工资
    # 「计入工资扣除部分 / 不计入工资扣除部分（已经扣除部分）」口径（Excel B24/B25）
    # 与上面 B34/B35 是同一笔应发工资的两种拆分，两者相加都等于 gross_wage
    deduct_part_in: float = 0.0            # B24
    deduct_part_out: float = 0.0           # B25
    gross_wage: float = 0.0                # B23
    # 个人扣除
    personal_social: float = 0.0           # D23 个人社保 = 社保基数 × 个人比例
    big_disease: float = 0.0               # E23 大病医疗补助（手工填写）
    personal_fund: float = 0.0             # F23 个人公积金 = 公积金基数 × 个人比例
    income_tax: float = 0.0                # G23 个人所得税（自动计算 或 手工覆盖）
    personal_deductions_total: float = 0.0  # 个人扣除合计
    after_deduction: float = 0.0           # B26 应发 − 个人扣除
    # 公司承担
    company_social: float = 0.0            # D26 公司社保 = 社保基数 × 公司比例
    company_fund: float = 0.0              # F26 公司公积金 = 公积金基数 × 公司比例
    # 请假扣款
    leave_deduction_days: float = 0.0      # B28 缺勤天数扣款
    leave_deduction_hours: float = 0.0     # B29 请假小时扣款
    leave_deduction_total: float = 0.0     # B27 请假扣款小计（报表里叫「请假扣的总工资」）
    leave_per_day: float = 0.0             # B31 日薪 = (应发 − 个人扣除) ÷ 约定工作天数
    leave_per_hour: float = 0.0            # B32 时薪 = 日薪 ÷ 8（8 = 法定标准工作日）
    # 加班折算单价
    overtime_daily_wage: float = 0.0       # B20 加班日薪 = 加班基数 ÷ 21.75
    overtime_hourly_wage: float = 0.0      # B21 加班时薪 = 加班基数 ÷ (21.75 × 8)
    # 实发
    take_home: float = 0.0                 # B37 实发 = 应发 − 个人扣除 − 请假扣款
    take_home_hourly: float = 0.0          # B38 到手小时工资（÷ 月工作总时长）
    company_hourly_cost: float = 0.0       # B40 公司每小时成本（含公司社保 / 公积金）
    # 合规结论
    min_wage_status: str = ""              # 与月最低工资标准的比较结论
    work_time_legality: str = ""           # "违法" / "不违法"
    company_cost_status: str = ""          # 与非全日制小时最低工资的比较结论
    # 判定结果本身（上面几个 status 是给界面 / 报表显示的文案）：
    # 颜色、图标、徽章一律读下面两个布尔 —— 别再拿文案做子串匹配（文案一改颜色就会跟着错）
    min_wage_ok: bool = False              # 计入最低工资标准的工资 ≥ 月最低工资标准
    work_time_legal: bool = False          # 工时 / 加班是否合法（issues 为空）
    # 工时合规明细（违法时 UI / 报表可以逐条展示）
    work_time_issues: list = field(default_factory=list)  # [str,...]
    daily_ot_over3_days: int = 0                            # 单日加班超 3h 的天数
    groups: list = field(default_factory=list)


# 个税月度预扣率表：(级距上限, 税率, 速算扣除数)
_TAX_BRACKETS = [(3000, 0.03, 0.0), (12000, 0.10, 210.0), (25000, 0.20, 1410.0),
                 (35000, 0.25, 2660.0), (55000, 0.30, 4410.0), (80000, 0.35, 7160.0)]


def _monthly_tax(taxable: float) -> float:
    """按月度税率表计算个税（简化单月预扣，不含专项附加扣除）。"""
    if taxable <= 0:
        return 0.0
    for cap, rate, deduct in _TAX_BRACKETS:
        if taxable <= cap:
            return max(0.0, taxable * rate - deduct)
    return max(0.0, taxable * 0.45 - 15160.0)


def compute(book: model.MonthBook) -> Result:
    """核算一个月的工资与合规结果（纯函数：只读 book，不修改入参）。

    计算顺序（后者依赖前者）：
        出勤统计 → 工时与加班分类 → 工资项归并 → 加班工资 → 应发（gross_wage）
        → 个人扣除 / 公司承担 → 请假扣款 → 实发 → 合规判定 → 报表分组

    口径与规整规则：
        * 金额字段一律过 `_round2`（Decimal + ROUND_HALF_UP），存储值与 UI 显示
          （:,.2f）完全一致；中间步骤也规整，因此子项相加与「直接算」之间
          可能有 ±0.05 元的累积差。
        * 月计薪天数固定 `PAYABLE_DAYS` = 21.75；加班时薪 = 基数 ÷ (21.75 × 8)。
        * 「提供正常劳动天数」与缺勤天数的口径见 `_count_attendance`。
        * 三档加班小时取 `book` 上的手填值（薪酬页填写），不按考勤自动推算；
          逐日的 `overtime_hours` 只汇总成「月加班总时长」，用于合规判定。
        * 约定工作天数 ≤ 0 时不折算日薪 / 时薪（见下方「请假扣款」段）。
    """
    s = book
    counts = _count_attendance(book)
    r = Result(counts=counts)

    # 工时 + 加班分类：合并为单次遍历（原为 4 次独立遍历 book.days）
    total_ot = 0.0
    total_leave = 0.0
    over3_days: list[int] = []           # 单日加班 > 3h 的日号列表（留着算明细）
    # 逐日加班只用于汇总「月加班总时长」（合规判定）；三档加班工资用薪酬页的手填值，
    # 不在这里分桶。
    for d in book.days:
        h = float(d.overtime_hours or 0.0)
        total_ot += h
        total_leave += float(d.leave_hours or 0.0)
        if h > MAX_DAILY_OVERTIME_H:
            over3_days.append(d.day)
    r.total_daily_ot_hours = _f(total_ot)
    r.daily_leave_hours = _f(total_leave)
    r.monthly_work_hours = _f(counts.work * s.hours_per_day + r.total_daily_ot_hours)
    r.daily_ot_over3_days = len(over3_days)

    # 工资项分类（按 PayItem.type 归并）
    pi_wages, pi_subsidies, pi_fixed, pi_perday = _pay_item_totals(book)
    r.wage_components_total = _round2(pi_wages)
    r.company_subsidies_included = _round2(pi_subsidies)
    r.fixed_allowances_total = _round2(pi_fixed)
    r.perday_allowances_total = _round2(pi_perday * counts.work)

    # 加班
    payable8 = PAYABLE_DAYS * 8.0
    r.overtime_hourly_wage = _round2(s.overtime_base / payable8 if payable8 else 0.0)
    r.overtime_daily_wage = _round2(s.overtime_base / PAYABLE_DAYS)
    # 三档加班小时：用户在薪酬页手填，不按考勤自动推算
    r.ot_hours_workday = _f(s.workday_ot_hours)
    r.ot_hours_restday = _f(s.restday_ot_hours)
    r.ot_hours_holiday = _f(s.holiday_ot_hours)
    r.overtime_wage_workday = _round2(config.OT_RATE_WORKDAY * r.ot_hours_workday * r.overtime_hourly_wage)
    r.overtime_wage_restday = _round2(config.OT_RATE_RESTDAY * r.ot_hours_restday * r.overtime_hourly_wage)
    r.overtime_wage_holiday = _round2(config.OT_RATE_HOLIDAY * r.ot_hours_holiday * r.overtime_hourly_wage)
    r.overtime_wage_total = _round2(r.overtime_wage_workday + r.overtime_wage_restday + r.overtime_wage_holiday)

    # 计入最低工资标准的：仅 wage 类型工资项（不含加班工资、不含公司补贴/津贴）
    r.in_wage_part = _round2(r.wage_components_total)
    # 不计入最低工资标准的：津贴、补贴、各类加班工资
    r.not_in_wage_part = _round2(r.perday_allowances_total + r.fixed_allowances_total
                                 + r.company_subsidies_included + s.fixed_overtime_wage
                                 + r.overtime_wage_total)
    r.gross_wage = _round2(r.in_wage_part + r.not_in_wage_part)

    # 「计入工资扣除部分 / 不计入工资扣除部分（已经扣除部分）」（Excel B24/B25）
    #   B24 = SUM(D9:AH9, E18:AH18, G20)
    #       → 计入最低工资标准的工资 + 公司补贴（不含官方社保补贴）+ 固定加班工资
    #   B25 = SUM(D12:AH12, D15:AH15, D18, D20:F20)
    #       → 按出勤津贴 + 固定津贴 + 官方社保补贴 + 三档加班工资
    # 与 B34/B35 是同一总额的另一种分法：两项相加 = gross_wage（应发工资合计）。
    r.deduct_part_in = _round2(r.in_wage_part + r.company_subsidies_included
                               + s.fixed_overtime_wage)
    r.deduct_part_out = _round2(r.not_in_wage_part - r.company_subsidies_included
                                - s.fixed_overtime_wage)

    # 个人扣除
    r.personal_social = _round2(s.personal_social_rate * s.social_base)
    r.big_disease = _round2(s.big_disease)
    r.personal_fund = _round2(s.personal_fund_rate * s.fund_base)
    taxable = r.gross_wage - 5000.0 - r.personal_social - r.personal_fund  # 个税计税基数（5000 元起征）
    r.income_tax = _round2(_monthly_tax(taxable) if s.income_tax_auto else s.income_tax)
    r.personal_deductions_total = _round2(r.personal_social + r.big_disease + r.personal_fund + r.income_tax)
    r.after_deduction = _round2(r.gross_wage - r.personal_deductions_total)

    # 公司承担
    r.company_social = _round2(s.company_social_rate * s.social_base)
    r.company_fund = _round2(s.company_fund_rate * s.fund_base)

    # 请假扣款
    # 约定工作天数缺失或为 0 时，日薪 / 时薪无从计算 —— 一律按 0 计（宁可少扣也不错扣）。
    # 不能退化成「除以 1.0」：那等于把「一天 = 全部应发」当成日薪，
    # 只要当天有请假小时，扣款就能超过整月工资。
    agreed = _f(s.agreed_work_days)
    if agreed > 0:
        r.leave_per_day = _round2(r.after_deduction / agreed)
        r.leave_per_hour = _round2(r.after_deduction / agreed / 8.0)
    else:
        r.leave_per_day = 0.0
        r.leave_per_hour = 0.0
    r.leave_deduction_days = _round2(counts.diff_agreed_normal_labor * r.leave_per_day
                                     if counts.diff_agreed_normal_labor > 0 else 0.0)
    r.leave_deduction_hours = _round2(r.daily_leave_hours * r.leave_per_hour)
    r.leave_deduction_total = _round2(r.leave_deduction_days + r.leave_deduction_hours)

    # 实发
    r.take_home = _round2(r.after_deduction - r.leave_deduction_total)
    r.take_home_hourly = _round2((r.after_deduction - r.leave_deduction_total) / r.monthly_work_hours
                                  if r.after_deduction > 0 and r.monthly_work_hours > 0 else 0.0)
    # 公司每小时成本：分母 = 提供正常劳动天数 × 每日工时。
    # ⚠ 两个因子都可能为 0（hours_per_day 用户可以填 0，存档也可能被手改），
    #   所以必须对整个乘积判 > 0 —— 只判天数会让这里除零崩掉整个核算。
    _cost_hours = counts.normal_labor_days * s.hours_per_day
    r.company_hourly_cost = _round2((r.gross_wage + (r.company_social + r.company_fund))
                                    / _cost_hours if _cost_hours > 0 else 0.0)

    # 合规
    r.min_wage_ok = r.wage_components_total >= s.min_wage
    r.min_wage_status = "不低于月最低工资标准" if r.min_wage_ok else "低于月最低工资标准"

    # 工时与加班合规：分别检查 4 条维度，任一命中 → 违法 + 写入 issues 明细
    issues: list[str] = []
    if r.monthly_work_hours > MAX_MONTHLY_WORK_HOURS:
        issues.append(f"月工时 {r.monthly_work_hours:,.1f}h > {MAX_MONTHLY_WORK_HOURS:g}h 上限")
    if r.total_daily_ot_hours > MAX_MONTHLY_OVERTIME_HOURS:
        issues.append(
            f"月加班总时长 {r.total_daily_ot_hours:,.1f}h > {MAX_MONTHLY_OVERTIME_HOURS:g}h 上限")
    if counts.work > MAX_MONTHLY_WORK_DAYS:
        issues.append(f"实际上班天数 {counts.work} 天 > {MAX_MONTHLY_WORK_DAYS} 天上限")
    if over3_days:
        # 单日加班 > 3h 违法（《劳动法》第 41 条）
        days_label = ",".join(str(d) for d in over3_days)
        if len(over3_days) > 6:
            days_label = ",".join(str(d) for d in over3_days[:6]) + f"…共 {len(over3_days)} 天"
        issues.append(f"单日加班超过 {MAX_DAILY_OVERTIME_H:g}h 的日期：{days_label} 号")
    r.work_time_issues = issues
    r.work_time_legal = not issues
    r.work_time_legality = "违法" if issues else "不违法"

    r.company_cost_status = ("大于非全日制小时最低工资标准"
                             if r.company_hourly_cost >= s.parttime_min
                             else "小于非全日制小时最低工资标准")

    r.groups = _build_groups(book, r)
    return r


def _pay_item_totals(book: model.MonthBook) -> tuple[float, float, float, float]:
    """按 PayItem.type 归并：工资构成 / 公司补贴 / 固定津贴 / 按出勤标准合计。"""
    wages = subsidies = fixed_allow = perday = 0.0
    for it in book.pay_items:
        amt = float(it.amount or 0.0)
        if it.type == "wage":
            wages += amt
        elif it.type == "subsidy":
            subsidies += amt
        elif it.type == "fixed_allow":
            fixed_allow += amt
        elif it.type == "perday_allow":
            perday += amt
    return wages, subsidies, fixed_allow, perday


# 考勤状态 → Counts 计数字段
_STATUS_COUNT_FIELDS = {
    "上班": "work", "休息": "rest", "事假": "personal_leave",
    "病假": "sick_leave", "婚假": "marriage_leave", "丧假": "bereavement_leave",
    "产假": "maternity_leave", "年假": "annual_leave", "其他": "other",
}


def _count_attendance(book: model.MonthBook) -> Counts:
    """按考勤状态 / 标记汇总天数（对应 Excel 的 B15 / B16 口径）。

    * 各状态天数按 `_STATUS_COUNT_FIELDS` 累加（键与 `model.STATUS_LABELS` 对应）
    * `normal_labor_days`（提供正常劳动天数）= 上班 + 婚假 + 丧假 + 产假 + 年假
      + 法定节假日 + 其他视为提供正常劳动的天数
    * `diff_agreed_normal_labor` = 约定工作天数 − 提供正常劳动天数，不 clamp：
      为负表示出勤超出约定，下游按 `> 0` 判断是否要按天扣款
    """
    c = Counts()
    mapping = _STATUS_COUNT_FIELDS
    for d in book.days:
        f = mapping.get(d.status)
        if f is not None:
            setattr(c, f, getattr(c, f) + 1)
        if d.mark == 1:
            c.legal_holiday += 1
        elif d.mark == 2:
            c.provided_normal_labor += 1
        if d.is_weekend_dt(book.year, book.month):
            c.weekend += 1
    c.normal_labor_days = (c.work + c.marriage_leave + c.bereavement_leave
                           + c.maternity_leave + c.annual_leave
                           + c.legal_holiday + c.provided_normal_labor)
    c.diff_agreed_normal_labor = _f(book.agreed_work_days - c.normal_labor_days)
    return c


def _line(label: str, *, value: float | None = None, unit: str = "元",
          text: str | None = None, kind: str = "n", bold: bool = False) -> dict:
    return {"label": label, "value": value, "unit": unit, "text": text,
            "kind": kind, "bold": bold}


def _build_groups(book: model.MonthBook, r: Result) -> list:
    """把核算结果整理成报表分组（标题 + 行），供报表页与 Excel 导出共用。

    每行由 `_line()` 构造：`kind` 取 n（普通）/ i（只读灰字）/ ok（合规）/
    bad（违规）/ sec（组内小标题，只有 `label` 没有值），`bold` 表示加粗合计行。
    """
    c = r.counts
    g = []

    g.append({"title": "出勤统计（天）", "lines": [
        _line("上班", value=c.work, unit="天"),
        _line("休息", value=c.rest, unit="天"),
        _line("事假", value=c.personal_leave, unit="天"),
        _line("病假", value=c.sick_leave, unit="天"),
        _line("婚假", value=c.marriage_leave, unit="天"),
        _line("丧假", value=c.bereavement_leave, unit="天"),
        _line("产假", value=c.maternity_leave, unit="天"),
        _line("年假", value=c.annual_leave, unit="天"),
        _line("其他", value=c.other, unit="天"),
        _line("周末", value=c.weekend, unit="天", kind="i"),
        _line("法定节假日", value=c.legal_holiday, unit="天", kind="i"),
        _line("其他视为提供正常劳动的天数", value=c.provided_normal_labor, unit="天", kind="i"),
    ]})

    g.append({"title": "工时核算", "lines": [
        # 月计薪天数 = 国家规定的 21.75（固定值，不可改；加班时薪/日薪折算用）
        _line("月计薪天数", value=PAYABLE_DAYS, unit="天", kind="i"),
        _line("约定工作天数", value=book.agreed_work_days, unit="天", kind="i"),
        _line("提供正常劳动天数", value=c.normal_labor_days, unit="天", bold=True),
        _line("缺勤天数（约定工作天数 − 提供正常劳动天数）", value=c.diff_agreed_normal_labor, unit="天"),
        _line("工作日加班时长", value=r.ot_hours_workday, unit="小时"),
        _line("休息日加班时长", value=r.ot_hours_restday, unit="小时"),
        _line("法定节假日加班时长", value=r.ot_hours_holiday, unit="小时"),
        _line("月加班总时长", value=r.total_daily_ot_hours, unit="小时"),
        _line("月工作总时长", value=r.monthly_work_hours, unit="小时", bold=True),
    ]})

    # 应发分组按「工资构成 → 加班工资 → 两种口径拆分 → 合计」四段排（用灰字小标题分段）。
    # 加班工资合计 = 三档加班工资 + 固定加班工资（与薪酬页加班卡「加班工资合计」同口径）。
    _ot_wage_subtotal = _round2(r.overtime_wage_total + book.fixed_overtime_wage)
    # 「非加班工资合计」= 基本工资项 + 津贴 + 固定津贴 + 公司补贴（也就是应发里不含加班的部分）。
    # 用「应发 − 加班工资合计」反推（不是把四个分项相加）：这样「非加班合计 + 加班合计 =
    # 应发工资合计」恒等，不会因各分项分别取整而差 1 分。
    _base_wage_subtotal = _round2(r.gross_wage - _ot_wage_subtotal)
    g.append({"title": "工资核算（应发）", "lines": [
        _line("工资构成", kind="sec"),
        _line("计入最低工资标准的工资", value=r.wage_components_total),
        _line("津贴合计（按出勤天数）", value=r.perday_allowances_total),
        _line("固定津贴/一次性奖励合计", value=r.fixed_allowances_total),
        _line("公司补贴", value=r.company_subsidies_included),
        _line("非加班工资合计", value=_base_wage_subtotal, bold=True),
        _line("加班工资", kind="sec"),
        # 加班费的三行计算依据（灰字）：日工资 = 基数 ÷ 月计薪天数 21.75；
        # 小时工资 = 基数 ÷ (21.75 × 8)；下面三档加班工资 = 各自倍数 × 小时工资 × 时长
        _line("加班费计算基数", value=book.overtime_base, kind="i"),
        _line("加班费计算的日工资", value=r.overtime_daily_wage, kind="i"),
        _line("加班费计算的小时工资", value=r.overtime_hourly_wage, kind="i"),
        _line("工作日加班工资", value=r.overtime_wage_workday),
        _line("休息日加班工资", value=r.overtime_wage_restday),
        _line("法定节假日加班工资", value=r.overtime_wage_holiday),
        _line("固定加班工资", value=book.fixed_overtime_wage),
        _line("加班工资合计", value=_ot_wage_subtotal, bold=True),
        _line("两种口径拆分（仅对照，两组相加都等于应发工资）", kind="sec"),
        _line("计入最低工资标准的工资", value=r.in_wage_part),
        _line("不计入最低工资标准的工资", value=r.not_in_wage_part),
        # 与上面两行是同一笔应发工资的另一种拆分（Excel B24/B25 的位置）
        _line("计入工资扣除部分", value=r.deduct_part_in),
        _line("不计入工资扣除部分/已经扣除部分", value=r.deduct_part_out),
        _line("应发工资合计", value=r.gross_wage, bold=True),
    ]})

    g.append({"title": "个人扣除", "lines": [
        _line("个人社保", value=r.personal_social),
        _line("大病医疗补助", value=r.big_disease),
        _line("个人公积金", value=r.personal_fund),
        _line("个人所得税", value=r.income_tax),
        _line("扣除合计", value=r.personal_deductions_total, bold=True),
        _line("应发扣除个人项目后", value=r.after_deduction, bold=True),
    ]})

    # 请假扣款：前两行是「一天 / 一小时扣多少」（灰字，不是扣款金额），后两行才是
    # 按天数 / 小时数乘出来的实际扣款，最后一行是两者相加的总扣款。
    g.append({"title": "请假扣款", "lines": [
        _line("请假一天扣除的工资", value=r.leave_per_day, kind="i"),
        _line("请假一个小时扣除的工资", value=r.leave_per_hour, kind="i"),
        _line("请假扣的天工资", value=r.leave_deduction_days),
        _line("请假扣的小时工资", value=r.leave_deduction_hours),
        _line("请假扣的总工资", value=r.leave_deduction_total, bold=True),
    ]})

    g.append({"title": "实发结果", "lines": [
        _line("实际到手工资", value=r.take_home, bold=True),
        _line("到手小时工资", value=r.take_home_hourly),
        _line("公司社保", value=r.company_social, kind="i"),
        _line("公司公积金", value=r.company_fund, kind="i"),
        _line("公司每小时成本", value=r.company_hourly_cost, kind="i"),
    ]})

    g.append({"title": "合规判定", "lines": [
        _line("计入最低工资标准的工资与月最低工资标准比较", text=r.min_wage_status,
              kind="ok" if r.min_wage_ok else "bad"),
        _line("工作时间是否违法", text=r.work_time_legality,
              kind="ok" if r.work_time_legal else "bad"),
    ] + [
        _line(f"  · {issue}", kind="bad") for issue in r.work_time_issues
    ] + ([
        _line("  · 判定标准：" + compliance_standard_text(), kind="i")
    ] if not r.work_time_issues else []) + [
        # 公司雇佣成本比较为参考信息，不作为合规判定的强制依据
        _line("公司雇佣成本与小时最低工资比较（仅参考）", text=r.company_cost_status, kind="i"),
    ]})
    return g
