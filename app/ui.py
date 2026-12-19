"""通用 UI 常量与小组件：导航页表 / 状态配色 / 数字输入 / 锁定控件辅助。

与 design token（style.py）及网页原型配色保持一致。
"""
from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QStandardPaths, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QDoubleSpinBox, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QWidget)

from . import model


def default_export_path(filename: str) -> str:
    """导出对话框的初始路径：优先「文档」目录，取不到再回退用户主目录。

    为什么必须显式给：``QFileDialog.getSaveFileName`` 的初始目录留空时，Qt 会沿用
    “上次使用目录”或进程的当前工作目录 —— 从 ``.desktop`` 启动时 CWD 往往是 ``/``
    或 home，用户会觉得导出的文件“不知道存哪里去了”。
    """
    base = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DocumentsLocation)
    if not base or not os.path.isdir(base):
        base = os.path.expanduser("~")
    # normpath：QStandardPaths 返回正斜杠路径，与 os.path.join 拼出来会混用两种
    # 分隔符（Windows 下显示与字符串比较都很别扭）
    return os.path.normpath(os.path.join(base, filename))


# 左侧导航七区（顺序即页面索引）
PAGES = [
    ("overview", "🏠  工作台"),
    ("units", "🏢  相关单位"),
    ("calendar", "📅  考勤"),
    ("salary", "💰  薪酬构成"),
    ("params", "⚙️  参数"),
    ("report", "📊  报表"),
    ("annual", "📆  年度汇总"),
]
# 页面 key → 索引。不要在各处写死数字 —— 页面顺序一变就全错。
PAGE_INDEX = {key: i for i, (key, _) in enumerate(PAGES)}

# 左侧导航的分组：只决定显示顺序与分组标题，页面索引仍由 PAGES 决定。
# 第一组没有标题 —— 「相关单位」是单位档案性质的独立入口（不随月份走），
# 刻意放在「功 能」分组之外（用户 2026-10-13 要求）。
# ⚠ 每个 key 必须恰好出现一次（smoke_test 里有断言，新页面别漏加）。
NAV_GROUPS = (
    ("", ("units",)),
    ("功 能", ("overview", "calendar", "salary", "params", "report", "annual")),
)

# 没有「月份操作条」的页面（上月 / 月份 / 锁定 / 下月 / 删除本月）。
# 「相关单位」与月份无关（单位表全月共用一份）→ 该页直接从主栏布局里摘掉月份条。
# 与 PAGES / NAV_GROUPS 放在一起，页面归属变化只改这一行。
NO_MONTH_BAR_KEYS = frozenset({"units"})
PAGE_TITLES = {
    "overview": ("工作台", "本月关键数据 · 合规判定"),
    "units": ("相关单位", "劳动合同 / 社保 / 公积金 / 工资发放 / 个税等涉及的多家公司"),
    "calendar": ("考勤", "逐日标记状态，点选后右侧编辑加班 / 请假"),
    "salary": ("薪酬构成", "工资项可增删；补贴只需一条，按出勤自动折算"),
    "params": ("参数", "社保公积金基数 / 比例与各项标准，可存为模板"),
    "report": ("报表", "应发、扣除、实发与合规判定明细"),
    "annual": ("年度汇总", "全年 12 个月考勤与工资一览，可导出 Excel"),
}

# 考勤状态 → (底色, 前景色)，与设计令牌一致
DAY_PALETTE = {
    "上班": ("#DCFCE7", "#15803D"),
    "休息": ("#F1F5F9", "#475569"),
    "事假": ("#FEF3C7", "#B45309"),
    "病假": ("#FFE4E6", "#BE123C"),
    "婚假": ("#FCE7F3", "#BE185D"),
    "丧假": ("#E2E8F0", "#334155"),
    "产假": ("#EDE9FE", "#6D28D9"),
    "年假": ("#E0F2FE", "#0369A1"),
    "其他": ("#CCFBF1", "#0F766E"),
}
# 状态顺序与标签单一来源：model.STATUS_LABELS（勿再各自维护一份）
STATUS_ORDER = list(model.STATUS_LABELS)

# 锁定 / 只读态输入框样式（锁定月、跟随最低工资的字段都用它，
# 避免在 pages_* 里重复手写同一串 QSS）
LOCKED_INPUT_QSS = "background:#F5F7FA;color:#667085;"

# 锁定月的只读提示横幅
LOCK_BANNER_TEXT = "🔒  当前月份已锁定 · 仅供查看，所有修改操作已屏蔽"

# 字段级切锁按钮文案（最低工资 / 加班费计算基数 / 公积金基数共用）
LOCK_BTN_LOCKED_TEXT = "🔒 已锁定"
LOCK_BTN_UNLOCKED_TEXT = "🔓 已解锁"


