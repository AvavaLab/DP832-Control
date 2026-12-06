# DP832 Control — https://github.com/AvavaLab/DP832-Control
# Copyright (C) 2026 Avava (AvavaLab)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Оформление и виджеты DP832 Control (тёмная тема как у 2C53T Control)."""
import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from dp_i18n import tr
from dp_link import LIMITS

# --- цвета --------------------------------------------------------------------
CANVAS = "#02090b"
WINDOW = "#0b161a"
PANEL = "#112026"
CONTROL = "#162830"
WELL = "#061014"
BORDER = "#1c2f37"
STRONG = "#2d444e"
GRID = "#1c2f37"
GRID_MID = "#3d535c"
TEXT = "#c9d7dc"
BRIGHT = "#e6eff2"
MUTED = "#8aa1aa"
FAINT = "#5d747d"
GOOD = "#34d17a"
GOOD_DIM = "#0c261a"
BAD = "#ff4d4d"
BAD_DIM = "#2b1414"
ACCENT = "#ff6a4d"
WARN = "#ffb347"
CH = {1: "#ffc52b", 2: "#2fd0f0", 3: "#ff6fb5"}
CH_DIM = {1: "#2d2611", 2: "#0f2b33", 3: "#33152a"}

MONO = "DejaVu Sans Mono"
SANS = "DejaVu Sans"


def setup_fonts():
    global MONO, SANS
    have = set(QFontDatabase.families())
    MONO = next((f for f in ["JetBrains Mono", "Cascadia Mono", "Consolas", "SF Mono", "Menlo", "DejaVu Sans Mono"] if f in have), MONO)
    SANS = next((f for f in ["Inter", "Segoe UI", "Helvetica Neue", "DejaVu Sans"] if f in have), SANS)
    from PyQt6.QtWidgets import QApplication
    QApplication.setFont(sans(10))


def mono(size=11, bold=False):
    f = QFont(MONO)
    f.setPointSizeF(size)
    f.setBold(bold)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def sans(size=10, bold=False):
    f = QFont(SANS)
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def stylesheet():
    return """
QWidget { background:%(window)s; color:%(text)s; }
QMainWindow, QDialog { background:%(window)s; }
QFrame#Panel { background:%(panel)s; border:1px solid %(border)s; border-radius:6px; }
QLabel { background:transparent; }
QLabel#Muted { color:%(muted)s; }
QLabel#Title { color:%(bright)s; font-weight:bold; }
QPushButton { background:%(control)s; border:1px solid %(strong)s; border-radius:4px; padding:5px 10px; color:%(text)s; }
QPushButton:hover { background:%(border)s; border-color:%(mid)s; }
QPushButton:pressed { background:%(window)s; }
QPushButton:disabled { color:%(faint)s; border-color:%(border)s; background:%(window)s; }
QPushButton:checked { background:#1c2b45; border-color:#749aff; color:%(bright)s; }
QPushButton#Danger { background:%(bad_dim)s; border:1px solid #7a2a2a; color:%(bad)s; font-weight:bold; }
QPushButton#Danger:hover { border-color:%(bad)s; }
QPushButton#Primary { background:#3a1d14; border-color:%(accent)s; color:#ffd2c6; font-weight:bold; }
QPushButton#Primary:hover { background:#4a2418; }
QPushButton#Small { padding:2px 6px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTableWidget {
  background:%(well)s; border:1px solid %(border)s; border-radius:3px; padding:3px 5px; color:%(bright)s;
  selection-background-color:#24414c; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width:0; border:none; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color:%(mid)s; }
QComboBox QAbstractItemView { background:%(panel)s; border:1px solid %(strong)s; selection-background-color:%(control)s; }
QHeaderView::section { background:%(control)s; color:%(muted)s; border:none; border-right:1px solid %(border)s; padding:3px; }
QTableWidget { gridline-color:%(border)s; }
QTableCornerButton::section { background:%(control)s; border:none; }
QTabWidget::pane { border:1px solid %(border)s; border-radius:6px; top:-1px; background:%(panel)s; }
QTabBar::tab { background:%(window)s; color:%(muted)s; padding:7px 16px; border:1px solid %(border)s;
  border-bottom:none; border-top-left-radius:6px; border-top-right-radius:6px; margin-right:2px; }
QTabBar::tab:selected { background:%(panel)s; color:%(bright)s; font-weight:bold; }
QCheckBox { spacing:6px; background:transparent; }
QCheckBox::indicator { width:14px; height:14px; border:1px solid %(strong)s; border-radius:3px; background:%(well)s; }
QCheckBox::indicator:checked { background:%(good)s; border-color:%(good)s; }
QSlider::groove:horizontal { height:4px; background:%(border)s; border-radius:2px; }
QSlider::handle:horizontal { background:%(text)s; width:12px; margin:-5px 0; border-radius:6px; }
QStatusBar { background:%(window)s; color:%(muted)s; }
QScrollBar:vertical { background:%(window)s; width:10px; }
QScrollBar::handle:vertical { background:%(strong)s; border-radius:4px; min-height:20px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
QToolTip { background:%(panel)s; color:%(bright)s; border:1px solid %(strong)s; }
""" % dict(window=WINDOW, panel=PANEL, control=CONTROL, well=WELL, border=BORDER, strong=STRONG, mid=GRID_MID,
           text=TEXT, bright=BRIGHT, muted=MUTED, faint=FAINT, good=GOOD, bad=BAD, bad_dim=BAD_DIM,
           accent=ACCENT, sans=SANS)


