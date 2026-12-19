"""参数页渲染与参数模板（保存/套用）。"""
from __future__ import annotations

import json
import os
import traceback

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from . import calc, wages, worker
from .storage import secure_path
from .ui import (LOCKED_INPUT_QSS, NumberSpin, make_lock_banner, make_lock_button,
                 set_busy_button, set_field_locked, set_fields_locked,
                 set_lock_button_state, show_lock_banner)
from .widgets import Card


def _place_label(province: str, region: str, county: str = "") -> str:
    """「省 · 市」或「省 · 市 · 县区」的展示文本（状态栏 / 提示共用）。"""
    return f"{province} · {region}" + (f" · {county}" if county else "")


def _mask_api_url(url: str) -> str:
    """界面提示用：截掉查询串 / 片段的值，避免 `?key=...` 之类的密钥暴露在界面上。"""
    cuts = [i for i in (url.find("?"), url.find("#")) if i >= 0]
    if not cuts:
        return url
    return url[:min(cuts) + 1] + "…"


# 不参与参数模板的字段：跟随内置表或由用户本地填写，存/套模板都不碰
_TEMPLATE_SKIP_ATTRS = frozenset({
    "fund_base", "min_wage", "parttime_min", "overtime_base",
})

class ParamsPageMixin:
    def _fill_params(self):
        b = self._book
        # 三个字段级锁的锁态从设置读取（重启后保持）
        (self._wage_locked, self._ot_base_locked,
         self._fund_base_locked) = self.store.load_base_locks()
        root = self.params_root
        if not hasattr(self, "_params_lay"):
            self._params_lay = QVBoxLayout(root)
            self._params_lay.setContentsMargins(20, 16, 20, 20)
            self._params_lay.setSpacing(12)
        lay = self._params_lay
        # 清空旧子项
        self._clear_layout(lay)
        # 所有由 Card 承载的卡片（用于统一锁定）
        self._params_cards: list[Card] = []
        # 模板条上的「修改类」控件（combo + 4 个按钮）—— 模板条自己也是 Card
        # （见下面 tpl.add_layout → 内部控件会被 set_locked 递归禁用），
        # 这里再列一份是双保险，也是给「锁定只读」一个显式清单。
        self._params_extra_modify_widgets: list = []

        # —— 🔒 只读模式提示横幅（锁定时才显示）——
        self._params_lock_banner = make_lock_banner()
        lay.addWidget(self._params_lock_banner)

        # —— 参数模板条 ——
        tpl = Card(title="", variant="default", margins=(16, 10, 16, 10))
        tpl_inner = QHBoxLayout()
        tpl_inner.setSpacing(10)
        tpl_inner.setContentsMargins(0, 0, 0, 0)
        ttl = QLabel("参数模板")
        ttl.setObjectName("cardTitle")
        self.tpl_combo = QComboBox()
        # 180 只是下限（内容更宽时仍会自动变宽）；设太大在窄窗口会顶宽整张卡片
        self.tpl_combo.setMinimumWidth(180)
        save_tpl = QPushButton("存为模板…")
        save_tpl.clicked.connect(self._save_template)
        rename_tpl = QPushButton("重命名")
        rename_tpl.setToolTip("为当前选中模板更改名称")
        rename_tpl.setStyleSheet(
            "QPushButton{background:#FFFFFF;color:#475467;border:1px solid #E6E8F0;"
            "border-radius:8px;padding:5px 10px;}"
            "QPushButton:hover{background:#F8FAFC;}")
        rename_tpl.clicked.connect(self._rename_template)
        delete_tpl = QPushButton("删除")
        delete_tpl.setToolTip("删除当前选中模板（不可恢复）")
        delete_tpl.setStyleSheet(
            "QPushButton{background:#FFFFFF;color:#D92D20;border:1px solid #FCD0CB;"
            "border-radius:8px;padding:5px 10px;font-weight:600;}"
            "QPushButton:hover{background:#FEF3F2;}")
        delete_tpl.clicked.connect(self._delete_template)
        apply_tpl = QPushButton("套用到本月")
        apply_tpl.setObjectName("primary")
        apply_tpl.clicked.connect(self._apply_template)
        hint_tpl = QLabel("通用参数存为模板（不含最低工资 / 加班费基数 / 公积金基数），新建月份 / 换人时一键套用")
        hint_tpl.setObjectName("secHint")
        hint_tpl.setWordWrap(True)  # 窄窗口时换行，不撑大卡片最小宽度
        tpl_inner.addWidget(ttl)
        tpl_inner.addWidget(self.tpl_combo)
        tpl_inner.addWidget(save_tpl)
        tpl_inner.addWidget(rename_tpl)
        tpl_inner.addWidget(delete_tpl)
        tpl_inner.addWidget(apply_tpl)
        tpl_inner.addStretch(1)
        tpl_inner.addWidget(hint_tpl)
        tpl.add_layout(tpl_inner)
        lay.addWidget(tpl)
        self._refresh_templates()
        # 模板条上的「修改类」控件（combo + 4 个按钮）【锁定时禁用】。
        # ⚠ 它们其实已经被 tpl.add_layout() 追踪（Card 会递归禁用），这里再列一份是双保险，
        # 不要删 —— 万一将来模板条改成不裹 Card，这里还拦着。
        self._params_extra_modify_widgets.extend([
            self.tpl_combo, save_tpl, rename_tpl, delete_tpl, apply_tpl,
        ])
        # 模板条本身也是 Card，参与锁定（即便没有可禁用控件，保留一致性）
        self._params_cards.append(tpl)

        # —— 主题卡（对齐高保真原型：社保公积金 / 工资与工时 / 计薪与请假 / 合规判定）——
        self._param_spins = {}
        cards = QGridLayout()
        cards.setHorizontalSpacing(self._PARAMS_COL_SPACING)
        cards.setVerticalSpacing(12)
        cards.setColumnStretch(0, 1)
        cards.setColumnStretch(1, 1)
        social_card = self._make_social_card()
        wage_card = self._make_wage_card()
        leave_card = self._make_leave_card()
        note_card = self._make_note_card(b)
        self._params_grid = cards
        self._params_grid_cards = [social_card, wage_card, leave_card, note_card]
        for i, c in enumerate(self._params_grid_cards):
            cards.addWidget(c, i // 2, i % 2)
        # 先按两列摆放；紧接着按当前可用宽度修正（窄窗口自动改单列）
        self._params_one_col = False
        lay.addLayout(cards)
        lay.addStretch(1)
        # 4 张内容卡 + 1 张工具条卡
        self._params_cards.extend([social_card, wage_card, leave_card, note_card])
        # 小屏笔记本：可用宽度放不下两列时改单列，避免横向滚动条裁掉右列卡片
        # （窗口 / 视口尺寸变化时由主窗口 _apply_responsive_layouts 再次修正）
        self._register_responsive(self.params_scroll, self._reflow_params_cards)

    # 参数卡两列布局的列间距（与 _fill_params 里的 QGridLayout 保持一致）
    _PARAMS_COL_SPACING = 14

    def _reflow_params_cards(self, viewport_width: int | None = None):
        """按可用宽度在「两列 / 单列」之间切换 4 张参数卡的排列方式。

        参数页两列摆放时的最小宽度 = 左列最宽卡 + 列间距 + 右列最宽卡 + 外边距，
        在 1366×768 / 1280×800 这类笔记本上会超过窗口可用宽度 → 出现横向滚动条、
        右侧卡片被裁掉。这里改为：宽度不足时退化成单列纵向堆叠（内容整宽，只纵向滚动）。

        判定阈值不写死像素，而是按卡片自身的 ``minimumSizeHint()`` 实时计算 ——
        字体 / 显示缩放（DPI）变化时判断依然正确。
        """
        grid = getattr(self, "_params_grid", None)
        cards = getattr(self, "_params_grid_cards", None)
        if grid is None or not cards:
            return  # 参数页尚未构建
        if viewport_width is None:
            scroll = getattr(self, "params_scroll", None)
            viewport_width = scroll.viewport().width() if scroll is not None else 0
        # 左列 = card[0]/card[2]，右列 = card[1]/card[3]
        col_min = [max(cards[c].minimumSizeHint().width(),
                       cards[c + 2].minimumSizeHint().width()) for c in (0, 1)]
        # ⚠ 必须把「页根布局 + 网格自身」的左右边距算进去：只算两张卡的宽度会少算
        # 40px（页边距 20×2），结果在 940~978 这段宽度上仍保持两列 → 横向滚动条
        m_root = self._params_lay.contentsMargins()
        m_grid = grid.contentsMargins()
        two_col_min = (m_root.left() + m_grid.left() + col_min[0]
                       + grid.horizontalSpacing() + col_min[1]
                       + m_grid.right() + m_root.right())
        one_col = viewport_width < two_col_min
        if one_col == getattr(self, "_params_one_col", None):
            return  # 排列方式未变，避免每次 resize 都重排
        self._params_one_col = one_col
        for c in cards:
            grid.removeWidget(c)
        grid.setColumnStretch(1, 0 if one_col else 1)
        for i, c in enumerate(cards):
            grid.addWidget(c, i if one_col else i // 2, 0 if one_col else i % 2)

    def _set_params_locked(self, locked: bool):
        """锁定只读模式：所有 Card.set_locked 统一禁用内部控件 + 工具条独立禁用。"""
        # 1) 5 张卡片（含模板条）统一禁用内部交互控件
        for card in getattr(self, "_params_cards", []):
            try:
                card.set_locked(locked)
            except Exception:
                pass
        # 2) 模板条额外控件（同上：与 Card 的递归禁用重叠，双保险）
        for w in getattr(self, "_params_extra_modify_widgets", []):
            try:
                w.setEnabled(not locked)
            except Exception:
                pass
        # 3) 所有 spin 视觉反馈（背景变灰 + 文本变深灰；锁定月必须 override）
        for sp in (getattr(self, "_param_spins", {}) or {}).values():
            set_field_locked(sp, locked)
        # 4) 锁定横幅
        show_lock_banner(getattr(self, "_params_lock_banner", None), locked)
        # 5) 月份解锁（非整月只读）后：重放字段级锁定，避免最低工资相关字段被一并解锁
        if not locked:
            self._apply_param_field_locks()

    def _apply_param_field_locks(self):
        """月份解锁后，重放三个字段的锁定状态。

        解锁月份 ≠ 解除字段自身锁定：_wage_locked 禁止手改最低工资（仍接受
        地区切换 / API / 本地表填充）；_ot_base_locked / _fund_base_locked
        锁定时跟随月最低工资。Card.set_locked(False) 会无条件恢复卡片内
        所有控件可编辑，因此这里把仍处于字段级锁定的输入框重新禁用 + 置灰。
        """
        if getattr(self, "_is_locked", False):
            return
        spins = getattr(self, "_param_spins", {}) or {}
        # 1) 最低工资两行
        wage_locked = bool(getattr(self, "_wage_locked", True))
        set_fields_locked([spins.get(a) for a in ("min_wage", "parttime_min")],
                          wage_locked)
        # 2) 加班费计算基数
        ot_locked = bool(getattr(self, "_ot_base_locked", True))
        set_field_locked(spins.get("overtime_base"), ot_locked)
        # 3) 公积金缴费基数
        fund_locked = bool(getattr(self, "_fund_base_locked", True))
        set_field_locked(spins.get("fund_base"), fund_locked)

    def _add_spin_field(self, card, attr: str, label: str, decimals: int = 2,
                        step: float = 1.0, suffix: str = "", tip: str = "",
                        row_extra=None, row_spacing: int | None = None,
                        locked: bool = False):
        """往卡片里加一行「标签 + 数字输入」（可选同行按钮 / 下方小字提示）。

        统一完成：建控件 → 绑 _on_numeric → 登记 _param_spins（锁定与取值靠它）。
        返回 NumberSpin，调用方可在其上追加联动（如最低工资 → 加班费基数）。
        """
        box = QVBoxLayout()
        box.setSpacing(3)
        lab_l = QLabel(label)
        lab_l.setObjectName("fldLabel")
        # minimum=0：参数页这些字段全是「基数 / 比例 / 工时 / 天数 / 最低工资」，
        # 负数没有意义；尤其 hours_per_day 会被拿去当分母（工时为 0 或负数
        # 会让核算出现除零/负值），从输入端就挡住。
        spin = NumberSpin(decimals=decimals, step=step, minimum=0.0)
        spin.setValue(float(getattr(self._book, attr) or 0.0))
        if suffix:
            spin.setSuffix(f" {suffix}")
        spin.setEnabled(not locked)
        if locked:
            spin.setStyleSheet(LOCKED_INPUT_QSS)
        spin.valueChanged.connect(lambda _, a=attr: self._on_numeric(a))
        self._param_spins[attr] = spin
        box.addWidget(lab_l)
        if row_extra is None:
            box.addWidget(spin)
        else:
            row = QHBoxLayout()
            if row_spacing is not None:
                row.setSpacing(row_spacing)
            row.addWidget(spin, 1)
            row.addWidget(row_extra)
            box.addLayout(row)
        if tip:
            t = QLabel(tip)
            t.setObjectName("secHint")
            t.setWordWrap(True)
            box.addWidget(t)
        card.add_layout(box)
        return spin

    def _make_social_card(self):
        """社保 / 公积金卡。
        仅 fund_base（公积金缴费基数）默认上锁跟随 min_wage；
        其余字段（社保基数、比例等）保持普通可编辑。"""
        card = Card("社保 / 公积金",
                    hint="五险一金基数与比例（比例填小数，0.105 = 10.5%；公积金基数默认=最低工资，可点 🔓 解锁手动改）")
        b = self._book

        # —— 普通字段：社保缴费基数 + 4 个比例 ——
        for lab, attr, dec, step, suf, tip in [
            ("社保缴费基数", "social_base", 2, 100, "元", ""),
            ("个人社保比例", "personal_social_rate", 3, 0.001, "", "小数，0.105 = 10.5%"),
            ("公司社保比例", "company_social_rate", 3, 0.001, "", "小数，0.24 = 24%"),
            ("个人公积金比例", "personal_fund_rate", 3, 0.001, "", "小数，0.07 = 7%"),
            ("公司公积金比例", "company_fund_rate", 3, 0.001, "", "小数，0.07 = 7%"),
        ]:
            self._add_spin_field(card, attr, lab, decimals=dec, step=step,
                                 suffix=suf, tip=tip)

        # —— 公积金缴费基数：带锁（锁态由 _fill_params 从设置读入）——
        self._fund_base_lock_btn = make_lock_button(
            "锁定时自动等于月最低工资；点击解锁可手动改为不同值",
            self._toggle_fund_base_lock)
        set_lock_button_state(self._fund_base_lock_btn, self._fund_base_locked)

        box = QVBoxLayout()
        box.setSpacing(3)
        lab_l = QLabel("公积金缴费基数")
        lab_l.setObjectName("fldLabel")
        fund_spin = NumberSpin(decimals=2, step=100, minimum=0.0)
        # ⚠ minimum=0：不传就是默认的 -1e12，解锁后可以直接填负数 →
        #   公积金金额算成负数且没有任何提示（同 _add_spin_field 的口径）。
        # 如果被锁定，立即同步当前 min_wage；否则保留 book 里的值
        fund_init = float(getattr(b, "fund_base") or 0.0)
        # 锁定态只在「还没填过」（<=0）时用最低工资补空白；已保存的值一律保留
        #（重建时无条件覆盖会让手填值在打开软件 / 切月后被最低工资顶掉）
        if self._fund_base_locked and b is not None and fund_init <= 0:
            mw = float(getattr(b, "min_wage") or 0.0)
            if mw > 0:
                fund_init = mw
                setattr(b, "fund_base", mw)
        fund_spin.setValue(fund_init)
        fund_spin.setSuffix(" 元")
        set_field_locked(fund_spin, self._fund_base_locked)
        fund_spin.valueChanged.connect(lambda _, a="fund_base": self._on_numeric(a))
        self._param_spins["fund_base"] = fund_spin
        self._fund_base_spin = fund_spin
        box.addWidget(lab_l)
        row = QHBoxLayout()
        row.addWidget(fund_spin, 1)
        row.addWidget(self._fund_base_lock_btn)
        box.addLayout(row)
        tip = QLabel("默认与本地月最低工资同步；如需特殊基数，请点击右侧「🔒」解锁后修改")
        tip.setObjectName("secHint")
        tip.setWordWrap(True)
        box.addWidget(tip)
        card.add_layout(box)
        return card

    def _make_leave_card(self):
        """计薪与请假卡：约定工作天数 + 一键填入「提供正常劳动天数」。"""
        card = Card("计薪与请假",
                    hint="月计薪天数按国家规定固定 21.75 天；缺勤扣款基准：约定工作天数 − 提供正常劳动天数")

        fill_btn = QPushButton("一键填入提供正常劳动天数")
        fill_btn.setToolTip("按当前考勤统计，自动把「提供正常劳动天数」填入约定工作天数")
        fill_btn.setCursor(Qt.PointingHandCursor)
        fill_btn.setObjectName("ghost")
        fill_btn.clicked.connect(self._on_fill_agreed_work_days)
        self._fill_agreed_btn = fill_btn  # 锁定时禁用

        self._add_spin_field(card, "agreed_work_days", "约定工作天数",
                             decimals=2, step=0.5, suffix="天",
                             row_extra=fill_btn, row_spacing=8)
        return card

    def _make_note_card(self, b):
        """备注 / 姓名卡。"""
        card = Card("备注 / 姓名", hint="用于区分历史月份")
        note = QLineEdit(b.note)
        note.setPlaceholderText("例如：张三 · 工资核算")
        # textEdited 只在用户输入时触发 —— 套用模板回填（setText）不会反向触发保存
        # （与相关单位页的名称 / 编号框同一口径）
        note.textEdited.connect(self._on_note)
        card.add_widget(note)
        self._note_edit = note  # 锁定时禁用
        return card

    def _make_wage_card(self):
        """工资与工时标准卡：省份+城市+县区三级级联，切省/市/县区用内置官方表自动填最低工资。

        县区选「（全市）」表示按市标准；县区级差异（如安徽四档、四川成都县市等）见
        app/county_wages.py。
        ⚠ 这里不会自动联网：取 API 数据必须用户点「🌐 联网查询」（两个来源各自独立）。
        """
        card = Card("工资与工时标准",
                    hint="选择工作地后自动填入内置官方标准；也可以点「联网查询」用 API 取数"
                         "（两个来源各自独立，不会自动互相替换）")

        # —— API 配置提示行（文案统一由 _refresh_api_hint 生成）——
        apis = self.store.load_settings()
        api_row = QLabel("")
        api_row.setObjectName("secHint")
        api_row.setWordWrap(True)
        card.add_widget(api_row)
        self._api_hint_label = api_row  # 保存引用供刷新
        self._refresh_api_hint()

        api_btn = QPushButton("⚙️ API 设置")
        api_btn.setObjectName("ghost")
        api_btn.setCursor(Qt.PointingHandCursor)
        api_btn.clicked.connect(self._open_api_settings)
        card.add_widget(api_btn)
        self._api_settings_btn = api_btn  # 锁定时禁用

        # —— 省份 + 地级市 + 县区 三级级联行 + 获取按钮 ——
        prow = QHBoxLayout()
        prow.setSpacing(8)
        plab = QLabel("工作地")
        plab.setObjectName("fldLabel")
        self._province_combo = QComboBox()
        self._province_combo.setMinimumWidth(100)
        self._province_combo.addItem("请选择省份")
        for p in wages.PROVINCES:
            self._province_combo.addItem(p)
        self._region_combo = QComboBox()
        self._region_combo.setMinimumWidth(110)
        self._region_combo.setEnabled(False)  # 未选省份前禁用
        self._county_combo = QComboBox()
        self._county_combo.setMinimumWidth(120)
        self._county_combo.setEnabled(False)  # 未选城市前禁用
        self._province_combo.currentTextChanged.connect(self._on_province_changed)
        self._region_combo.currentTextChanged.connect(self._on_region_changed)
        self._county_combo.currentIndexChanged.connect(self._on_county_changed)
        # —— 两个取数按钮：各自独立，点哪个用哪个（用户 2026-10-07 口径）——
        local_btn = QPushButton("📋 用本地表")
        local_btn.setToolTip("只用软件内置的全国官方最低工资表填入（不联网、最快最准）")
        local_btn.setCursor(Qt.PointingHandCursor)
        local_btn.clicked.connect(self._on_click_fetch_wage_local)
        net_btn = QPushButton("🌐 联网查询（API）")
        net_btn.setToolTip("只调用你在「⚙️ API 设置」里配的 API，不回退内置表\n"
                           "模型可能给出过期或串省的标准，请核对后再保存")
        net_btn.setCursor(Qt.PointingHandCursor)
        net_btn.clicked.connect(self._on_click_fetch_wage_api)
        prow.addWidget(plab)
        prow.addWidget(self._province_combo, 1)
        prow.addWidget(self._region_combo, 1)
        prow.addWidget(self._county_combo, 1)
        card.add_layout(prow)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        brow.addWidget(local_btn, 1)
        brow.addWidget(net_btn, 1)
        card.add_layout(brow)
        self._fetch_wage_btn = local_btn      # 锁定时禁用
        self._fetch_wage_api_btn = net_btn    # 锁定时禁用

        # 从 settings 恢复上次选择；若无则默认 安徽 · 池州（全市）
        # 恢复期间用 blockSignals 跳过级联信号（此时卡片状态变量如 _ot_base_locked 尚未创建）；
        # 城市/县区名无效（脏存档）时由下拉自动回退到首项，不影响数据打开。
        self._province_combo.blockSignals(True)
        self._region_combo.blockSignals(True)
        self._county_combo.blockSignals(True)
        saved_p = apis.get("province")
        saved_r = apis.get("region")
        saved_c = apis.get("county") or ""
        if saved_p and self._province_combo.findText(saved_p) >= 0:
            self._province_combo.setCurrentText(saved_p)
            self._reload_cities(saved_p, saved_r or None)
            self._fill_counties(saved_p, self._region_combo.currentText(), saved_c)
        else:
            idx_p = self._province_combo.findText("安徽")
            if idx_p >= 0:
                self._province_combo.setCurrentIndex(idx_p)
                self._reload_cities("安徽", "池州")
                self._fill_counties("安徽", "池州", "")
        self._province_combo.blockSignals(False)
        self._region_combo.blockSignals(False)
        self._county_combo.blockSignals(False)

        # —— 最低工资两行（锁态由 _fill_params 从设置读入；API 成功填充前值为 model 默认 2330/23.5）——
        self._wage_lock_btn = make_lock_button(
            "锁定时保持 API 自动填充值；点击解锁可手动修改", self._toggle_wage_lock)
        set_lock_button_state(self._wage_lock_btn, self._wage_locked)

        self._min_wage_spin = None
        for attr, label, suf in [
            ("min_wage", "月最低工资", "元"),
            ("parttime_min", "非全日制小时最低工资", "元/时"),
        ]:
            spin = self._add_spin_field(
                card, attr, label, decimals=2, step=1, suffix=suf,
                row_extra=self._wage_lock_btn if attr == "min_wage" else None,
                locked=self._wage_locked)
            if attr == "min_wage":
                # 最低工资还须联动「加班费计算基数」与「公积金缴费基数」
                spin.valueChanged.connect(
                    lambda v: (self._sync_ot_base_with_min_wage(v),
                               self._sync_fund_base_with_min_wage(v)))
                self._min_wage_spin = spin

        # —— 加班费计算基数（独立锁；锁态由 _fill_params 从设置读入）——
        self._ot_base_lock_btn = make_lock_button(
            "锁定时自动等于月最低工资；点击解锁可手动改为不同值",
            self._toggle_ot_base_lock)
        set_lock_button_state(self._ot_base_lock_btn, self._ot_base_locked)

        box = QVBoxLayout()
        box.setSpacing(3)
        lab_l = QLabel("加班费计算基数")
        lab_l.setObjectName("fldLabel")
        ot_spin = NumberSpin(decimals=2, step=1, minimum=0.0)
        # ⚠ minimum=0：同公积金基数，负基数会让加班工资变成负数（默认值是 -1e12）。
        ot_init = float(getattr(self._book, "overtime_base") or 0.0)
        # 锁态只在「还没填过」（<=0）时用最低工资补空白；已保存的值一律保留
        if self._ot_base_locked and self._book is not None and ot_init <= 0:
            mw = float(getattr(self._book, "min_wage") or 0.0)
            if mw > 0:
                ot_init = mw
                setattr(self._book, "overtime_base", mw)
        ot_spin.setValue(ot_init)
        ot_spin.setSuffix(" 元")
        set_field_locked(ot_spin, self._ot_base_locked)
        ot_spin.valueChanged.connect(lambda _, a="overtime_base": self._on_numeric(a))
        self._param_spins["overtime_base"] = ot_spin
        self._ot_base_spin = ot_spin
        box.addWidget(lab_l)
        row = QHBoxLayout()
        row.addWidget(ot_spin, 1)
        row.addWidget(self._ot_base_lock_btn)
        box.addLayout(row)
        tip = QLabel("默认与本地月最低工资同步；如需特殊基数，请点击右侧「🔒」解锁后修改")
        tip.setObjectName("secHint")
        tip.setWordWrap(True)
        box.addWidget(tip)
        card.add_layout(box)

        # —— 其余字段（始终可编辑）——
        # 「24 小时内工时」= 第 N 次下班 → 第 N+1 次上班结束这一个周期内实际工作的小时数
        #（Excel B17；正常一个周期就是 24 小时，排班异常时就不是 24 小时）
        note_24h = ("备注：第 N 次下班 → 第 N+1 次上班结束的 24 小时"
                    "（一个周期应为 24 小时；不是 24 小时说明排班有问题）")
        hp = self._add_spin_field(card, "hours_per_day", "24小时内工时",
                                  decimals=2, step=0.5, suffix="小时", tip=note_24h)
        hp.setToolTip("24 小时内工时：第 N 次下班到第 N+1 次上班结束这 24 小时里"
                      "实际工作的小时数\n正常一个周期就是 24 小时；"
                      "不是 24 小时说明排班有问题")

        # 初始化完成：按已选的省+市+县区填入本地表数值
        # ⚠ 只有「新建月份」才覆盖；载入已有月份只补空白值 —— 否则每次打开软件
        #   都会把手填的最低工资 / 加班费计算基数 / 公积金缴费基数改回内置表数值。
        default_p = self._province_combo.currentText() if hasattr(self, "_province_combo") else ""
        default_r = self._region_combo.currentText() if hasattr(self, "_region_combo") else ""
        default_c = self._selected_county()
        if default_p and default_p != "请选择省份" and default_r:
            self._apply_region_local(
                default_p, default_r, default_c,
                overwrite=bool(getattr(self, "_region_fill_on_build", False)))

        return card

    def _reload_cities(self, province: str, selected: str | None = None) -> str:
        """重建城市下拉（省→市），返回当前城市文本。

        用 `wages.get_regions`（官方档位顺序，与鸿蒙端一致）：默认第一市
        广东=深圳、福建=厦门；`get_cities` 是名录（行政区划）顺序，只用于校验/展示。
        """
        cities = wages.get_regions(province)
        cb = self._region_combo
        cb.blockSignals(True)
        cb.clear()
        for c in cities:
            cb.addItem(c)
        cb.setEnabled(bool(cities))
        if selected:
            idx = cb.findText(selected)
            if idx >= 0:
                cb.setCurrentIndex(idx)
        elif cities:
            cb.setCurrentIndex(0)
        cb.blockSignals(False)
        return cb.currentText() if cities else ""

    def _fill_counties(self, province: str, city: str, selected: str = "") -> str:
        """重建县区下拉；首项「（全市）」data 为空（按市标准）。返回选中的县区名。"""
        counties = wages.get_counties(province, city)
        cb = self._county_combo
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("（全市）", "")
        for c in counties:
            cb.addItem(c, c)
        cb.setEnabled(bool(counties))
        idx = cb.findData(selected) if selected else -1
        cb.setCurrentIndex(idx if idx >= 0 else 0)
        cb.blockSignals(False)
        return str(cb.currentData() or "")

    def _selected_county(self) -> str:
        """当前县区；「（全市）」的 data 为空 → 返回 ""（按市标准）。"""
        cb = getattr(self, "_county_combo", None)
        if cb is None or not cb.isEnabled():
            return ""
        return str(cb.currentData() or "")

    def _on_fill_agreed_work_days(self):
        """点击「一键填入提供正常劳动天数」：用 calc 统计出的 normal_labor_days 填充。"""
        if self._loading or not self._book:
            return
        if getattr(self, "_is_locked", False):
            return
        try:
            r = self._last_result if self._last_result is not None else calc.compute(self._book)
            normal_days = float(r.counts.normal_labor_days or 0.0)
        except Exception as ex:
            self._set_status(f"统计提供正常劳动天数失败：{ex}", False)
            return
        spin = self._param_spins.get("agreed_work_days")
        if spin is None:
            return
        spin.blockSignals(True)
        spin.setValue(normal_days)
        spin.blockSignals(False)
        setattr(self._book, "agreed_work_days", normal_days)
        self._changed()
        self._set_status(f"已按考勤填入约定工作天数：{normal_days:g} 天", True)

    def _on_click_fetch_wage_local(self):
        """「📋 用本地表」：纯本地取值，不联网（表里没有该地区则提示改用联网查询）。"""
        if getattr(self, "_is_locked", False):
            return
        province = self._province_combo.currentText() if hasattr(self, "_province_combo") else ""
        region = self._region_combo.currentText() if hasattr(self, "_region_combo") else ""
        if not province or province == "请选择省份" or not region:
            self._set_status("请先选择省份和地区", False)
            return
        self._apply_region_local(province, region, self._selected_county())

    def _on_click_fetch_wage_api(self):
        """「🌐 联网查询」：只走 API，失败就报原因（不回退内置表）。"""
        if getattr(self, "_is_locked", False):
            return
        province = self._province_combo.currentText() if hasattr(self, "_province_combo") else ""
        region = self._region_combo.currentText() if hasattr(self, "_region_combo") else ""
        if not province or province == "请选择省份" or not region:
            self._set_status("请先选择省份和地区", False)
            return
        self._fetch_wage_api(province, region, self._selected_county())

    def _apply_region_local(self, province: str, region: str, county: str = "",
                            *, overwrite: bool = True):
        """只从内置静态表取值填入（切省/市/县区、「📋 用本地表」时使用），不调 API。

        ``county`` 为空表示按市标准（新标准下的「（全市）」）；县区级差异见
        app/county_wages.py。
        ``overwrite=False`` 只给「参数页重建」用：只补空白（<=0）的字段，不覆盖已保存的
        数值 —— 否则每次打开软件 / 切月回来，手填的最低工资、加班费计算基数、公积金
        缴费基数都会被内置表数值改掉。
        """
        if self._book is None:
            return
        place = _place_label(province, region, county)
        local = wages.fetch_local(province, region, county or None)
        if local is None:
            if overwrite:
                self._set_status(
                    f"{place} 不在内置表里，请用「🌐 联网查询」或手动输入", False)
            return
        monthly = float(local["min_wage"])
        hourly = float(local["parttime_min"])
        changed = False
        for attr, v in [("min_wage", monthly), ("parttime_min", hourly)]:
            spin = self._param_spins.get(attr)
            if spin is None:
                continue
            if not overwrite and float(getattr(self._book, attr) or 0.0) > 0:
                continue
            spin.blockSignals(True)
            spin.setValue(v)
            spin.blockSignals(False)
            setattr(self._book, attr, v)
            changed = True
        if not changed:
            return
        if overwrite:
            # 用户明确要「按这个地区填」→ 锁定态的两个基数跟着新标准走
            if self._ot_base_locked:
                self._sync_ot_base_with_min_wage(monthly)
            if getattr(self, "_fund_base_locked", False):
                self._sync_fund_base_with_min_wage(monthly)
        else:
            # 重建（只补空白）→ 只给「还没填过」的基数补默认，已保存的值一律不动
            mw = float(getattr(self._book, "min_wage") or 0.0)
            if self._ot_base_locked and float(getattr(self._book, "overtime_base") or 0.0) <= 0:
                self._sync_ot_base_with_min_wage(mw)
            if (getattr(self, "_fund_base_locked", False)
                    and float(getattr(self._book, "fund_base") or 0.0) <= 0):
                self._sync_fund_base_with_min_wage(mw)
        self._changed()
        self._set_status(f"已按 {place} 填入本地官方最低工资标准", True)

    def _open_api_settings(self):
        """弹出 API 设置对话框：服务商模板 + API 地址 + 模型名 + Key + 测试连接。"""
        from PySide6.QtWidgets import QDialog, QFormLayout, QDialogButtonBox
        settings = self.store.load_settings()
        dlg = QDialog(self)
        dlg.setWindowTitle("最低工资 / 节假日 API 设置")
        dlg.setMinimumWidth(480)
        form = QFormLayout(dlg)

        # OpenAI 兼容服务商模板（不含本地服务；「手动输入」可接任意 https 兼容端点）
        # 注意：没有「默认」服务商，默认停在「手动输入」，用哪个由用户选
        providers = [
            # (显示名, api_base, 该服务商常用 model)
            ("Agnes", "https://apihub.agnes-ai.com/v1", "agnes-2.5-flash"),
            ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
            ("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-max"),
            ("Kimi (Moonshot)", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
            ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-plus"),
            ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
            ("硅基流动", "https://api.siliconflow.cn/v1", "Qwen2.5-7B-Instruct"),
            ("火山方舟 (豆包)", "https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-1-32k"),
            ("腾讯混元", "https://api.hunyuan.cloud.tencent.com/v1", "hunyuan-turbos-latest"),
            ("零一万物", "https://api.lingyiwanwu.com/v1", "yi-lightning"),
        ]
        current_url = (settings.get("api_url") or "").rstrip("/")
        # 模型名没有默认值：没填就是空，联网查询会提示去填
        current_model = settings.get("api_model") or ""

        prov_combo = QComboBox()
        prov_combo.addItem("手动输入", "")
        for name, base, _m in providers:
            prov_combo.addItem(f"{name} · {base}", base)
        # 若已存地址命中某服务商，自动选中它（便于修改 Key/模型）
        matched = next((i for i, (_n, base, _m) in enumerate(providers)
                        if current_url == base.rstrip("/")), -1)
        if matched >= 0:
            prov_combo.setCurrentIndex(matched + 1)
        form.addRow("服务商", prov_combo)

        url_edit = QLineEdit(settings.get("api_url", ""))
        url_edit.setPlaceholderText("https://api.deepseek.com/v1")
        model_edit = QLineEdit(current_model)
        model_edit.setPlaceholderText("如 deepseek-chat / qwen-max / glm-4-plus")
        key_edit = QLineEdit(settings.get("api_key", ""))
        key_edit.setPlaceholderText("可选（云端服务需填 Key）")
        key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("API 地址", url_edit)
        form.addRow("模型名", model_edit)
        form.addRow("API Key", key_edit)

        def _on_provider_changed(idx: int):
            base = prov_combo.itemData(idx)
            if not base:
                return  # 手动输入：不覆盖已有填写
            url_edit.setText(base)
            for _n, _b, m in providers:
                if _b == base:
                    model_edit.setText(m)
                    break

        prov_combo.currentIndexChanged.connect(_on_provider_changed)

        def _show_test_result(ok: bool, msg: str):
            # 对话框可能已被用户关闭：此时不能再弹窗（控件已销毁）
            try:
                if ok:
                    QMessageBox.information(dlg, "测试连接", msg)
                else:
                    QMessageBox.warning(dlg, "测试连接失败", msg)
            except RuntimeError:
                pass

        def _run_test():
            url_text = url_edit.text().strip()
            if not url_text:
                QMessageBox.warning(dlg, "测试连接", "请先填写 API 地址")
                return
            try:
                test_btn.setEnabled(False)
                test_btn.setText("⏳ 测试中…")
            except RuntimeError:
                return
            # 网络请求放后台：否则 15 秒超时期间主窗口与对话框都会冻结
            dlg._test_call = worker.run_async(
                lambda: wages.test_connection(
                    url_text, key_edit.text().strip(),
                    api_model=model_edit.text().strip() or None),
                on_done=lambda res: _show_test_result(*res),
                on_failed=lambda msg: _show_test_result(False, f"网络请求失败：{msg}"),
                on_finished=lambda: _restore_test_btn(),
            )

        def _restore_test_btn():
            try:
                test_btn.setEnabled(True)
                test_btn.setText("测试连接")
            except RuntimeError:
                pass  # 对话框已关闭

        test_btn = QPushButton("测试连接")
        test_btn.setCursor(Qt.PointingHandCursor)
        test_btn.setToolTip("用当前填写的地址/Key/模型发一条消息验证能否连通")
        test_btn.clicked.connect(_run_test)
        form.addRow("", test_btn)

        hint = QLabel("保存后「🌐 联网查询」「🌐 API 一键铺」会用它；"
                      "内置表与联网数据各自独立，点哪个按钮就用哪个，不自动互相替换。")
        hint.setObjectName("secHint")
        hint.setWordWrap(True)
        form.addRow("", hint)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(btns)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            url_text = url_edit.text().strip()
            # 强制 HTTPS：禁止 http://，避免 Bearer Token 在网络中明文传输
            if url_text and not url_text.lower().startswith("https://"):
                QMessageBox.warning(self, "不安全的 API 地址",
                                    "为保护 API Key 传输安全，API 地址必须以 https:// 开头。\n"
                                    "请改用 HTTPS 地址后重试。")
                return
            settings["api_url"] = url_text
            model_text = model_edit.text().strip()
            if model_text:
                settings["api_model"] = model_text
            else:
                settings.pop("api_model", None)
            key_text = key_edit.text().strip()
            if key_text:
                settings["api_key"] = key_text
            else:
                settings.pop("api_key", None)
            self.store.save_settings(settings)
            self._refresh_api_hint()
            # 配置完 API 不再自动获取，用户点按钮才取

    def _refresh_api_hint(self):
        """刷新 API 状态提示文字。"""
        if not hasattr(self, "_api_hint_label"):
            return
        settings = self.store.load_settings()
        api_url = settings.get("api_url", "")
        if api_url:
            api_model = settings.get("api_model") or "（未填，联网查询会失败）"
            key_tag = "已填 Key" if settings.get("api_key") else "无 Key（供不校验 Key 的网关）"
            self._api_hint_label.setText(
                f"✅ 已配置 API：{_mask_api_url(api_url)} · 模型 {api_model} · {key_tag}\n"
                "「🌐 联网查询」「🌐 API 一键铺」会用它；点「📋 用本地表」则完全不联网")
        else:
            self._api_hint_label.setText(
                "ℹ️ 未配置 API：最低工资/节假日都用内置官方表；"
                "未公布年份（如次年）可配 API 后用「🌐 联网查询」获取")

    def _on_province_changed(self, text: str):
        """省份下拉切换 → 重建城市/县区列表 → 保存 settings → 自动用本地表填最低工资。"""
        if getattr(self, "_is_locked", False):
            return
        settings = self.store.load_settings()
        if text and text != "请选择省份":
            settings["province"] = text
            default_r = self._reload_cities(text)
            if default_r:
                county = self._fill_counties(text, default_r, "")
                settings["region"] = default_r
                settings.pop("county", None)
                self._apply_region_local(text, default_r, county)
        else:
            settings.pop("province", None)
            settings.pop("region", None)
            settings.pop("county", None)
            self._reload_cities("")
            self._fill_counties("", "", "")
        self.store.save_settings(settings)

    def _on_region_changed(self, text: str):
        """城市下拉切换 → 重建县区列表 → 保存 settings → 自动用本地表填最低工资。"""
        if getattr(self, "_is_locked", False):
            return
        province = self._province_combo.currentText()
        if not province or province == "请选择省份" or not text:
            return
        county = self._fill_counties(province, text, "")
        settings = self.store.load_settings()
        settings["region"] = text
        settings.pop("county", None)
        self.store.save_settings(settings)
        self._apply_region_local(province, text, county)

    def _on_county_changed(self, _idx: int = 0):
        """县区下拉切换 → 保存 settings → 自动用本地表填最低工资。"""
        if getattr(self, "_is_locked", False):
            return
        province = self._province_combo.currentText()
        region = self._region_combo.currentText()
        if not province or province == "请选择省份" or not region:
            return
        county = self._selected_county()
        settings = self.store.load_settings()
        if county:
            settings["county"] = county
        else:
            settings.pop("county", None)
        self.store.save_settings(settings)
        self._apply_region_local(province, region, county)

    def _fetch_wage_api(self, province: str, region: str, county: str = ""):
        """联网查询最低工资（异步）：只认 API 结果，失败则报原因，不拿内置表顶上。

        网络请求放后台线程：API 调用可能等十几秒，若在主线程同步调用
        整个界面会在此期间完全冻结（用户感受是“卡死”）。
        """
        if self._book is None:
            return
        settings = self.store.load_settings()
        api_url = settings.get("api_url", "")
        api_key = settings.get("api_key", "")
        api_model = settings.get("api_model") or None
        year, month = self._book.year, self._book.month
        place = _place_label(province, region, county)
        self._set_busy_wage_btn(True)
        self._set_status(f"正在联网查询 {place} 的最低工资…", True)
        self._wage_call = worker.run_async(
            lambda: wages.fetch_wage_api(api_url, api_key, year, month, province, region,
                                         api_model=api_model, county=county),
            on_done=lambda data: self._on_wage_fetched(
                province, region, year, month, data, county),
            on_failed=lambda msg: self._set_status(f"联网查询最低工资失败：{msg}", False),
            on_finished=lambda: self._set_busy_wage_btn(False),
        )

    def _set_busy_wage_btn(self, busy: bool):
        """联网查询按钮的忙碌态（禁用 + 文案）；旧控件已销毁时会自动忽略。"""
        set_busy_button(getattr(self, "_fetch_wage_api_btn", None), busy,
                        "⏳ 查询中…", "🌐 联网查询（API）",
                        enabled=not getattr(self, "_is_locked", False))

    def _on_wage_fetched(self, province: str, region: str,
                         year: int, month: int, data: dict | None,
                         county: str = ""):
        """后台取回最低工资后的落值（主线程执行）。"""
        if self._book is None:
            return
        place = _place_label(province, region, county)
        # 等待期间用户可能切走了月份：丢弃结果，避免覆盖其它月份的数据
        if (self._book.year, self._book.month) != (year, month):
            self._set_status(
                f"{year}-{month:02d} 的最低工资已取回，但当前月份已切换，结果未套用", False)
            return
        # 等待期间用户锁定了本月：写入只停在内存、_changed 被 _is_locked 拦下不会落盘
        # → 界面看着变了、文件里没有（切月回来就"消失"），所以直接丢弃。
        if getattr(self, "_is_locked", False):
            self._set_status(
                f"{year}-{month:02d} 的最低工资已取回，但本月已锁定，结果未套用", False)
            return
        if data is None:
            self._set_status(f"联网查询 {place} 未返回数据", False)
            return
        monthly = float(data.get("min_wage") or 0)
        hourly = float(data.get("parttime_min") or 0)
        if monthly <= 0 or hourly <= 0:
            # 联网失败 / 数值被合理性校验挡下 → 不写 0 进账本，也不拿内置表顶上
            reason = data.get("api_error")
            self._set_status(f"联网查询失败：{reason or '未返回有效数值'}"
                             f"（{place} 的数值未改动）", False)
            return
        for attr, v in [("min_wage", monthly), ("parttime_min", hourly)]:
            spin = self._param_spins.get(attr)
            if spin is None:
                continue
            spin.blockSignals(True)
            spin.setValue(v)
            spin.blockSignals(False)
            setattr(self._book, attr, v)
        if self._ot_base_locked:
            self._sync_ot_base_with_min_wage(monthly)
        if getattr(self, "_fund_base_locked", False):
            self._sync_fund_base_with_min_wage(monthly)
        self._changed()
        msg = f"已联网取数（{place} · {year}-{month:02d}）"
        # ⚠ 实测（2026-10-07）：模型可能给成别省/过期的数字（例：安徽·合肥 应 2320，
        # 模型给 2490）—— 两个数额都要显示；与内置官方表不一致时必须提醒核对。
        nums = f"月 {monthly:g} / 时 {hourly:g} 元"
        # local 为 None = 「指定了地区但内置表里没这个城市」→ 不做比对：
        # 不能拿省内第一个城市的数字来判定 API 结果对错（那是另一个地方的标准）。
        local = wages.get(province, region, county or None)
        if local is not None and (abs(local[0] - monthly) >= 1.0
                                  or abs(local[1] - hourly) >= 0.5):
            msg += (f" · API {nums} · ⚠ 与内置官方表（{local[0]:g}/{local[1]:g}）"
                    "不一致，请核对")
            self._set_status(msg, True)
        else:
            self._set_status(msg + f"（{nums}）", True)

    def _sync_ot_base_with_min_wage(self, min_wage_val: float):
        """overtime_base 锁定时跟随 min_wage 值更新（调用方通常已 blockSignals）。"""
        ot_spin = self._param_spins.get("overtime_base")
        if ot_spin is None or not self._ot_base_locked:
            return
        ot_spin.blockSignals(True)
        ot_spin.setValue(min_wage_val)
        ot_spin.blockSignals(False)
        setattr(self._book, "overtime_base", min_wage_val)
        # 同步到薪酬构成页加班费基数 spin
        if hasattr(self, "_sync_ot_base_value_salary"):
            self._sync_ot_base_value_salary(min_wage_val)

    def _save_base_locks(self):
        """把三个字段级锁写进设置（重启后保持解锁 / 锁定状态）。"""
        try:
            self.store.save_base_locks(
                wage_locked=bool(getattr(self, "_wage_locked", True)),
                ot_base_locked=bool(getattr(self, "_ot_base_locked", True)),
                fund_base_locked=bool(getattr(self, "_fund_base_locked", True)))
        except Exception:
            traceback.print_exc()

    def _toggle_ot_base_lock(self):
        """锁定 / 解锁加班费计算基数。
        重锁时仅冻结用户值（禁用编辑），不立即用 min_wage 覆盖；
        之后若 min_wage 变化，锁定态仍会跟随同步。"""
        if getattr(self, "_is_locked", False):
            return
        self._ot_base_locked = not self._ot_base_locked
        ot_spin = self._param_spins.get("overtime_base")
        set_field_locked(ot_spin, self._ot_base_locked)
        set_lock_button_state(self._ot_base_lock_btn, self._ot_base_locked)
        self._save_base_locks()
        if self._ot_base_locked:
            self._set_status("已锁定：加班费计算基数保持当前值（后续最低工资变化会同步）", True)
        else:
            self._set_status("已解锁：可手动设置加班费计算基数", True)
        # 广播锁态变化到薪酬构成页
        if hasattr(self, "_sync_ot_base_locked_ui_salary"):
            self._sync_ot_base_locked_ui_salary()

    def _sync_fund_base_with_min_wage(self, min_wage_val: float):
        """公积金缴费基数锁定时跟随 min_wage 更新（spin + book 同步）。"""
        fund_spin = getattr(self, "_fund_base_spin", None)
        locked = getattr(self, "_fund_base_locked", False)
        if fund_spin is None or not locked or self._book is None:
            return
        fund_spin.blockSignals(True)
        fund_spin.setValue(min_wage_val)
        fund_spin.blockSignals(False)
        setattr(self._book, "fund_base", min_wage_val)

    def _toggle_fund_base_lock(self):
        """锁定 / 解锁公积金缴费基数。
        重锁时仅冻结用户值（禁用编辑），不立即用 min_wage 覆盖；
        之后若 min_wage 变化，锁定态仍会跟随同步。"""
        if getattr(self, "_is_locked", False):
            return
        self._fund_base_locked = not getattr(self, "_fund_base_locked", True)
        fund_spin = getattr(self, "_fund_base_spin", None)
        set_field_locked(fund_spin, self._fund_base_locked)
        btn = getattr(self, "_fund_base_lock_btn", None)
        if btn is not None:
            set_lock_button_state(btn, self._fund_base_locked)
            if self._fund_base_locked:
                self._set_status("已锁定：公积金缴费基数保持当前值（后续最低工资变化会同步）", True)
            else:
                self._set_status("已解锁：可手动设置公积金缴费基数", True)
        self._save_base_locks()

    def _toggle_wage_lock(self):
        """锁定 / 解锁最低工资输入。
        重锁时仅冻结用户值（禁用编辑），不立即重拉省份自动值；
        之后点"获取最低工资"或切换地区时，锁定态仍会同步更新。"""
        if getattr(self, "_is_locked", False):
            return
        self._wage_locked = not self._wage_locked
        set_fields_locked([self._param_spins.get(a)
                           for a in ("min_wage", "parttime_min")],
                          self._wage_locked)
        set_lock_button_state(self._wage_lock_btn, self._wage_locked)
        self._save_base_locks()
        if self._wage_locked:
            self._set_status("已锁定：最低工资保持当前值（后续获取最低工资/切换地区时会同步）", True)
        else:
            self._set_status("已解锁：可手动修改最低工资标准", True)

    # 合规判定相关 UI 已彻底移除，保留后台逻辑在计算引擎中（如需要，Overview/Report 会展示结果）

    def _load_templates(self) -> list:
        try:
            with open(self._tpl_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            out = data.get("templates") or []
            return [t for t in out if isinstance(t, dict)]
        except FileNotFoundError:
            return []  # 首次使用尚无模板文件，属正常
        except Exception:
            traceback.print_exc()  # 文件损坏/权限异常时保留可见线索
            return []

    def _save_templates(self, tpls) -> bool:
        try:
            os.makedirs(self.store.dir, exist_ok=True)
            with open(self._tpl_path(), "w", encoding="utf-8") as f:
                json.dump({"templates": tpls}, f, ensure_ascii=False, indent=2)
            secure_path(self._tpl_path(), 0o600)   # 与其它数据文件同级收紧
            return True
        except Exception:
            traceback.print_exc()
            return False

    def _refresh_templates(self):
        if not hasattr(self, "tpl_combo"):
            return
        cur = self.tpl_combo.currentText()
        self.tpl_combo.clear()
        for t in self._load_templates():
            self.tpl_combo.addItem(t.get("name") or "未命名模板")
        if self.tpl_combo.count() == 0:
            self.tpl_combo.addItem("（暂无已存模板）")
        idx = self.tpl_combo.findText(cur)
        if idx >= 0:
            self.tpl_combo.setCurrentIndex(idx)

    def _collect_params(self) -> dict:
        """收集参数模板内容：通用数值参数 + note（不含最低工资 / 基数，见 _TEMPLATE_SKIP_ATTRS）。"""
        out = {}
        if hasattr(self, "_param_spins"):
            for attr, spin in self._param_spins.items():
                if attr in _TEMPLATE_SKIP_ATTRS:
                    continue
                out[attr] = spin.value()
        if self._book is not None:
            # 注意：相关单位不进模板（它跟参数模板无关）——单位表在「相关单位」页单独维护
            out["note"] = self._book.note
        return out

    def _save_template(self):
        if not self._book:
            return
        name, ok = QInputDialog.getText(
            self, "保存参数模板", "模板名称：",
            text=f"{self._book.year}-{self._book.month:02d} 参数")
        if not ok or not name.strip():
            return
        name = name.strip()
        tpls = self._load_templates()
        for t in tpls:
            if (t.get("name") or "") == name:
                t["params"] = self._collect_params()
                if not self._save_templates(tpls):
                    self._set_status("模板保存失败，请检查数据目录权限", False)
                    return
                self._refresh_templates()
                self._set_status(f"模板已更新：{name}", True)
                return
        tpls.append({"name": name, "params": self._collect_params()})
        if not self._save_templates(tpls):
            self._set_status("模板保存失败，请检查数据目录权限", False)
            return
        self._refresh_templates()
        self._set_status(f"模板已保存：{name}", True)

    def _apply_template(self):
        if not self._book:
            return
        if self._book.locked:
            QMessageBox.warning(
                self, "月份已锁定",
                f"{self._book.year} 年 {self._book.month} 月已锁定，无法套用模板。\n请先在月份按钮旁点击 🔓 解锁后再操作。")
            self._set_status("已取消：月份已锁定", False)
            return
        name = self.tpl_combo.currentText()
        if not name or name.startswith("（暂无"):
            self._set_status("还没有已存模板", False)
            return
        for t in self._load_templates():
            if (t.get("name") or "") == name:
                p = t.get("params") or {}
                # try/finally：中途万一抛异常，_loading 也必须复位 ——
                # 否则它会永久为 True，之后所有 _changed() / 校验都静默失效（"软件不再保存"）。
                self._loading = True
                try:
                    if hasattr(self, "_param_spins"):
                        for attr, spin in self._param_spins.items():
                            if attr in p:
                                try:
                                    v = float(p[attr])
                                except Exception:
                                    v = spin.value()
                                spin.setValue(v)
                                setattr(self._book, attr, v)
                    if "note" in p:
                        note_text = str(p.get("note") or "")
                        self._book.note = note_text
                        # 备注框必须一起回填：否则界面还是旧文字，用户再敲一个字符
                        # 就会把模板里的备注整段顶掉（_on_note 写的是整个 text）。
                        # _loading 期间 setText 不会反向触发 _on_note。
                        if hasattr(self, "_note_edit"):
                            self._note_edit.setText(note_text)
                finally:
                    self._loading = False
                # 模板里可能残留旧版本的 "units" 键 —— 直接忽略（相关单位不归模板管）
                self._changed()
                self._set_status(f"已套用模板：{name}", True)
                return
        self._set_status("模板不存在", False)

    def _rename_template(self):
        """重命名下拉框里当前选中的模板。"""
        if not hasattr(self, "tpl_combo"):
            return
        old_name = self.tpl_combo.currentText()
        if not old_name or old_name.startswith("（暂无"):
            self._set_status("还没有可重命名的模板", False)
            return
        new_name, ok = QInputDialog.getText(
            self, "重命名参数模板", "新模板名称：", text=old_name)
        if not ok or not new_name.strip():
            return
        new_name = new_name.strip()
        if new_name == old_name:
            return
        tpls = self._load_templates()
        if any((t.get("name") or "") == new_name for t in tpls):
            self._set_status(f"已存在同名模板：{new_name}", False)
            return
        for t in tpls:
            if (t.get("name") or "") == old_name:
                t["name"] = new_name
                break
        if not self._save_templates(tpls):
            self._set_status("重命名失败，请检查数据目录权限", False)
            return
        self._refresh_templates()
        self._set_status(f"模板已重命名：{old_name} → {new_name}", True)

    def _delete_template(self):
        """删除下拉框里当前选中的模板，二次确认。"""
        if not hasattr(self, "tpl_combo"):
            return
        name = self.tpl_combo.currentText()
        if not name or name.startswith("（暂无"):
            self._set_status("还没有可删除的模板", False)
            return
        ans = QMessageBox.question(
            self, "删除参数模板",
            f"确定要删除模板「{name}」吗？\n删除后无法恢复。")
        if ans != QMessageBox.Yes:
            return
        tpls = self._load_templates()
        before = len(tpls)
        tpls = [t for t in tpls if (t.get("name") or "") != name]
        if len(tpls) == before:
            self._set_status(f"模板不存在：{name}", False)
            return
        if not self._save_templates(tpls):
            self._set_status("删除失败，请检查数据目录权限", False)
            return
        self._refresh_templates()
        self._set_status(f"模板已删除：{name}", True)