def make_lock_button(tooltip: str, on_click=None) -> QPushButton:
    """统一的字段级切锁按钮（🔒 已锁定 / 🔓 已解锁）。

    文案随状态变化，请配合 :func:`set_lock_button_state` 使用。
    """
    btn = QPushButton(LOCK_BTN_LOCKED_TEXT)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setObjectName("ghost")
    btn.setToolTip(tooltip)
    if on_click is not None:
        btn.clicked.connect(on_click)
    return btn


def set_lock_button_state(btn, locked: bool) -> None:
    """按锁定态刷新切锁按钮文案（按钮不存在时忽略）。"""
    if btn is None:
        return
    try:
        btn.setText(LOCK_BTN_LOCKED_TEXT if locked else LOCK_BTN_UNLOCKED_TEXT)
    except RuntimeError:
        pass


class ReflowScrollArea(QScrollArea):
    """视口宽度变化时回调的 ``QScrollArea``（用于按可用宽度重排页面）。

    回调在 视口 尺寸变化时触发（已扣除滚动条与边框），因此滚动条出现 /
    消失引起的可用宽度变化也能被感知到。回调参数为视口宽度（逻辑像素）。

    用途：参数页的 4 张卡片在窄窗口（笔记本）下需要由两列改为单列堆叠，
    否则内容最小宽度超过可用宽度 → 横向滚动条 + 右列被裁掉。
    """

    def __init__(self, on_viewport_resized=None, parent=None):
        super().__init__(parent)
        self._on_viewport_resized = on_viewport_resized
        if on_viewport_resized is not None:
            self.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() == QEvent.Type.Resize:
            cb = self._on_viewport_resized
            if cb is not None:
                cb(self.viewport().width())
        return super().eventFilter(obj, event)


class ResponsiveColumns(QWidget):
    """两栏容器：宽度够时左右并排，不够时自动上下堆叠。

    用于「主栏 + 侧栏」型页面（薪酬：工资项列表 + 加班/扣除卡；考勤：月历 + 当日编辑面板）。
    侧栏一般带固定的最小宽度（280 / 300），并排所需宽度 = 主栏最小宽 + 间距 + 侧栏最小宽；
    窗口比它窄时（1366×768 笔记本缩到最小宽度，或 1024×768 这类小屏）继续并排会撑出
    横向滚动条、把右侧内容裁到看不见 —— 所以退化为纵向堆叠（内容占满整宽，只纵向滚动）。

    可用宽度由外层滚动区通过 :meth:`apply` 送进来（见 ``MainWindow._register_responsive``）。
    ⚠ 不能改用自身的 ``resizeEvent`` 判断：``setWidgetResizable(True)`` 下内容宽度被自己的
    ``minimumSizeHint`` 顶住，页面永远观察不到「太窄」，恰好漏掉要修的场景。
    """

    # 宽度滞回：从堆叠切回并排需要多出这么多像素，避免滚动条出现/消失导致来回抖
    HYSTERESIS = 16

    def __init__(self, primary: QWidget, secondary: QWidget, spacing: int = 14,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._primary = primary
        self._secondary = secondary
        self._spacing = spacing
        self._stacked: bool | None = None
        lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(spacing)
        lay.addWidget(primary, 1)   # 主栏吃满剩余宽度 / 高度
        lay.addWidget(secondary, 0)
        self._lay = lay

    @property
    def stacked(self) -> bool:
        """当前是否为上下堆叠（供测试 / 调试查看）。"""
        return bool(self._stacked)

    def needed_width(self) -> int:
        """并排所需的最小宽度（按子件最小宽度实时算，字体 / DPI 变化也正确）。"""
        return (self._primary.minimumSizeHint().width() + self._spacing
                + self._secondary.minimumSizeHint().width())

    def apply(self, available_width: int) -> None:
        """按可用宽度决定并排 / 堆叠；排列方式没变时直接返回（不重排）。"""
        limit = self.needed_width() + (self.HYSTERESIS if self._stacked else 0)
        stacked = available_width < limit
        if stacked == self._stacked:
            return
        self._stacked = stacked
        self._lay.setDirection(QBoxLayout.Direction.TopToBottom if stacked
                               else QBoxLayout.Direction.LeftToRight)


def make_lock_banner(text: str | None = None, parent=None) -> QLabel:
    """只读提示横幅（默认文案是「整月锁定」，可传自定义文案），默认隐藏。

    传了自定义文案的页面（目前只有「相关单位」，见 ``pages_units``）文案恒定，
    只切显隐：它不归月份锁管，只有自己那把锁（该页的 🔒）。
    """
    lab = QLabel(text or LOCK_BANNER_TEXT, parent)
    lab.setStyleSheet(
        "background:#FEF4E6;color:#B54708;border:1px solid #FEDF89;"
        "border-radius:8px;padding:8px 14px;font-weight:600;font-size:13px;")
    lab.setWordWrap(True)
    lab.hide()
    return lab


def show_lock_banner(lab, visible: bool) -> None:
    """按锁定态显隐只读横幅（横幅尚未创建 / 已销毁时安全忽略）。"""
    if lab is None:
        return
    try:
        lab.setVisible(bool(visible))
    except RuntimeError:
        pass


def set_busy_button(btn, busy: bool, busy_text: str, idle_text: str,
                    enabled: bool = True) -> None:
    """切换按钮的「进行中」态（文案 + 可用性）。

    :param enabled: 任务结束后按钮是否可用（锁定月传 False，避免解锁被忽略）
    按钮可能已随页面重建而销毁，此时静默忽略。
    """
    if btn is None:
        return
    try:
        btn.setText(busy_text if busy else idle_text)
        btn.setEnabled(not busy and enabled)
    except RuntimeError:
        pass


def set_field_locked(spin, locked: bool) -> None:
    """切换输入框的「字段级锁定」态：锁定时禁用 + 灰底，解锁时恢复。

    与整月只读（Card.set_locked）不是一回事：最低工资 / 加班费基数 /
    公积金基数在月份未锁定时也可能处于「跟随最低工资」的锁定态。
    """
    if spin is None:
        return
    try:
        spin.setEnabled(not locked)
        spin.setStyleSheet(LOCKED_INPUT_QSS if locked else "")
    except RuntimeError:
        pass


def set_fields_locked(spins, locked: bool) -> None:
    """批量版 :func:`set_field_locked`（None 项自动跳过）。"""
    for sp in spins:
        set_field_locked(sp, locked)


class NumberSpin(QDoubleSpinBox):
    """带千分位、可设精度/步长/前后缀的数字输入框。"""

    def __init__(self, decimals=2, step=1.0, prefix="", suffix="", minimum=-1e12, compact=False):
        super().__init__()
        self.setDecimals(decimals)
        self.setSingleStep(step)
        self.setRange(minimum, 1e12)
        self.setGroupSeparatorShown(True)
        if prefix:
            self.setPrefix(prefix)
        if suffix:
            self.setSuffix(suffix)
        if compact:
            # 使用最小宽度替代固定宽度，以便在窄屏上允许挤压布局
            self.setMinimumWidth(80)
            self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)