def panel():
    f = QFrame()
    f.setObjectName("Panel")
    return f


def muted(text, wrap=False):
    lb = QLabel(text)
    lb.setObjectName("Muted")
    lb.setWordWrap(wrap)
    return lb


def title(text):
    lb = QLabel(text)
    lb.setObjectName("Title")
    return lb


def fmt_si(x, unit, digits=4):
    """1.234 мА, 12.30 В ..."""
    a = abs(x)
    if a and a < 1:
        return "%.*f м%s" % (max(0, digits - 3), x * 1000, unit)
    return "%.*f %s" % (max(0, digits - 1 - (len(str(int(a))) - 1)), x, unit)


# --- карточка канала -------------------------------------------------------------
class Spin(QDoubleSpinBox):
    """Число с шагом по колесу; Ctrl+колесо = шаг ×10. Сообщает новое значение с задержкой 350 мс."""
    committed = pyqtSignal(float)

    def __init__(self, decimals, step, maximum, suffix):
        super().__init__()
        self.setDecimals(decimals)
        self.setSingleStep(step)
        self.setRange(0, maximum)
        self.setSuffix(suffix)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setFont(mono(12, True))
        self.setMinimumWidth(110)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(350)
        self._t.timeout.connect(lambda: self.committed.emit(self.value()))
        self.valueChanged.connect(lambda _v: self._t.start())

    def set_quiet(self, v):
        if self.hasFocus() or self._t.isActive():
            return
        self.blockSignals(True)
        self.setValue(v)
        self.blockSignals(False)


