"""PySide6 主窗口（浅色白底侧栏 + 靛紫→天青品牌 + 工资项列表化）。"""
from __future__ import annotations

import html
import os
import time
import traceback
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QButtonGroup,
    QFrame, QGridLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget, QSizePolicy,
)

from . import calc, crypto, model, worker
from .storage import MonthStore
from .style import STYLE
from .ui import (NAV_GROUPS, NO_MONTH_BAR_KEYS, PAGES, PAGE_INDEX, PAGE_TITLES,
                 ReflowScrollArea)
from .pages_annual import AnnualPageMixin
from .pages_calendar import CalendarPageMixin
from .pages_overview import OverviewPageMixin
from .pages_params import ParamsPageMixin
from .pages_report import ReportPageMixin
from .pages_salary import SalaryPageMixin
from .pages_units import UnitsPageMixin

class MainWindow(OverviewPageMixin, UnitsPageMixin, CalendarPageMixin, SalaryPageMixin,
                 ParamsPageMixin, ReportPageMixin, AnnualPageMixin, QMainWindow):

    def __init__(self, store: MonthStore):
        super().__init__()
        self.store = store
        # 需要「按可用宽度自适应」的两栏容器：id(滚动区) -> (滚动区, [容器, ...])
        # 页面填充时用 _register_responsive 覆盖登记，窗口尺寸变化时统一 apply
        self._responsive: dict[int, tuple] = {}
        self._book: model.MonthBook | None = None
        self._loading = False
        self._last_result = None
        # 同步优化：仅渲染当前页 + 150ms 合并保存
        self._current_page_idx = 0
        self._dirty = False
        # 数据版本：每次 calc 后 +1；每个重数据页记录自己被画到哪个版本
        self._data_version = 0
        self._rendered_versions: dict[int, int] = {}
        # 锁定只读状态机：当前月 self._book.locked 时为 True
        self._is_locked = False
        self._change_timer = QTimer(self)
        self._change_timer.setSingleShot(True)
        self._change_timer.setInterval(150)
        self._change_timer.timeout.connect(self._flush_changed)

        self.setWindowTitle("工作考勤表")
        # 窗口尺寸按屏幕可用区域自适应：过大窗口在小屏上会把右列卡片裁切/挤压
        app0 = QApplication.instance()
        geo = app0.primaryScreen().availableGeometry() if app0 is not None else None
        if geo is not None:
            w = min(1280, geo.width() - 48)
            h = min(860, geo.height() - 80)
            w = max(w, min(1080, geo.width()))
            h = max(h, min(640, geo.height()))
            self.resize(w, h)
            self.setMinimumSize(min(1080, geo.width()), min(640, geo.height()))
        else:
            self.resize(1280, 860)
            self.setMinimumSize(1080, 640)

        app = QApplication.instance()
        if app is not None:
            app.setStyle("Fusion")
            app.setStyleSheet(STYLE)

        self._build_ui()

        today = datetime.now()
        self._year_spin.setValue(today.year)
        self._month_spin.setValue(today.month)
        self._go(today.year, today.month)
        self._refresh_history()
        self._show_page(0)

    def _register_responsive(self, area: QScrollArea, target) -> None:
        """登记一个「按可用宽度自适应」的对象（两栏容器或重排回调）。

        页面每次重建（首次进入 / 切月）都会重新登记，旧对象随之作废。
        ``target`` 可以是带 ``apply(width)`` 的 widget（:class:`ResponsiveColumns`），
        也可以直接是 ``回调(width)``（参数页的两列↔单列重排）。
        """
        self._responsive[id(area)] = (area, [target])
        self._apply_responsive_layouts()
        # 页面是在 __init__ 里一次性建好的，那时窗口/布局还没定型（视口宽度是默认值）
        # → 下一轮事件循环等布局定型后再摆一次，避免宽屏上误判成「太窄」
        QTimer.singleShot(0, self._apply_responsive_layouts)

    def _apply_responsive_layouts(self) -> None:
        """把所有已登记对象按各自滚动区的当前视口宽度摆一次。"""
        for area, targets in getattr(self, "_responsive", {}).values():
            width = area.viewport().width()
            for t in targets:
                try:
                    t(width) if callable(t) else t.apply(width)
                except RuntimeError:  # 页面已重建，旧对象正在销毁
                    pass

    def resizeEvent(self, event):
        """窗口尺寸变化时，把新的可用宽度转给自适应对象（并排 ↔ 堆叠）。"""
        super().resizeEvent(event)
        self._apply_responsive_layouts()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_sidebar())
        lay.addWidget(self._build_main(), 1)
        self.setCentralWidget(root)

    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        # 允许侧栏在窄窗口时收缩为最小可读宽度，宽窗口保留 232px 作为理想宽度
        side.setMinimumWidth(180)
        side.setMaximumWidth(340)
        side.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 20, 16, 14)
        v.setSpacing(6)

        brand = QLabel("📋 工作考勤表")
        brand.setObjectName("brand")
        sub = QLabel("月度考勤 · 工资核算")
        sub.setObjectName("brandSub")
        v.addWidget(brand)
        v.addWidget(sub)
        v.addSpacing(12)

        # —— 导航：按 ui.NAV_GROUPS 分组渲染（分组标题在 ui.py 里，别在这儿另写一份）——
        # 「相关单位」是单位档案性质的独立入口、不随月份走 → 刻意排在「功 能」分组之外
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        # ⚠ nav_btns 必须是页面索引顺序（_show_page 用 enumerate 判断选中项），
        #   所以先建定长列表再按索引填，不能按显示顺序 append。
        self.nav_btns: list[QPushButton] = [None] * len(PAGES)
        for gi, (title, keys) in enumerate(NAV_GROUPS):
            if gi:
                v.addSpacing(14)      # 分组之间留白
            if title:
                lab = QLabel(title)
                lab.setObjectName("sideSec")
                v.addWidget(lab)
            for key in keys:
                i = PAGE_INDEX[key]
                b = QPushButton(PAGES[i][1])
                b.setObjectName("navBtn")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                self.nav_group.addButton(b, i)
                self.nav_btns[i] = b
                v.addWidget(b)
        self.nav_group.idClicked.connect(self._show_page)
        v.addSpacing(14)

        # 保留 side_month 成员（_go 会 setText），但不再显示到侧栏 UI
        self.side_month = QLabel("—")
        self.side_month.setObjectName("sideMon")
        self.side_month.hide()

        sec2 = QLabel("历史月份")
        sec2.setObjectName("sideSec")
        v.addWidget(sec2)

        self.history = QListWidget()
        self.history.setObjectName("historyList")
        self.history.setMaximumHeight(260)
        self.history.setCursor(Qt.PointingHandCursor)
        self.history.itemClicked.connect(self._on_history)
        self.history.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self._show_history_menu)
        v.addWidget(self.history, 1)

        if hasattr(self.store, "dir"):
            data_label = QLabel("数据：" + self.store.dir)
            data_label.setObjectName("sideData")
            data_label.setWordWrap(True)
            v.addWidget(data_label)
        v.addStretch(0)
        return side

    def _build_main(self):
        col = QWidget()
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self._main_lay = cl      # 月份条会在「相关单位」页被摘掉 / 装回（_sync_month_bar）

        # 顶栏
        header = QFrame()
        header.setObjectName("header")
        header.setMinimumHeight(56)
        header.setMaximumHeight(120)
        header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        h = QHBoxLayout(header)
        h.setContentsMargins(22, 0, 18, 0)
        tt = QVBoxLayout()
        tt.setSpacing(0)
        self.page_title = QLabel("")
        self.page_title.setObjectName("pageTitle")
        self.page_sub = QLabel("")
        self.page_sub.setObjectName("pageSub")
        tt.addWidget(self.page_title)
        tt.addWidget(self.page_sub)
        h.addLayout(tt)
        h.addStretch(1)
        self.status_label = QLabel("")
        self.status_label.setObjectName("statusOk")
        h.addWidget(self.status_label, 0, Qt.AlignVCenter)
        self.save_btn = QPushButton("保存")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._manual_save)
        h.addWidget(self.save_btn)
        # —— 关于 / 免责声明入口 ——
        about_btn = QPushButton("关于")
        about_btn.setToolTip("版本与免责声明")
        about_btn.setCursor(Qt.PointingHandCursor)
        about_btn.setFixedHeight(30)
        about_btn.setStyleSheet(
            "QPushButton{background:#FFFFFF;border:1px solid #E6E8F0;border-radius:8px;"
            "color:#667085;font-size:13px;padding:0 12px;}"
            "QPushButton:hover{background:#F8FAFC;color:#4F46E5;}")
        about_btn.clicked.connect(self._show_about)
        h.addWidget(about_btn)
        cl.addWidget(header)

        # 月份操作条（上月 / 月份选择 / 锁定 / 下月 / 删除本月）
        # ⚠ 它在「相关单位」页会被 _sync_month_bar() 从本布局里摘掉（该页与月份无关）。
        monthbar = QFrame()
        monthbar.setObjectName("monthbar")
        mb = QHBoxLayout(monthbar)
        mb.setContentsMargins(22, 8, 18, 8)
        mb.setSpacing(8)
        pbtn = QPushButton("‹ 上月")
        pbtn.clicked.connect(lambda: self._shift_month(-1))
        nbtn = QPushButton("下月 ›")
        nbtn.clicked.connect(lambda: self._shift_month(1))
        self._year_spin = QSpinBox()  # 保留成员（数据源），不再显示
        self._year_spin.setRange(2000, 2100)
        self._year_spin.valueChanged.connect(self._on_year_spin)
        self._month_spin = QSpinBox()
        self._month_spin.setRange(1, 12)
        self._month_spin.valueChanged.connect(self._on_month_spin)
        self._month_btn = QPushButton("2026 年 9 月 ▾")
        self._month_btn.setMinimumWidth(132)
        self._month_btn.setCursor(Qt.PointingHandCursor)
        self._month_btn.setStyleSheet("font-size:15px;font-weight:700;padding:6px 16px;")
        self._month_btn.clicked.connect(self._open_month_popup)
        self._lock_btn = QPushButton("🔓")
        self._lock_btn.setFixedWidth(36)
        self._lock_btn.setCursor(Qt.PointingHandCursor)
        self._lock_btn.setToolTip("锁定/解锁当前月份（锁定后不会被覆盖）")
        self._lock_btn.clicked.connect(self._toggle_lock_current_month)
        mb.addWidget(pbtn)
        mb.addWidget(self._month_btn)
        mb.addWidget(self._lock_btn)
        mb.addWidget(nbtn)
        mb.addStretch(1)
        del_btn = QPushButton("删除本月")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._delete_month)
        mb.addWidget(del_btn)
        cl.addWidget(monthbar)
        self._month_bar = monthbar

        # 页面
        self.stack = QStackedWidget()
        self.pages_widget = []
        self.calendar_page = QWidget()
        self.salary_area = QScrollArea()
        self.salary_area.setWidgetResizable(True)
        self.salary_area.setFrameShape(QFrame.NoFrame)
        self.report_page = QWidget()
        cl.addWidget(self.stack, 1)
        return col

    def _show_page(self, idx: int):
        if isinstance(idx, int) and 0 <= idx < len(PAGES):
            key = PAGES[idx][0]
            if not self.stack.count():
                # 首次：装载页面
                self._build_pages()
            # 切页前先 flush 待保存改动，保证目标页看到的是最新数据
            if self._current_page_idx != idx and self._dirty:
                self._flush_changed()
            self.stack.setCurrentIndex(idx)
            self._current_page_idx = idx
            # 切页后按新的视口宽度重算一次自适应布局（隐藏期间视口可能变过）
            self._apply_responsive_layouts()
            for i, b in enumerate(self.nav_btns):
                b.setChecked(i == idx)
            self._sync_month_bar()
            title, sub = PAGE_TITLES[key]
            self.page_title.setText(title)
            self.page_sub.setText(sub)
            # 进入重数据页时，按版本判断是否要重建——避免每次进来都重画
            if key in ("overview", "report"):
                page_idx = PAGE_INDEX[key]
                if self._last_result is None:
                    self._recalc()
                elif self._rendered_versions.get(page_idx, -1) < self._data_version:
                    self._render_one_page(page_idx, self._last_result)
                    self._rendered_versions[page_idx] = self._data_version
            elif key == "salary":
                # 参数页改了社保/公积金基数等，切到薪酬页必须刷新自动金额
                if self._last_result is None:
                    self._recalc()
                else:
                    self._sync_salary_ui()
            elif key == "calendar":
                if self._last_result is not None:
                    self._update_cal_count()
            elif key == "annual":
                self._fill_annual()

    def _sync_month_bar(self) -> None:
        """月份操作条（上月 / 月份 / 锁定 / 下月 / 删除本月）的存在性。

        不靠 `setVisible(False)` 藏起来 —— 对「与月份无关」的页面（见
        :data:`ui.NO_MONTH_BAR_KEYS`，目前是「相关单位」）直接把这条从主栏
        布局里摘出去，离开该页时再装回原位（页题栏与页面栈之间）。
        切页与切换月份各调一次，两条路径都对。
        """
        bar = getattr(self, "_month_bar", None)
        lay = getattr(self, "_main_lay", None)
        if bar is None or lay is None:
            return
        key = (PAGES[self._current_page_idx][0]
               if 0 <= self._current_page_idx < len(PAGES) else "")
        attached = lay.indexOf(bar) >= 0
        if key in NO_MONTH_BAR_KEYS:
            if attached:
                lay.removeWidget(bar)      # 真正摘掉（不再占据布局位置）
                bar.hide()
            return
        if not attached:
            lay.insertWidget(lay.indexOf(self.stack), bar)   # 装回页面栈之前
            bar.show()

    # ================= 月份 =================

    def _refresh_history(self):
        if not hasattr(self, "history"):
            return
        self._loading = True
        self.history.blockSignals(True)
        self.history.clear()
        cur = (self._book.year, self._book.month) if self._book else None
        cur_item = None
        for (y, m) in self.store.list_months():
            label = f"{y} 年 {m} 月"
            # 当前月在内存里已知，直接读；其他月轻量读盘判定锁定图标
            if cur == (y, m):
                locked = bool(self._book.locked)
            else:
                b = self.store.load(y, m)
                locked = bool(b and b.locked)
            if locked:
                label = f"🔒 {label}"
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, (y, m))
            self.history.addItem(it)
            if cur == (y, m):
                cur_item = it
        if cur_item is not None:
            self.history.setCurrentItem(cur_item)
        self.history.blockSignals(False)
        self._loading = False

    def _on_history(self, item):
        if self._loading:
            return
        data = item.data(Qt.UserRole)
        if data:
            self._go(data[0], data[1])

    def _show_history_menu(self, pos):
        """历史月份列表右键菜单：锁定/解锁某月 + 跳转到该月。"""
        item = self.history.itemAt(pos)
        if item is None:
            return
        data = item.data(Qt.UserRole)
        if not data:
            return
        y, m = data
        book = self.store.load(y, m)
        if book is None:
            return
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self.history)
        head = menu.addAction(f"{y} 年 {m} 月 · {'🔒 已锁定' if book.locked else '🔓 未锁定'}")
        head.setEnabled(False)
        menu.addSeparator()
        goto_act = menu.addAction("↪ 跳转到该月")
        lock_label = "🔓 解除锁定" if book.locked else "🔒 锁定该月"
        lock_act = menu.addAction(lock_label)
        chosen = menu.exec(self.history.mapToGlobal(pos))
        if chosen is goto_act:
            self._go(y, m)
        elif chosen is lock_act:
            self._toggle_lock_history_month(y, m, book.locked)
        # 每次右键都新建一个菜单（父对象 self.history 常驻）→ 用完必须销毁，否则持续泄漏
        menu.deleteLater()

    def _toggle_lock_history_month(self, year: int, month: int, currently_locked: bool):
        """从历史月份列表右键锁定/解锁某月（不切换当前月份）。"""
        book = self.store.load(year, month)
        if book is None:
            return
        if currently_locked:
            ans = QMessageBox.question(
                self, "解锁月份",
                f"确定要解锁 {year} 年 {month} 月吗？\n解锁后该月份可以被复制、套用模板、删除、清空考勤等操作影响。")
            if ans != QMessageBox.Yes:
                return
            book.locked = False
            self.store.save(book)
            # 如果解锁的是当前月，刷新按钮状态 + 整页 UI 锁态
            if self._book and self._book.year == year and self._book.month == month:
                self._book.locked = False
                self._refresh_lock_btn()
                self._apply_lock_state(False)
            self._refresh_history()
            self._set_status(f"已解锁：{year}-{month:02d}", True)
        else:
            book.locked = True
            self.store.save(book)
            if self._book and self._book.year == year and self._book.month == month:
                self._book.locked = True
                self._refresh_lock_btn()
                self._apply_lock_state(True)
            self._refresh_history()
            self._set_status(f"已锁定：{year}-{month:02d}", True)

    def _on_year_spin(self):
        if not self._loading and self._book:
            self._go(self._year_spin.value(), self._month_spin.value())

    def _on_month_spin(self):
        if not self._loading and self._book:
            self._go(self._year_spin.value(), self._month_spin.value())

    def _shift_month(self, delta: int):
        y, m = self._year_spin.value(), self._month_spin.value()
        m += delta
        while m > 12:
            m -= 12
            y += 1
        while m < 1:
            m += 12
            y -= 1
        self._go(y, m)

    def _open_month_popup(self):
        from PySide6.QtWidgets import QMenu, QWidgetAction
        # 与网页一致的紧凑“选年月”面板（无日期格，避免大弹层遮背景）
        norm = ("QPushButton{background:#FFFFFF;border:1px solid #E6E8F0;"
                "border-radius:9px;color:#475467;font-size:13px;}"
                "QPushButton:hover{border-color:#6366F1;color:#4F46E5;}")
        high = ("QPushButton{background:#6366F1;border:none;border-radius:9px;"
                "color:#FFFFFF;font-size:13px;font-weight:700;}")
        menu = QMenu(self)
        # 弹层用完自动销毁：父对象是常驻的窗口，不设它每点一次「月份 ▾」就多一个 QMenu
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.setStyleSheet("QMenu{background:#FFFFFF;border:1px solid #E6E8F0;padding:6px;}")
        panel = QFrame()
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(10, 8, 10, 10)
        pv.setSpacing(8)
        head = QHBoxLayout()

        def nav_b(arrow):
            b = QPushButton(arrow)
            b.setFixedSize(26, 26)
            b.setStyleSheet("QPushButton{background:#F1F2F7;border:none;border-radius:8px;"
                            "color:#475467;font-size:14px;font-weight:700;}"
                            "QPushButton:hover{background:#E6E8F0;color:#101828;}")
            return b
        prev_b, nxt_b = nav_b("‹"), nav_b("›")
        year_lab = QLabel("")
        year_lab.setAlignment(Qt.AlignCenter)
        year_lab.setStyleSheet("font-size:14px;font-weight:700;color:#101828;")
        head.addWidget(prev_b)
        head.addWidget(year_lab, 1)
        head.addWidget(nxt_b)
        pv.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(6)
        buttons = []
        for m in range(1, 13):
            b = QPushButton(f"{m} 月")
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(34)
            grid.addWidget(b, (m - 1) // 4, (m - 1) % 4)
            buttons.append(b)
        pv.addLayout(grid)
        state = {"year": self._year_spin.value()}

        def paint():
            year_lab.setText(f"{state['year']} 年")
            for m in range(1, 13):
                cur = state["year"] == self._year_spin.value() and m == self._month_spin.value()
                buttons[m - 1].setStyleSheet(high if cur else norm)

        def shift(d):
            state["year"] += d
            paint()
        prev_b.clicked.connect(lambda: shift(-1))
        nxt_b.clicked.connect(lambda: shift(1))

        def pick(m):
            y = state["year"]
            menu.close()
            if (y, m) != (self._year_spin.value(), self._month_spin.value()):
                self._go(y, m)
        for m in range(1, 13):
            buttons[m - 1].clicked.connect(lambda _=False, mm=m: pick(mm))
        paint()
        act = QWidgetAction(menu)
        act.setDefaultWidget(panel)
        menu.addAction(act)
        btn = self._month_btn
        menu.popup(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _refresh_month_label(self):
        if hasattr(self, "_month_btn"):
            self._month_btn.setText(
                f"{self._year_spin.value()} 年 {self._month_spin.value()} 月 ▾")
        self._refresh_lock_btn()

    def _refresh_lock_btn(self):
        """根据当前 book.locked 切换 🔒/🔓 显示与样式。"""
        if not hasattr(self, "_lock_btn") or self._book is None:
            return
        if self._book.locked:
            self._lock_btn.setText("🔒")
            self._lock_btn.setToolTip(
                f"{self._book.year}-{self._book.month:02d} 已锁定\n"
                "点击解锁（解锁后允许复制/套用模板/删除/清空考勤）")
            self._lock_btn.setStyleSheet(
                "QPushButton{background:#FEF4E6;border:1px solid #FEDF89;border-radius:8px;"
                "color:#B54708;font-size:14px;font-weight:700;padding:4px 8px;}"
                "QPushButton:hover{background:#FEF3E0;}")
        else:
            self._lock_btn.setText("🔓")
            self._lock_btn.setToolTip(
                f"{self._book.year}-{self._book.month:02d} 未锁定\n"
                "点击锁定（锁定后不会被复制/套用模板等操作影响）")
            self._lock_btn.setStyleSheet(
                "QPushButton{background:#FFFFFF;border:1px solid #E6E8F0;border-radius:8px;"
                "color:#475467;font-size:14px;font-weight:700;padding:4px 8px;}"
                "QPushButton:hover{background:#F8FAFC;}")

    def _toggle_lock_current_month(self):
        """切换当前月份的锁定状态（带确认 + 写盘）。"""
        if not self._book:
            return
        b = self._book
        if b.locked:
            # 解锁：二次确认，避免误操作（锁定状态是"高枕无忧"，解了就失去保护）
            ans = QMessageBox.question(
                self, "解锁月份",
                f"确定要解锁 {b.year} 年 {b.month} 月吗？\n解锁后该月份可以被复制、套用模板、删除、清空考勤等操作影响。")
            if ans != QMessageBox.Yes:
                return
            b.locked = False
            self.store.save(b)
            self._refresh_lock_btn()
            self._set_status(f"已解锁：{b.year}-{b.month:02d}", True)
        else:
            # 锁定：要求至少有数据（防止误操作锁定空白月份）
            has_data = (b.pay_items or b.fixed_overtime_wage > 0
                        or any(d.status or d.mark or d.overtime_hours or d.leave_hours for d in b.days))
            if not has_data:
                ans = QMessageBox.question(
                    self, "锁定空白月份",
                    f"{b.year} 年 {b.month} 月没有任何数据，确定锁定吗？\n"
                    "通常建议先填写数据再锁定。")
                if ans != QMessageBox.Yes:
                    return
            b.locked = True
            self.store.save(b)
            self._refresh_lock_btn()
            self._set_status(f"已锁定：{b.year}-{b.month:02d} · 不再被复制/套用模板等操作影响", True)
        # 立即把整页 UI 锁态同步到新状态（无需切月才生效）
        self._apply_lock_state(bool(self._book.locked))

    def _delete_month(self):
        if not self._book:
            return
        if self._book.locked:
            QMessageBox.warning(
                self, "月份已锁定",
                f"{self._book.year} 年 {self._book.month} 月已锁定，无法删除。\n请先在月份按钮旁点击 🔒 解锁后再操作。")
            self._set_status("已取消：月份已锁定", False)
            return
        ans = QMessageBox.question(
            self, "删除月份",
            f"确定删除 {self._book.year} 年 {self._book.month} 月的记录吗？此操作不可恢复。")
        if ans == QMessageBox.Yes:
            # ⚠ 必须先清掉待保存标记：_go() 开头“有未保存改动就先落盘”会把刚删掉的
            #    本月文件重新写回去（表现为“删不掉”）。
            self._change_timer.stop()
            self._dirty = False
            self.store.delete(self._book.year, self._book.month)
            self._go(self._book.year, self._book.month)
            self._set_status("已删除", True)

    def _apply_lock_state(self, locked: bool):
        """统一处理「锁定只读」状态：
        * UI 层：保存按钮、删除本月按钮 disabled；各页面 _set_xxx_locked
        * API 层：_is_locked 拦截 _changed / _flush_changed / _manual_save 等所有写入入口
        锁定的月份只能查看，保留导出 Excel 与切换月份能力。
        """
        self._is_locked = bool(locked)
        # —— 顶部保存按钮：锁定时禁用 ——
        if hasattr(self, "save_btn"):
            self.save_btn.setEnabled(not self._is_locked)
            if self._is_locked:
                self.save_btn.setToolTip("月份已锁定，无法保存")
            else:
                self.save_btn.setToolTip("")
        # —— 各页面锁定模式（每个 mixin 实现自己的 _set_xxx_locked，避免方法名冲突）——
        # ⚠ 「相关单位」不在其中：它的数据是全局的（存在 settings，与月份无关），
        #    可改性只由它自己那把锁控制（见 pages_units）。
        for hook in ("_set_params_locked", "_set_calendar_locked", "_set_salary_locked"):
            fn = getattr(self, hook, None)
            if callable(fn):
                fn(self._is_locked)
        # —— 删除本月按钮：锁定时禁用（即便 _delete_month 内有拦截，UI 一并禁用更明显）——
        for child in self.findChildren(QPushButton):
            if child.objectName() == "danger":
                child.setEnabled(not self._is_locked)

    # ================= 载入/重建 =================

    def _go(self, year: int, month: int):
        # 切换月份前先 flush，避免未保存的改动随旧 _book 写盘/丢失
        if self._dirty:
            self._flush_changed()
        self._loading = True
        # 切月后所有页都按新 book 重新画，旧版本号全部失效
        self._data_version = 0
        self._rendered_versions.clear()
        book = self.store.load(year, month)
        # 只有「新建月份」才允许参数页重建时用内置表覆盖最低工资等数值；
        # 载入已有月份一律不覆盖（否则打开软件 / 切月回来就会把手填的基数改回官方表数值）。
        self._region_fill_on_build = book is None
        if book is None:
            book = model.create_book(year, month, with_common_pay_items=True)
            err = getattr(self.store, "last_error", None)
            if err:
                self._set_status(f"读取失败（{err}），已新建空账本；原文件未删除", False)
            else:
                self._set_status("新月份：填写后自动保存", True)
        else:
            self._set_status("已载入历史记录", True)
        self._book = book
        self._year_spin.setValue(year)
        self._month_spin.setValue(month)
        self.side_month.setText(f"{year} 年 {month} 月")
        self._refresh_month_label()
        self._build_pages()
        self._annual_year = year  # 切月后年度汇总跟随当前账本年份
        # ⚠ _build_pages() 不包含年度页（它只在进入该页时由 _show_page 刷新）→
        #    停在年度页切月时必须主动重画一次，否则表格一直是上个月的陈旧数据。
        if self._current_page_idx == PAGE_INDEX["annual"]:
            self._fill_annual()
        self._loading = False
        self._recalc()
        self._refresh_history()
        # 锁定只读：切月后立即把状态机推到对应模式（UI + API）
        self._apply_lock_state(bool(self._book.locked))
        # 重建页面后重新确定月份操作条显隐（可能正停在「相关单位」页切月）
        self._sync_month_bar()

    def _build_pages(self):
        # 参数
        if not hasattr(self, "_params_ready"):
            self._init_page_widgets()
        # 每次重建内容
        self._fill_overview()
        self._fill_units()
        self._fill_params()
        self._fill_calendar()
        self._fill_salary()
        self._fill_report()

    def _init_page_widgets(self):
        while self.stack.count():
            w = self.stack.widget(0)
            self.stack.removeWidget(w)
            w.deleteLater()
        # params
        # params：视口宽度变化时回调，让参数卡在「两列 / 单列」之间自适应
        # （1366×768 等笔记本上两列放不下，会撑出横向滚动条并裁掉右列）
        self.params_scroll = ReflowScrollArea(self._reflow_params_cards)
        self.params_scroll.setWidgetResizable(True)
        self.params_scroll.setFrameShape(QFrame.NoFrame)
        self.params_root = QWidget()
        self.params_scroll.setWidget(self.params_root)

        def _scroll_for(w: QWidget) -> QScrollArea:
            a = QScrollArea()
            a.setWidgetResizable(True)
            a.setFrameShape(QFrame.NoFrame)
            a.setWidget(w)
            return a

        # overview（工作台）
        self.overview_page = QWidget()
        self.overview_area = _scroll_for(self.overview_page)
        # units（相关单位）
        self.units_page = QWidget()
        self.units_root = self.units_page
        self.units_area = _scroll_for(self.units_page)
        # calendar（考勤）
        self.calendar_page = QWidget()
        self.calendar_area = _scroll_for(self.calendar_page)
        # salary（薪酬）
        self.salary_root = QWidget()
        self.salary_area.setWidget(self.salary_root)
        # report（报表）
        self.report_page = QWidget()
        self.report_area = _scroll_for(self.report_page)
        # annual（年度汇总）：进入页面时才填充
        self.annual_page = QWidget()
        self.annual_lay = QVBoxLayout(self.annual_page)
        self.annual_lay.setContentsMargins(16, 12, 16, 18)
        self.annual_lay.setSpacing(12)
        self._annual_year = None

        self.pages_widget = [self.overview_area, self.units_area, self.calendar_area,
                             self.salary_area, self.params_scroll, self.report_area,
                             self.annual_page]
        for w in self.pages_widget:
            self.stack.addWidget(w)
        self._params_ready = True

    # ---------- 字段辅助（小标签 + 控件的纵向 box）----------

    @staticmethod
    def _field(label: str, w: QWidget):
        box = QVBoxLayout()
        box.setSpacing(3)
        lab = QLabel(label)
        lab.setObjectName("fldLabel")
        box.addWidget(lab)
        box.addWidget(w)
        return box

    def _on_numeric(self, attr):
        if self._loading or not self._book:
            return
        if self._is_locked:
            return  # 锁定只读：API 层也屏蔽
        if attr not in self._param_spins:
            return
        setattr(self._book, attr, self._param_spins[attr].value())
        self._changed()
        # 合规判定 UI 已从参数页移除，不再刷新该卡片

    def _on_note(self, text):
        if self._loading or not self._book:
            return
        if self._is_locked:
            return  # 锁定只读：API 层也屏蔽
        self._book.note = text
        self._changed()

    # ---------- 参数模板 ----------

    def _tpl_path(self):
        return os.path.join(self.store.dir, "templates.json")

    def _render_one_page(self, page_idx: int, r):
        """按需渲染单个重数据页（被 _render_all 和 _show_page 共用）。"""
        if page_idx == PAGE_INDEX["overview"]:
            self._render_overview(r)
        elif page_idx == PAGE_INDEX["report"]:
            self._render_report(r)

    def _recalc(self):
        if self._book is None:
            return
        try:
            r = calc.compute(self._book)
            self._render_all(r)
        except Exception as ex:
            self._set_status("出错：" + str(ex), False)
            traceback.print_exc()

    def _render_all(self, r):
        """只刷新当前可见页 + 始终刷新的轻量统计。
        避免每次 _changed 都把全部 7 个页面的 widget 拆掉重建。"""
        self._last_result = r
        self._data_version += 1
        # 始终：薪酬 strip / 日历 chip 都要拿到新 _last_result
        if hasattr(self, "_cal_chip_labs"):
            self._update_cal_count()
        if self._current_page_idx == PAGE_INDEX["salary"]:
            self._sync_salary_ui()
        # 仅当前页做布局级重建
        if self._current_page_idx in (PAGE_INDEX["overview"], PAGE_INDEX["report"]):
            self._render_one_page(self._current_page_idx, r)
            self._rendered_versions[self._current_page_idx] = self._data_version
        # annual / params / calendar 各自管自己的 widget，年度汇总靠 _fill_annual 在切页时刷新

    def _changed(self):
        """用户输入后：立即刷新可见统计 + 调度合并保存。
        calc 本身是轻量的，widget 重建和写盘才是大头，所以只对后者做合并。
        锁定月份时该 API 整体屏蔽（spin 即使没被 disable，回调也无副作用）。"""
        if self._loading or not self._book:
            return
        if self._is_locked:
            return  # 锁定只读：不重算、不刷新、不调度保存
        self._dirty = True
        try:
            r = calc.compute(self._book)
            self._last_result = r
            self._data_version += 1
            if hasattr(self, "_cal_chip_labs"):
                self._update_cal_count()
            if self._current_page_idx == PAGE_INDEX["salary"]:
                self._sync_salary_ui()
        except Exception:
            # 静默：合并定时器里会再算一次并报告错误
            pass
        # 150ms 内连改只触发一次：写盘 + 重建报表/概览（如可见）
        self._change_timer.start()

    def _flush_changed(self) -> bool:
        """合并定时器到点：跑一次真正的重算 + 渲染 + 写盘。

        锁定月份：不写盘，但允许做只读 render（让刷新继续可用）。
        返回本次是否成功落盘（锁定月不写盘，视为成功）。
        """
        self._change_timer.stop()
        if self._loading or not self._book:
            self._dirty = False
            return False
        try:
            r = calc.compute(self._book)
            if self._is_locked:
                # 只读模式：只刷新可见统计，不写盘。
                # ⚠ 这里刻意不清 _dirty：改动仍留在内存里，解锁后下一次
                #   _changed()/_flush_changed() 会把它落盘；清了就等于静默丢弃用户刚做的修改。
                self._last_result = r
                self._data_version += 1
                if hasattr(self, "_cal_chip_labs"):
                    self._update_cal_count()
                if self._current_page_idx == PAGE_INDEX["salary"]:
                    self._sync_salary_ui()
                return True
            self._render_all(r)
            self.store.save(self._book)
            # background：用户刚做过的操作提示还在展示期内时，不拿“已保存”顶掉它
            self._set_status("已保存 " + datetime.now().strftime("%H:%M:%S"),
                             True, background=True)
            self._dirty = False
            return True
        except Exception as ex:
            self._set_status("出错：" + str(ex), False)
            traceback.print_exc()
            return False

    # ==================== 数据目录（入口只在「关于」对话框） ====================

    def data_dir(self) -> str:
        """当前数据目录的绝对路径（供「关于」对话框展示与打开）。"""
        return os.path.abspath(self.store.dir)

    def _open_data_dir(self) -> None:
        """调用系统文件管理器打开数据目录（「关于」对话框的按钮动作）。"""
        path = self.data_dir()
        try:
            os.makedirs(path, exist_ok=True)   # 目录尚未创建时先建，否则打开会失败
        except OSError as ex:
            self._set_status("无法创建数据目录：" + str(ex), False)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self._set_status("未能调起文件管理器；路径：" + path, False)

    # 「关于」对话框正文（富文本）。{crypto} 由 _crypto_summary() 填充后转义。
    ABOUT_HTML = (
        "<h3>工作考勤表（Attendance Desktop）</h3>"
        "<p>本地离线 · 月度考勤与工资核算工具（Python / PySide6）</p>"
        "<p>开源许可：<b>GNU General Public License v3.0 or later</b>（GPL-3.0-or-later）</p>"
        "<p>版权所有：Copyright (C) 2026-present 柯一鸣</p>"
        "<p>许可全文：安装目录下的 <tt>LICENSE</tt> 文件，"
        "或 <tt>https://www.gnu.org/licenses/gpl-3.0.html</tt></p>"
        "<p>第三方组件：本软件使用 Qt / PySide6（版权所有 &copy; The Qt Company Ltd. 及贡献者，"
        "按 <b>LGPL-3.0</b> 授权）；其余组件（openpyxl、gmssl、PyCryptodome、Python 运行时等）"
        "按各自许可授权。组件清单、许可全文与 Qt 替换说明见安装目录的 "
        "<tt>THIRD_PARTY_NOTICES.md</tt>。</p>"
        "<p>除适用法律要求或书面约定外，本程序不提供任何担保（包括适销性与特定用途适用性的默示担保）。</p>"
        "<p>数据加密：<b>{crypto}</b></p>"
        "<hr>"
        "<p><b>免责声明</b><br>"
        "本软件为免费开源工具，仅作工资核算参考，不构成法律 / 税务 / 财务意见。<br>"
        "内置的节假日、最低工资等数据请以官方最新发布为准；"
        "社保 / 公积金 / 个税等参数需按当地政策自行核对。<br>"
        "<b>用于正式发薪前请务必人工复核。</b></p>")

    def _crypto_summary(self) -> str:
        """当前数据加密方式的简短描述（供「关于」对话框展示）。

        只读 ``crypto.describe()`` 的配置摘要 —— 不含任何密钥材料，可安全展示。
        异常在这里就地吞掉：拿不到诊断信息，不该让「关于」整体打不开。
        """
        try:
            info = crypto.describe(getattr(self.store, "key_dir", None))
        except Exception as ex:
            return "检测失败：" + str(ex)
        mode = info["backend"]
        if mode == "plain":
            return "未加密（明文存储）"
        if mode == "dpapi":
            # Windows：系统 DPAPI 托管密钥，没有密钥文件，也不涉及国密算法
            return f"{info['algorithms']}"
        ready = "密钥已就绪" if info["key_ready"] else "密钥将在首次保存时生成"
        return f"{info['algorithms']}（{ready}）"

    def _show_about(self):
        """关于 / 免责声明 + 当前数据加密方式 + 数据目录入口。"""
        box = QMessageBox(self)
        box.setWindowTitle("关于 · 工作考勤表")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(self.ABOUT_HTML.format(crypto=html.escape(self._crypto_summary())))
        # ⚠ 富文本下 \n 会被折叠成空格，换行必须写 <br>；路径里的 < & 需单独转义
        box.setInformativeText(
            "数据目录（按月 JSON 存档）：<br><tt>" + html.escape(self.data_dir()) + "</tt>")
        open_btn = box.addButton("打开数据目录", QMessageBox.ButtonRole.ActionRole)
        ok_btn = box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
        # ⚠ 必须显式指定 escape 按钮：× 与 Esc 只会去「点」承担 escape 角色的按钮
        # （RejectRole / Escape）。本对话框只有 ActionRole + AcceptRole，不指定的话
        # 点 × 会被静默忽略 —— 表现为「关不掉」。（标准按钮 setStandardButtons(Ok)
        # 没这个问题，只有自定义 addButton 才有。）
        box.setEscapeButton(ok_btn)
        box.exec()
        if box.clickedButton() is open_btn:
            self._open_data_dir()

    # 状态栏提示的驻留时长（毫秒）：业务结果提示得停留一会儿，
    # 否则 150ms 后自动保存的「已保存 12:34:56」会把它顶掉，提示等于没显示。
    STATUS_HOLD_MS = 3000
    STATUS_HOLD_MS_ERR = 6000   # 失败提示更需要看清
    # 「已复制到剪贴板」这类要去别的窗口用的提示：停留久一点，
    # 否则用户还在浏览器里、后台自动保存的「已保存」就把它顶掉了
    STATUS_HOLD_MS_CLIP = 60_000

    def _set_status(self, text, ok=True, *, background: bool = False,
                    hold_ms: int | None = None):
        """更新底部状态栏。

        :param background: True 表示「后台动作的反馈」（如自动保存完成）。
            若此刻正处于上一条业务提示的驻留期内，则跳过不覆盖。
        :param hold_ms: 本条提示的驻留时长（毫秒）；默认按成败取
            :data:`STATUS_HOLD_MS` / :data:`STATUS_HOLD_MS_ERR`。
        """
        if not hasattr(self, "status_label"):
            return
        now = time.monotonic()
        if background and now < getattr(self, "_status_hold_until", 0.0):
            return
        self.status_label.setText(text)
        self.status_label.setObjectName("statusOk" if ok else "statusErr")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        hold = (hold_ms if hold_ms is not None
                else self.STATUS_HOLD_MS if ok else self.STATUS_HOLD_MS_ERR)
        self._status_hold_until = now + hold / 1000.0

    def closeEvent(self, event):
        """关闭窗口：放弃未完成的 API 后台任务，避免回调操作已销毁的控件。"""
        try:
            from PySide6.QtCore import QThreadPool
            worker.cancel_all()
            QThreadPool.globalInstance().clear()  # 丢弃尚未启动的任务
        except Exception:
            pass
        super().closeEvent(event)

    def _manual_save(self):
        if not self._book:
            return
        if self._is_locked:
            self._set_status("月份已锁定，无法保存", False)
            return
        # 若有合并中的改动，先立刻落盘
        if self._dirty:
            if self._flush_changed():
                # 用户主动点的保存，必须给回馈（不被上面的 background 规则抑制）
                self._set_status("已保存 " + datetime.now().strftime("%H:%M:%S"), True)
            return
        self.store.save(self._book)
        self._set_status("已保存 " + datetime.now().strftime("%H:%M:%S"), True)

    # ---------- 工具 ----------

    def _render_page_error(self, layout, page_name: str, ex: Exception) -> None:
        """页面渲染失败时的兜底：清空该页并放一行可读提示（不要再抛异常）。

        重数据页（报表 / 年度汇总）的渲染都跑在信号槽里 —— 异常抛出去只会打印一段
        traceback 并留下半张没画完的页面，用户看到的是“页面莫名其妙缺块”。
        """
        try:
            self._clear_layout(layout)
        except Exception:
            pass
        hint = QLabel(f"{page_name}渲染失败：{ex}")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#B54708;background:#FEF4E6;border:1px solid #FEDF89;"
                           "border-radius:10px;padding:10px 12px;")
        try:
            layout.addWidget(hint)
        except Exception:
            pass
        self._set_status(f"{page_name}渲染失败：" + str(ex), False)

    def _clear_layout(self, layout):
        # 递归清空：嵌套子布局被 takeAt 摘除后其中的控件会失去布局管理，
        # 若不递归删除会残留为“幽灵控件”叠加绘制在页面上（背景杂块的来源）。
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                self._clear_layout(sub)
                sub.deleteLater()