class RoundCheckBox(QCheckBox):
    """圆形勾选框（外观对齐鸿蒙版 ArkUI ``Checkbox``：未选是空心圆环，选中是蓝底白勾）。

    为什么要自己画：全局 QSS 一旦给 ``QCheckBox`` 设了样式（本应用给了
    ``background: transparent; …``），Fusion 风格就不再画默认的方框指示器 ——
    未勾选时整行只剩文字、勾选时只有孤零零一个 ✓。所以指示器由本类自绘，
    字体/文字颜色仍跟 QSS（``self.font()`` 与 palette 的 WindowText）。
    """

    _D = 16               # 圆直径
    _GAP = 8              # 圆与文字的间距
    _RING = "#98A2B3"     # 未选中圆环
    _ON = "#0A59F7"       # 选中蓝底（取色自鸿蒙版）
    _OFF = "#98A2B3"      # 禁用时文字/圆环颜色

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(self._D + self._GAP + fm.horizontalAdvance(self.text()) + 2,
                     max(self._D, fm.height()) + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        d = float(self._D)
        x = 0.0
        y = (self.height() - d) / 2.0
        on = self.isChecked()
        enabled = self.isEnabled()

        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._ON if enabled else "#A9C6FF"))
            p.drawEllipse(QRectF(x, y, d, d))
            pen = QPen(QColor("#FFFFFF" if enabled else "#F2F6FF"))
            pen.setWidthF(2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline([
                QPointF(x + d * 0.27, y + d * 0.53),
                QPointF(x + d * 0.43, y + d * 0.68),
                QPointF(x + d * 0.74, y + d * 0.35),
            ])
        else:
            pen = QPen(QColor(self._RING if enabled else "#D0D5DD"))
            pen.setWidthF(1.4)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(x, y, d, d))

        if self.text():
            if enabled:
                p.setPen(self.palette().color(self.foregroundRole()))
            else:
                p.setPen(QColor(self._OFF))
            p.setFont(self.font())
            fm = self.fontMetrics()
            p.drawText(QPointF(x + d + self._GAP, (self.height() - fm.height()) / 2.0 + fm.ascent()),
                       self.text())
        p.end()