class ChannelCard(QFrame):
    """Один канал: показания, установка U/I, выход, защиты, счётчик энергии."""
    def __init__(self, ch, post):
        super().__init__()
        self.ch = ch
        self.post = post             # post(callable(dev)) - отправить действие в рабочий поток
        lim = LIMITS[ch]
        col = CH[ch]
        self.setObjectName("Panel")
        self.setStyleSheet("QFrame#Panel { border:1px solid %s; }" % STRONG)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(5)

        head = QHBoxLayout()
        name = QLabel("CH%d" % ch)
        name.setFont(sans(15, True))
        name.setStyleSheet("color:%s;" % col)
        head.addWidget(name)
        rated = muted(lim["rated"])
        head.addWidget(rated)
        head.addStretch(1)
        self.badge = QLabel("—")
        self.badge.setFont(mono(10, True))
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedWidth(40)
        head.addWidget(self.badge)
        # two-part switch: ВКЛ | ВЫКЛ, the active half is lit (green = on, red = off)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.on_btn = QPushButton(tr("ВКЛ"))
        self.off_btn = QPushButton(tr("ВЫКЛ"))
        for b, val in ((self.on_btn, True), (self.off_btn, False)):
            b.setFixedWidth(48)
            b.setFont(sans(9, True))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: self._toggle_out(v))
            seg.addWidget(b)
        self.on_btn.setToolTip(tr("Включить выход"))
        self.off_btn.setToolTip(tr("Выключить выход"))
        head.addLayout(seg)
        self._paint_out(False)
        lay.addLayout(head)

        well = QFrame()
        well.setStyleSheet("background:%s; border:1px solid %s; border-radius:5px;" % (WELL, BORDER))
        g = QGridLayout(well)
        g.setContentsMargins(12, 2, 12, 2)
        g.setVerticalSpacing(0)
        self.v_lbl = QLabel("0.000")
        self.i_lbl = QLabel("0.000")
        self.p_lbl = QLabel("0.000")
        for row, (lbl, unit, size) in enumerate([(self.v_lbl, "V", 21), (self.i_lbl, "A", 21), (self.p_lbl, "W", 12)]):
            lbl.setFont(mono(size, True))
            lbl.setStyleSheet("color:%s; border:none;" % col)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            u = QLabel(unit)
            u.setFont(mono(max(11, size // 2)))
            u.setStyleSheet("color:%s; border:none;" % MUTED)
            g.addWidget(lbl, row, 0)
            g.addWidget(u, row, 1, Qt.AlignmentFlag.AlignBottom)
        g.setColumnStretch(0, 1)
        lay.addWidget(well)

        sets = QGridLayout()
        sets.setHorizontalSpacing(8)
        sets.addWidget(muted(tr("Напряжение")), 0, 0)
        sets.addWidget(muted(tr("Ограничение тока")), 0, 1)
        self.v_set = Spin(3, 0.01, lim["vmax"], " V")
        self.i_set = Spin(3, 0.001 if ch else 0.01, lim["imax"], " A")
        self.v_set.committed.connect(lambda v: self.post(lambda d: d.set_voltage(ch, v)))
        self.i_set.committed.connect(lambda i: self.post(lambda d: d.set_current(ch, i)))
        sets.addWidget(self.v_set, 1, 0)
        sets.addWidget(self.i_set, 1, 1)
        lay.addLayout(sets)

        quick = QHBoxLayout()
        quick.setSpacing(4)
        values = [1.8, 3.3, 5.0] if ch == 3 else [3.3, 5.0, 9.0, 12.0, 15.0, 24.0]
        for v in values:
            b = QPushButton(("%g" % v) + " V")
            b.setObjectName("Small")
            b.clicked.connect(lambda _c, v=v: self._quick(v))
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)

        prot = QGridLayout()
        prot.setHorizontalSpacing(6)
        self.ovp_chk = QCheckBox("OVP")
        self.ocp_chk = QCheckBox("OCP")
        self.ovp_val = Spin(3, 0.1, lim["ovpmax"], " V")
        self.ocp_val = Spin(3, 0.01, lim["ocpmax"], " A")
        for w in (self.ovp_val, self.ocp_val):
            w.setFont(mono(10))
            w.setMinimumWidth(90)
        self.ovp_chk.clicked.connect(lambda on: self.post(lambda d: d.set_ovp(ch, on=on)))
        self.ocp_chk.clicked.connect(lambda on: self.post(lambda d: d.set_ocp(ch, on=on)))
        self.ovp_val.committed.connect(lambda v: self.post(lambda d: d.set_ovp(ch, value=v)))
        self.ocp_val.committed.connect(lambda v: self.post(lambda d: d.set_ocp(ch, value=v)))
        prot.addWidget(self.ovp_chk, 0, 0)
        prot.addWidget(self.ovp_val, 0, 1)
        prot.addWidget(self.ocp_chk, 0, 2)
        prot.addWidget(self.ocp_val, 0, 3)
        lay.addLayout(prot)

        self.trip_row = QWidget()
        tr_l = QHBoxLayout(self.trip_row)
        tr_l.setContentsMargins(0, 0, 0, 0)
        self.trip_lbl = QLabel()
        self.trip_lbl.setStyleSheet("color:%s; font-weight:bold;" % BAD)
        tr_l.addWidget(self.trip_lbl, 1)
        clr = QPushButton(tr("Сбросить защиту"))
        clr.setObjectName("Danger")
        clr.clicked.connect(lambda: self.post(lambda d: d.clear_trip(ch)))
        tr_l.addWidget(clr)
        self.trip_row.hide()
        lay.addWidget(self.trip_row)

        bottom = QHBoxLayout()
        self.energy_lbl = muted("0 " + tr("мА·ч") + " · 0 " + tr("мВт·ч"))
        self.energy_lbl.setFont(mono(9))
        bottom.addWidget(self.energy_lbl, 1)
        self.reset_e = QPushButton(tr("Обнулить"))
        self.reset_e.setObjectName("Small")
        self.reset_e.setToolTip(tr("Обнулить счётчик ёмкости и энергии этого канала"))
        bottom.addWidget(self.reset_e)
        lay.addLayout(bottom)

        self.track_chk = None
        if ch == 1:
            self.track_chk = QCheckBox(tr("Слежение: CH2 повторяет CH1 (Track)"))
            self.track_chk.clicked.connect(lambda on: self.post(lambda d: d.set_track(on)))
            lay.addWidget(self.track_chk)
        lay.addStretch(1)
        self.set_enabled(False)

    def _toggle_out(self, on):
        self.post(lambda d: d.output(self.ch, on))

    def _paint_out(self, on):
        idle = "background:transparent; border:1px solid %s; color:%s;" % (BORDER, FAINT)
        lit_on = "background:%s; border:1px solid %s; color:#06140c;" % (GOOD, GOOD)
        lit_off = "background:%s; border:1px solid %s; color:%s;" % (BAD_DIM, BAD, BAD)
        idle += "padding:3px 2px;"; lit_on += "padding:3px 2px;"; lit_off += "padding:3px 2px;"
        self.on_btn.setStyleSheet((lit_on if on else idle) + "border-top-right-radius:0; border-bottom-right-radius:0;")
        self.off_btn.setStyleSheet((idle if on else lit_off) + "border-top-left-radius:0; border-bottom-left-radius:0; border-left:none;")

    def _quick(self, v):
        self.v_set.setValue(v)

    def set_enabled(self, on):
        for w in (self.on_btn, self.off_btn, self.v_set, self.i_set, self.ovp_chk, self.ocp_chk, self.ovp_val, self.ocp_val):
            w.setEnabled(on)

    def show_status(self, st):
        """st: dict(v, i, p, on, mode, ovp_trip, ocp_trip)"""
        self.v_lbl.setText("%.3f" % st["v"])
        self.i_lbl.setText("%.4f" % st["i"] if st["i"] < 1 else "%.3f" % st["i"])
        self.p_lbl.setText("%.3f" % st["p"])
        on = st["on"]
        self._paint_out(on)
        if on:
            mode = st.get("mode", "CV")
            colr = {"CV": GOOD, "CC": WARN}.get(mode, BAD)
            self.badge.setText(mode)
            self.badge.setStyleSheet("color:%s; border:1px solid %s; border-radius:3px;" % (colr, colr))
        else:
            self.badge.setText("—")
            self.badge.setStyleSheet("color:%s; border:1px solid %s; border-radius:3px;" % (FAINT, BORDER))
        trips = []
        if st.get("ovp_trip"):
            trips.append(tr("сработала OVP (перенапряжение)"))
        if st.get("ocp_trip"):
            trips.append(tr("сработала OCP (перегрузка по току)"))
        if trips:
            self.trip_lbl.setText("⚠ " + ", ".join(trips))
        self.trip_row.setVisible(bool(trips))

    def show_settings(self, s):
        """s: dict(vset, iset, ovp, ocp, ovp_on, ocp_on, track)"""
        self.v_set.set_quiet(s["vset"])
        self.i_set.set_quiet(s["iset"])
        self.ovp_val.set_quiet(s["ovp"])
        self.ocp_val.set_quiet(s["ocp"])
        self.ovp_chk.setChecked(s["ovp_on"])
        self.ocp_chk.setChecked(s["ocp_on"])
        if self.track_chk is not None and "track" in s:
            self.track_chk.setChecked(s["track"])

    def show_energy(self, mah, mwh):
        def nice(x, unit):
            if x >= 10000:
                return "%.2f %s" % (x / 1000, tr(unit))
            return "%.1f %s" % (x, tr("м" + unit))
        self.energy_lbl.setText("%s · %s" % (nice(mah, "А·ч"), nice(mwh, "Вт·ч")))


# --- график по времени ------------------------------------------------------------
class TimePlot(QWidget):
    """Самописец: U, I или P трёх каналов по времени. Наведите мышь - покажет значения."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.samples = []          # [(t, {ch: (v, i, p)})]
        self.quantity = 0          # 0 U, 1 I, 2 P
        self.window = 120.0        # сек (0 = вся запись)
        self.visible = {1: True, 2: True, 3: True}
        self.paused = False
        self.frozen_end = None
        self.hover_x = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def view(self):
        if not self.samples:
            return []
        end = self.frozen_end if self.paused and self.frozen_end else self.samples[-1][0]
        if self.window <= 0:
            return [s for s in self.samples if s[0] <= end]
        start = end - self.window
        # бинарный поиск начала окна
        lo, hi = 0, len(self.samples)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.samples[mid][0] < start:
                lo = mid + 1
            else:
                hi = mid
        return [s for s in self.samples[lo:] if s[0] <= end]

    def set_paused(self, p):
        self.paused = p
        self.frozen_end = self.samples[-1][0] if (p and self.samples) else None
        self.update()

    def mouseMoveEvent(self, e):
        self.hover_x = e.position().x()
        self.update()

    def leaveEvent(self, e):
        self.hover_x = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(CANVAS))
        data = self.view()
        L, R, T, B = 62, 12, 12, 26
        w, h = self.width() - L - R, self.height() - T - B
        if w < 50 or h < 50:
            return
        unit = ["V", "A", "W"][self.quantity]
        q = self.quantity
        vals = [s[1][c][q] for s in data for c in (1, 2, 3) if self.visible[c] and c in s[1]]
        ymax = max(vals) if vals else 1.0
        ymin = min(0.0, min(vals)) if vals else 0.0
        ymax = nice_ceil(max(ymax * 1.08, [1.0, 0.01, 0.1][q]))
        if data:
            t1 = data[-1][0]
            t0 = t1 - self.window if self.window > 0 else data[0][0]
        else:
            t1 = time.time()
            t0 = t1 - (self.window or 60)
        span = max(1e-6, t1 - t0)

        def X(t):
            return L + (t - t0) / span * w

        def Y(v):
            return T + h - (v - ymin) / (ymax - ymin) * h

        p.setFont(mono(8))
        for k in range(6):
            yv = ymin + (ymax - ymin) * k / 5
            y = Y(yv)
            p.setPen(QPen(QColor(GRID_MID if k == 0 else GRID), 1))
            p.drawLine(QPointF(L, y), QPointF(L + w, y))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, y - 8, L - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "%g %s" % (round(yv, 4), unit))
        for k in range(7):
            t = t0 + span * k / 6
            x = X(t)
            p.setPen(QPen(QColor(GRID), 1))
            p.drawLine(QPointF(x, T), QPointF(x, T + h))
            p.setPen(QColor(FAINT))
            p.drawText(QRectF(x - 40, T + h + 4, 80, 16), Qt.AlignmentFlag.AlignCenter, time.strftime("%H:%M:%S", time.localtime(t)))
        if not data:
            p.setPen(QColor(MUTED))
            p.setFont(sans(11))
            p.drawText(QRectF(L, T, w, h), Qt.AlignmentFlag.AlignCenter, tr("Нет данных - подключите блок"))
            return
        step = max(1, len(data) // (w * 2))
        for c in (1, 2, 3):
            if not self.visible[c]:
                continue
            path = QPainterPath()
            first = True
            for s in data[::step]:
                if c not in s[1]:
                    continue
                pt = QPointF(X(s[0]), Y(s[1][c][q]))
                if first:
                    path.moveTo(pt)
                    first = False
                else:
                    path.lineTo(pt)
            p.setPen(QPen(QColor(CH[c]), 1.6))
            p.drawPath(path)
        if self.hover_x is not None and L <= self.hover_x <= L + w:
            t = t0 + (self.hover_x - L) / w * span
            best = min(data, key=lambda s: abs(s[0] - t))
            p.setPen(QPen(QColor(GRID_MID), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(X(best[0]), T), QPointF(X(best[0]), T + h))
            lines = [(time.strftime("%H:%M:%S", time.localtime(best[0])), BRIGHT)]
            for c in (1, 2, 3):
                if self.visible[c] and c in best[1]:
                    v, i, pw = best[1][c]
                    lines.append(("CH%d  %.3f V  %.4f A  %.3f W" % (c, v, i, pw), CH[c]))
            p.setFont(mono(9))
            bw = 270
            bx = min(L + w - bw - 4, max(L + 4, self.hover_x + 10))
            p.fillRect(QRectF(bx, T + 4, bw, 16 * len(lines) + 8), QColor(20, 34, 40, 230))
            for n, (ln, colr) in enumerate(lines):
                p.setPen(QColor(colr))
                p.drawText(QPointF(bx + 8, T + 20 + 16 * n), ln)


def nice_ceil(x):
    if x <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(x))
    for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if m * e >= x - 1e-12:
            return m * e
    return 10 * e


# --- график X-Y (ВАХ) и просмотр программы таймера ---------------------------------
class XYPlot(QWidget):
    def __init__(self, xlabel="V", ylabel="A", color=GOOD, steps=False):
        super().__init__()
        self.setMinimumHeight(200)
        self.points = []
        self.xlabel, self.ylabel = xlabel, ylabel
        self.color = color
        self.steps = steps
        self.setMouseTracking(True)
        self.hover = None

    def set_points(self, pts):
        self.points = list(pts)
        self.update()

    def mouseMoveEvent(self, e):
        self.hover = e.position().x()
        self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(CANVAS))
        L, R, T, B = 62, 14, 12, 28
        w, h = self.width() - L - R, self.height() - T - B
        if w < 40 or h < 40:
            return
        pts = self.points
        xs = [x for x, _ in pts] or [0, 1]
        ys = [y for _, y in pts] or [0, 1]
        x0, x1 = min(0.0, min(xs)), nice_ceil(max(xs)) if max(xs) > 0 else 1.0
        y0, y1 = min(0.0, min(ys)), nice_ceil(max(ys) * 1.05) if max(ys) > 0 else 1.0

        def X(v):
            return L + (v - x0) / max(1e-12, x1 - x0) * w

        def Y(v):
            return T + h - (v - y0) / max(1e-12, y1 - y0) * h

        p.setFont(mono(8))
        for k in range(6):
            yv = y0 + (y1 - y0) * k / 5
            p.setPen(QPen(QColor(GRID_MID if k == 0 else GRID), 1))
            p.drawLine(QPointF(L, Y(yv)), QPointF(L + w, Y(yv)))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, Y(yv) - 8, L - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "%g %s" % (round(yv, 4), self.ylabel))
        for k in range(6):
            xv = x0 + (x1 - x0) * k / 5
            p.setPen(QPen(QColor(GRID), 1))
            p.drawLine(QPointF(X(xv), T), QPointF(X(xv), T + h))
            p.setPen(QColor(FAINT))
            p.drawText(QRectF(X(xv) - 40, T + h + 6, 80, 16), Qt.AlignmentFlag.AlignCenter, "%g %s" % (round(xv, 3), self.xlabel))
        if not pts:
            return
        path = QPainterPath()
        path.moveTo(QPointF(X(pts[0][0]), Y(pts[0][1])))
        for n, (x, y) in enumerate(pts[1:], 1):
            if self.steps:
                path.lineTo(QPointF(X(x), Y(pts[n - 1][1])))
            path.lineTo(QPointF(X(x), Y(y)))
        p.setPen(QPen(QColor(self.color), 1.8))
        p.drawPath(path)
        if not self.steps and len(pts) < 200:
            p.setBrush(QColor(self.color))
            for x, y in pts:
                p.drawEllipse(QPointF(X(x), Y(y)), 2.2, 2.2)
        if self.hover is not None and L <= self.hover <= L + w:
            xv = x0 + (self.hover - L) / w * (x1 - x0)
            bx, by = min(pts, key=lambda q: abs(q[0] - xv))
            p.setPen(QPen(QColor(GRID_MID), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(X(bx), T), QPointF(X(bx), T + h))
            p.setPen(QColor(BRIGHT))
            p.setFont(mono(9))
            p.drawText(QPointF(L + 8, T + 16), "%s = %.4g   %s = %.5g" % (self.xlabel, bx, self.ylabel, by))
