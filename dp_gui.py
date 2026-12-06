# DP832 Control — https://github.com/AvavaLab/DP832-Control
# Copyright (C) 2026 Avava (AvavaLab)
# SPDX-License-Identifier: GPL-3.0-or-later
"""DP832 Control - программа для блока питания RIGOL DP832 / DP832A.

Запуск: py -3 dp_gui.py  (или ярлык «DP832 Control»).
Нужны: PyQt6, для USB ещё pyvisa + NI-VISA. Для сети ничего, кроме Python.
"""
import csv
import math
import os
import queue
import sys
import threading
import time

import dp_i18n
dp_i18n.init()
from dp_i18n import tr

from PyQt6.QtCore import QThread, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
                             QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QFrame, QSlider, QSpinBox, QSplitter, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import dp_link
import dp_widgets as W
from dp_link import CHANNELS, DP832, LIMITS, LinkError

APP = "DP832 Control"
VERSION = "1.0.2"
DONATE_URL = "https://send.monobank.ua/jar/2zZwypswRh"
HERE = dp_i18n.HERE
LOGDIR = os.path.join(HERE, "журналы")


# =============================================================================
# рабочий поток: единственный, кто говорит с блоком
# =============================================================================
class Worker(QThread):
    connected = pyqtSignal(dict)
    disconnected = pyqtSignal(str)
    status = pyqtSignal(float, dict)
    settings = pyqtSignal(dict)
    system = pyqtSignal(dict)
    message = pyqtSignal(str)
    console = pyqtSignal(str)
    sweep_point = pyqtSignal(float, float, float)
    sweep_done = pyqtSignal(str)
    timer_state = pyqtSignal(int, bool)
    result = pyqtSignal(str, object)

    def __init__(self):
        super().__init__()
        self.q = queue.Queue()
        self.dev = None
        self.running = True
        self.period = 0.25
        self.abort = threading.Event()
        self.timer_watch = None       # канал, у которого запущен таймер

    def post(self, fn):
        self.q.put(fn)

    def connect_to(self, kind, addr):
        self.q.put(("connect", kind, addr))

    def disconnect_dev(self):
        self.q.put(("disconnect",))

    def stop(self):
        self.running = False
        self.abort.set()
        self.q.put(("quit",))
        self.wait(3000)

    def _drop(self, reason):
        if self.dev:
            try:
                self.dev.t.close()
            except Exception:
                pass
        self.dev = None
        self.disconnected.emit(reason)

    def _do_connect(self, kind, addr):
        if self.dev:
            self._drop("")
        try:
            if kind == "lan":
                host, _, port = addr.partition(":")
                try:
                    t = dp_link.SocketTransport(host.strip(), int(port) if port else dp_link.LAN_PORT)
                except LinkError as e1:
                    try:    # запасной путь: VXI-11 через NI-VISA
                        t = dp_link.VisaTransport("TCPIP0::%s::INSTR" % host.strip())
                    except LinkError:
                        raise e1
            elif kind == "usb":
                t = dp_link.VisaTransport(addr.strip())
            else:
                t = dp_link.SimTransport()
            d = DP832(t)
            d.identify()
            opt = d.options()
            self.dev = d
            self.connected.emit(dict(kind=kind, address=t.address, idn=d.idn, model=d.model, serial=d.serial,
                                     firmware=d.firmware, options=opt))
            self._read_settings()
            self.system.emit(d.get_system())
        except LinkError as e:
            self.dev = None
            self.disconnected.emit(str(e))
        except Exception as e:
            self.dev = None
            self.disconnected.emit("%s: %s" % (type(e).__name__, e))

    def _read_settings(self):
        d = self.dev
        out = {}
        track = d.track()
        for ch in CHANNELS:
            v, i = d.setpoints(ch)
            pr = d.protection(ch)
            out[ch] = dict(vset=v, iset=i, track=track, **pr)
        self.settings.emit(out)

    def run(self):
        n = 0
        while self.running:
            t_start = time.time()
            # команды из окна
            while True:
                try:
                    item = self.q.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, tuple):
                    if item[0] == "quit":
                        if self.dev:
                            try:
                                self.dev.close()
                            except Exception:
                                pass
                        return
                    if item[0] == "connect":
                        self._do_connect(item[1], item[2])
                        n = 0
                    elif item[0] == "disconnect" and self.dev:
                        try:
                            self.dev.close()
                        except Exception:
                            pass
                        self.dev = None
                        self.disconnected.emit("")
                    continue
                if not self.dev:
                    continue
                try:
                    item(self.dev)
                except LinkError as e:
                    self._drop(str(e))
                except Exception as e:
                    self.message.emit(tr("Ошибка: ") + str(e))
            # опрос
            if self.dev:
                try:
                    st = {}
                    d = self.dev
                    for ch in CHANNELS:
                        v, i, p = d.measure(ch)
                        on = d.output_state(ch)
                        mode = d.mode(ch) if on else "OFF"
                        st[ch] = dict(v=v, i=i, p=p, on=on, mode=mode)
                    if n % 4 == 0:
                        for ch in CHANNELS:
                            ov, oc = d.tripped(ch)
                            st[ch]["ovp_trip"], st[ch]["ocp_trip"] = ov, oc
                        self._last_trip = {ch: (st[ch]["ovp_trip"], st[ch]["ocp_trip"]) for ch in CHANNELS}
                    else:
                        for ch in CHANNELS:
                            ov, oc = getattr(self, "_last_trip", {}).get(ch, (False, False))
                            st[ch]["ovp_trip"], st[ch]["ocp_trip"] = ov, oc
                    self.status.emit(time.time(), st)
                    if n % 12 == 6:
                        self._read_settings()
                    if n % 40 == 20:
                        self.system.emit(d.get_system())
                    if self.timer_watch and n % 8 == 3:
                        on = d.timer_state(self.timer_watch)
                        self.timer_state.emit(self.timer_watch, on)
                        if not on:
                            self.timer_watch = None
                    n += 1
                except LinkError as e:
                    self._drop(str(e))
                except Exception as e:
                    self.message.emit(tr("Ошибка опроса: ") + str(e))
            el = time.time() - t_start
            time.sleep(max(0.02, self.period - el) if self.dev else 0.1)


# =============================================================================
# вкладки
# =============================================================================
class GraphTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        bar = QHBoxLayout()
        self.qty = QComboBox()
        self.qty.addItems([tr("Напряжение, V"), tr("Ток, A"), tr("Мощность, W")])
        self.qty.currentIndexChanged.connect(self._qty)
        bar.addWidget(self.qty)
        self.win_box = QComboBox()
        self.windows = [(30, tr("30 секунд")), (120, tr("2 минуты")), (600, tr("10 минут")), (3600, tr("1 час")),
                        (6 * 3600, tr("6 часов")), (0, tr("Вся запись"))]
        self.win_box.addItems([t for _, t in self.windows])
        self.win_box.setCurrentIndex(1)
        self.win_box.currentIndexChanged.connect(self._win)
        bar.addWidget(self.win_box)
        self.chk = {}
        for ch in CHANNELS:
            c = QCheckBox("CH%d" % ch)
            c.setChecked(True)
            c.setStyleSheet("color:%s; font-weight:bold;" % W.CH[ch])
            c.toggled.connect(lambda on, ch=ch: self._vis(ch, on))
            bar.addWidget(c)
            self.chk[ch] = c
        bar.addStretch(1)
        self.pause = QPushButton(tr("Пауза"))
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self._pause)
        bar.addWidget(self.pause)
        self.rec = QPushButton(tr("● Запись в CSV"))
        self.rec.setCheckable(True)
        self.rec.toggled.connect(self.win.toggle_csv)
        bar.addWidget(self.rec)
        folder = QPushButton(tr("Папка журналов"))
        folder.clicked.connect(lambda: (os.makedirs(LOGDIR, exist_ok=True),
                                        QDesktopServices.openUrl(QUrl.fromLocalFile(LOGDIR))))
        bar.addWidget(folder)
        clr = QPushButton(tr("Очистить"))
        clr.clicked.connect(self._clear)
        bar.addWidget(clr)
        lay.addLayout(bar)
        self.plot = W.TimePlot()
        lay.addWidget(self.plot, 1)
        self.stats = QTableWidget(3, 7)
        self.stats.setHorizontalHeaderLabels([tr("U мин"), tr("U макс"), tr("U средн"), tr("I мин"), tr("I макс"),
                                              tr("I средн"), tr("P средн")])
        self.stats.setVerticalHeaderLabels(["CH1", "CH2", "CH3"])
        self.stats.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.stats.verticalHeader().setDefaultSectionSize(22)
        self.stats.setFixedHeight(22 * 3 + 34)
        self.stats.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.stats.setFont(W.mono(9))
        lay.addWidget(self.stats)
        lay.addWidget(W.muted(tr("Статистика считается по видимому окну графика. Наведите мышь на график - покажет точные значения.")))

    def _qty(self, i):
        self.plot.quantity = i
        self.plot.update()

    def _win(self, i):
        self.plot.window = self.windows[i][0]
        self.plot.update()

    def _vis(self, ch, on):
        self.plot.visible[ch] = on
        self.plot.update()

    def _pause(self, on):
        self.plot.set_paused(on)
        self.pause.setText(tr("Продолжить") if on else tr("Пауза"))

    def _clear(self):
        self.plot.samples.clear()
        self.plot.update()

    def refresh(self):
        if not self.plot.paused:
            self.plot.update()
        data = self.plot.view()
        for r, ch in enumerate(CHANNELS):
            vals = [s[1][ch] for s in data if ch in s[1]]
            if not vals:
                continue
            vs = [x[0] for x in vals]
            is_ = [x[1] for x in vals]
            ps = [x[2] for x in vals]
            row = [min(vs), max(vs), sum(vs) / len(vs), min(is_), max(is_), sum(is_) / len(is_), sum(ps) / len(ps)]
            fmts = ["%.3f", "%.3f", "%.3f", "%.4f", "%.4f", "%.4f", "%.3f"]
            for c, (x, f) in enumerate(zip(row, fmts)):
                it = QTableWidgetItem(f % x)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.stats.setItem(r, c, it)


def make_template(kind, lo, hi, points, interval):
    """Значения шаблона (список чисел)."""
    pts = max(2, int(points))
    out = []
    for k in range(pts):
        x = k / (pts - 1) if pts > 1 else 0
        ph = k / pts
        if kind == 0:     # синус
            y = 0.5 - 0.5 * math.cos(2 * math.pi * ph)
        elif kind == 1:   # меандр
            y = 1.0 if ph < 0.5 else 0.0
        elif kind == 2:   # треугольник
            y = 2 * ph if ph < 0.5 else 2 - 2 * ph
        elif kind == 3:   # подъём
            y = x
        elif kind == 4:   # спад
            y = 1 - x
        else:             # экспонента-заряд
            y = 1 - math.exp(-5 * x)
        out.append(lo + (hi - lo) * y)
    return out


class TimerTab(QWidget):
    """Программа выхода по шагам: U, I, длительность. Загружается в таймер блока."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        left = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Канал")))
        self.ch = QComboBox()
        self.ch.addItems(["CH1", "CH2", "CH3"])
        top.addWidget(self.ch)
        top.addStretch(1)
        left.addLayout(top)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Напряжение, V"), tr("Ток, A"), tr("Время, с")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.itemChanged.connect(lambda _i: self.preview())
        left.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, fn in [(tr("+ Шаг"), self.add_row), (tr("− Шаг"), self.del_row), (tr("Очистить"), self.clear),
                         (tr("Открыть…"), self.load_csv), (tr("Сохранить…"), self.save_csv),
                         (tr("Прочитать из блока"), self.read_device)]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        lay.addLayout(left, 3)

        mid = QVBoxLayout()
        gen = W.panel()
        gl = QGridLayout(gen)
        gl.setContentsMargins(8, 6, 8, 6)
        gl.setVerticalSpacing(4)
        self.kind = QComboBox()
        self.kind.addItems([tr("Синус"), tr("Меандр"), tr("Треугольник"), tr("Подъём"), tr("Спад"), tr("Заряд (экспонента)")])
        self.obj = QComboBox()
        self.obj.addItems([tr("меняется напряжение"), tr("меняется ток")])
        self.lo = QDoubleSpinBox()
        self.hi = QDoubleSpinBox()
        self.fix = QDoubleSpinBox()
        for s, v in ((self.lo, 0.0), (self.hi, 5.0), (self.fix, 1.0)):
            s.setDecimals(3)
            s.setRange(0, 32)
            s.setValue(v)
        self.npts = QSpinBox()
        self.npts.setRange(2, 2048)
        self.npts.setValue(20)
        self.dt = QSpinBox()
        self.dt.setRange(1, 99999)
        self.dt.setValue(1)
        self.dt.setSuffix(tr(" с"))
        gl.addWidget(self.kind, 1, 0, 1, 2)
        gl.addWidget(self.obj, 1, 2, 1, 2)
        gl.addWidget(W.muted(tr("от")), 2, 0)
        gl.addWidget(self.lo, 2, 1)
        gl.addWidget(W.muted(tr("до")), 2, 2)
        gl.addWidget(self.hi, 2, 3)
        self.fix_lbl = W.muted(tr("ток, A"))
        gl.addWidget(self.fix_lbl, 3, 0)
        gl.addWidget(self.fix, 3, 1)
        gl.addWidget(W.muted(tr("шагов")), 3, 2)
        gl.addWidget(self.npts, 3, 3)
        gl.addWidget(W.muted(tr("шаг")), 4, 0)
        gl.addWidget(self.dt, 4, 1)
        b = QPushButton(tr("Построить"))
        b.clicked.connect(self.build)
        gl.addWidget(b, 4, 2, 1, 2)
        self.obj.currentIndexChanged.connect(lambda i: self.fix_lbl.setText(tr("ток, A") if i == 0 else tr("напряжение, V")))
        gtabs = QTabWidget()
        gtabs.addTab(gen, tr("Шаблон программы"))
        gtabs.addTab(self._build_dev_template(), tr("Шаблон блока"))
        mid.addWidget(gtabs)

        run = W.panel()
        rl = QGridLayout(run)
        rl.setContentsMargins(8, 6, 8, 6)
        rl.setVerticalSpacing(4)
        rl.addWidget(W.muted(tr("Повторов (0 = без конца)")), 0, 0)
        self.cycles = QSpinBox()
        self.cycles.setRange(0, 99999)
        self.cycles.setValue(1)
        rl.addWidget(self.cycles, 0, 1)
        rl.addWidget(W.muted(tr("После окончания")), 1, 0)
        self.ends = QComboBox()
        self.ends.addItems([tr("выключить выход"), tr("оставить последний шаг")])
        rl.addWidget(self.ends, 1, 1)
        self.start_btn = QPushButton(tr("▶ Загрузить и запустить"))
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton(tr("■ Остановить"))
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.clicked.connect(self.stop)
        rl.addWidget(self.start_btn, 2, 0)
        rl.addWidget(self.stop_btn, 2, 1)
        self.state = W.muted(tr("Таймер не запущен"))
        rl.addWidget(self.state, 3, 0, 1, 2)
        mid.addWidget(run)
        mid.addStretch(1)
        lay.addLayout(mid, 3)

        right = QVBoxLayout()
        self.prev_v = W.XYPlot(tr("с"), "V", W.CH[1], steps=True)
        self.prev_v.setMinimumHeight(150)
        right.addWidget(self.prev_v, 1)
        self.total = W.muted("")
        right.addWidget(self.total)
        right.addWidget(W.muted(tr("Программа выполняется самим блоком - программу на ПК можно закрыть. "
                                   "До 2048 шагов, шаг от 1 с."), wrap=True))
        lay.addLayout(right, 4)
        for v, i, s in [(3.3, 1.0, 2), (5.0, 1.0, 2), (12.0, 0.5, 3), (0.0, 0.5, 1)]:
            self.add_row(v, i, s)

    DEV_KINDS = [("SINE", "Синус"), ("SQUARE", "Импульс"), ("RAMP", "Пила"), ("UP", "Подъём"), ("DN", "Спад"),
                 ("UPDN", "Подъём-спад"), ("RISE", "Эксп. подъём"), ("FALL", "Эксп. спад")]

    def _build_dev_template(self):
        p = QWidget()
        g = QGridLayout(p)
        g.setContentsMargins(8, 6, 8, 6)
        g.setVerticalSpacing(4)
        self.dk = QComboBox()
        self.dk.addItems([tr(n) for _, n in self.DEV_KINDS])
        self.dobj = QComboBox()
        self.dobj.addItems([tr("меняется напряжение"), tr("меняется ток")])
        self.dmax, self.dmin, self.dfix = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for s, v in ((self.dmax, 5.0), (self.dmin, 0.0), (self.dfix, 1.0)):
            s.setDecimals(3)
            s.setRange(0, 32)
            s.setValue(v)
        self.dpts, self.dint, self.dwid, self.dper, self.dsym, self.drate = (QSpinBox() for _ in range(6))
        for s, lo, hi, v in ((self.dpts, 10, 2048, 10), (self.dint, 1, 99999, 1), (self.dwid, 1, 99998, 5),
                             (self.dper, 2, 99999, 10), (self.dsym, 0, 100, 50), (self.drate, 0, 10, 0)):
            s.setRange(lo, hi)
            s.setValue(v)
        self.dinv = QCheckBox(tr("инверсия"))
        g.addWidget(self.dk, 0, 0, 1, 2)
        g.addWidget(self.dobj, 0, 2, 1, 2)
        rows = [(tr("макс"), self.dmax, tr("мин"), self.dmin),
                (tr("второй параметр"), self.dfix, tr("точек"), self.dpts),
                (tr("шаг, с"), self.dint, tr("симметрия, %"), self.dsym),
                (tr("ширина, с"), self.dwid, tr("период, с"), self.dper)]
        self._dev_widgets = {}
        for r, (l1, w1, l2, w2) in enumerate(rows, 1):
            a, b = W.muted(l1), W.muted(l2)
            g.addWidget(a, r, 0)
            g.addWidget(w1, r, 1)
            g.addWidget(b, r, 2)
            g.addWidget(w2, r, 3)
            self._dev_widgets[w1] = a
            self._dev_widgets[w2] = b
        self.drate_lbl = W.muted(tr("индекс 0-10"))
        g.addWidget(self.drate_lbl, 5, 0)
        g.addWidget(self.drate, 5, 1)
        g.addWidget(self.dinv, 5, 2, 1, 2)
        self._dev_widgets[self.drate] = self.drate_lbl
        b = QPushButton(tr("Построить в блоке"))
        b.setToolTip(tr("Блок сам рассчитает шаги по своему шаблону; результат появится в таблице"))
        b.clicked.connect(self.build_device)
        g.addWidget(b, 6, 0, 1, 4)
        self.dk.currentIndexChanged.connect(self._dev_kind)
        self._dev_kind(0)
        return p

    def _dev_kind(self, i):
        kind = self.DEV_KINDS[i][0]
        vis = {self.dpts: kind != "SQUARE", self.dint: kind != "SQUARE", self.dwid: kind == "SQUARE",
               self.dper: kind == "SQUARE", self.dsym: kind == "RAMP", self.drate: kind in ("RISE", "FALL")}
        for w, on in vis.items():
            w.setVisible(on)
            self._dev_widgets[w].setVisible(on)
        self.dinv.setVisible(kind in ("SINE", "SQUARE", "RAMP"))

    def _confirm_overwrite(self):
        return QMessageBox.question(self, APP, tr("Программа таймера в блоке на этом канале будет заменена. Продолжить?")) \
            == QMessageBox.StandardButton.Yes

    def build_device(self):
        if not self.win.connected or not self._confirm_overwrite():
            return
        ch = self.ch.currentIndex() + 1
        kind = self.DEV_KINDS[self.dk.currentIndex()][0]
        obj = "V" if self.dobj.currentIndex() == 0 else "C"
        args = dict(kind=kind, obj=obj, fixed=self.dfix.value(), vmax=self.dmax.value(), vmin=self.dmin.value(),
                    points=self.dpts.value(), interval=self.dint.value(), invert=self.dinv.isChecked(),
                    width=self.dwid.value(), period=self.dper.value(), symmetry=self.dsym.value(), rate=self.drate.value())
        sig = self.win.worker.result
        self.win.worker.post(lambda d: sig.emit("timer_prog", (ch, d.timer_template(ch, **args))))
        self.state.setText(tr("Блок строит шаблон…"))

    def read_device(self):
        if not self.win.connected:
            return
        ch = self.ch.currentIndex() + 1
        sig = self.win.worker.result
        self.win.worker.post(lambda d: sig.emit("timer_prog", (ch, d.timer_read(ch))))
        self.state.setText(tr("Читаю программу из блока…"))

    def on_program(self, data):
        ch, (steps, cycles, ends) = data
        self.table.setRowCount(0)
        for v, i, s in steps:
            self.add_row(v, i, s)
        self.cycles.setValue(cycles)
        self.ends.setCurrentIndex(1 if ends.startswith("LAST") else 0)
        self.state.setText(tr("Программа CH%d из блока: %d шагов") % (ch, len(steps)))

    def add_row(self, v=None, i=None, s=None):
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            last = self.steps()
            v, i, s = last[-1] if last else (5.0, 1.0, 1)
        r = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(r)
        for c, x in enumerate((v, i, s)):
            it = QTableWidgetItem("%g" % x)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        self.preview()

    def del_row(self):
        r = self.table.currentRow()
        if r < 0:
            r = self.table.rowCount() - 1
        if r >= 0:
            self.table.removeRow(r)
        self.preview()

    def clear(self):
        self.table.setRowCount(0)
        self.preview()

    def steps(self):
        out = []
        for r in range(self.table.rowCount()):
            try:
                v = float(self.table.item(r, 0).text().replace(",", "."))
                i = float(self.table.item(r, 1).text().replace(",", "."))
                s = max(1, int(round(float(self.table.item(r, 2).text().replace(",", ".")))))
                out.append((v, i, s))
            except (AttributeError, ValueError):
                pass
        return out

    def preview(self):
        st = self.steps()
        pts = []
        t = 0
        for v, _i, s in st:
            pts.append((t, v))
            t += s
        if st:
            pts.append((t, st[-1][0]))
        self.prev_v.set_points(pts)
        self.total.setText(tr("Шагов: %d, длительность цикла: %d с") % (len(st), t))

    def build(self):
        vals = make_template(self.kind.currentIndex(), self.lo.value(), self.hi.value(), self.npts.value(), self.dt.value())
        self.table.setRowCount(0)
        for x in vals:
            if self.obj.currentIndex() == 0:
                self.add_row(round(x, 3), self.fix.value(), self.dt.value())
            else:
                self.add_row(self.fix.value(), round(x, 4), self.dt.value())

    def start(self):
        ch = self.ch.currentIndex() + 1
        st = self.steps()
        if not st:
            return
        vmax = max(v for v, _, _ in st)
        if vmax > LIMITS[ch]["vmax"]:
            QMessageBox.warning(self, APP, tr("В программе есть напряжение выше предела канала CH%d (%.1f V).") % (ch, LIMITS[ch]["vmax"]))
            return
        if not self._confirm_overwrite():
            return
        cyc = self.cycles.value()
        ends = "OFF" if self.ends.currentIndex() == 0 else "LAST"

        def job(d):
            d.timer_upload(ch, st, cyc, ends)
            d.timer_run(ch, True)
            self.win.worker.timer_watch = ch
        self.win.worker.post(job)
        self.state.setText(tr("Запущено на CH%d") % ch)

    def stop(self):
        ch = self.ch.currentIndex() + 1
        self.win.worker.post(lambda d: d.timer_run(ch, False))
        self.state.setText(tr("Остановлено"))

    def on_timer_state(self, ch, on):
        self.state.setText((tr("Выполняется на CH%d") % ch) if on else tr("Программа завершена"))

    def save_csv(self):
        fn, _ = QFileDialog.getSaveFileName(self, tr("Сохранить программу"), HERE, "CSV (*.csv)")
        if not fn:
            return
        with open(fn, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["U_V", "I_A", "t_s"])
            for row in self.steps():
                w.writerow(row)

    def load_csv(self):
        fn, _ = QFileDialog.getOpenFileName(self, tr("Открыть программу"), HERE, "CSV (*.csv *.txt)")
        if not fn:
            return
        self.table.setRowCount(0)
        with open(fn, encoding="utf-8-sig") as f:
            text = f.read()
        delim = ";" if ";" in text else ("\t" if "\t" in text else ",")
        if True:
            for row in csv.reader(text.splitlines(), delimiter=delim):
                try:
                    self.add_row(*(float(x.replace(",", ".")) for x in row[:3]))
                except (ValueError, TypeError):
                    pass


class DelayTab(QWidget):
    """Delayer: выход канала включается и выключается по шагам (состояние + время). Выполняет сам блок."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        left = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Канал")))
        self.ch = QComboBox()
        self.ch.addItems(["CH1", "CH2", "CH3"])
        top.addWidget(self.ch)
        top.addStretch(1)
        left.addLayout(top)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Выход"), tr("Время, с")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.itemChanged.connect(lambda _i: self.preview())
        left.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, fn in [(tr("+ Шаг"), self.add_row), (tr("− Шаг"), self.del_row), (tr("Очистить"), self.clear),
                         (tr("Прочитать из блока"), self.read_device)]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        left.addWidget(W.muted(tr("В столбце «Выход»: 1 или ВКЛ - включён, 0 или ВЫКЛ - выключен.")))
        lay.addLayout(left, 3)

        mid = QVBoxLayout()
        gen = W.panel()
        gl = QGridLayout(gen)
        gl.setContentsMargins(8, 6, 8, 6)
        gl.setVerticalSpacing(4)
        gl.addWidget(W.title(tr("Генератор шагов блока")), 0, 0, 1, 4)
        self.gcount = QSpinBox()
        self.gcount.setRange(1, 2048)
        self.gcount.setValue(10)
        self.gpat = QComboBox()
        self.gpat.addItems([tr("начать с ВЫКЛ (0101…)"), tr("начать с ВКЛ (1010…)")])
        self.gmode = QComboBox()
        self.gmode.addItems([tr("время постоянное"), tr("время растёт"), tr("время убывает")])
        self.gt0, self.gt1 = QSpinBox(), QSpinBox()
        for s, v in ((self.gt0, 1), (self.gt1, 1)):
            s.setRange(1, 99999)
            s.setValue(v)
            s.setSuffix(tr(" с"))
        gl.addWidget(W.muted(tr("шагов")), 1, 0)
        gl.addWidget(self.gcount, 1, 1)
        gl.addWidget(self.gpat, 1, 2, 1, 2)
        gl.addWidget(self.gmode, 2, 0, 1, 2)
        gl.addWidget(W.muted(tr("начало")), 2, 2)
        gl.addWidget(self.gt0, 2, 3)
        gl.addWidget(W.muted(tr("изменение")), 3, 2)
        gl.addWidget(self.gt1, 3, 3)
        b = QPushButton(tr("Построить в блоке"))
        b.clicked.connect(self.generate)
        gl.addWidget(b, 3, 0, 1, 2)
        mid.addWidget(gen)

        run = W.panel()
        rl = QGridLayout(run)
        rl.setContentsMargins(8, 6, 8, 6)
        rl.setVerticalSpacing(4)
        rl.addWidget(W.muted(tr("Повторов (0 = без конца)")), 0, 0)
        self.cycles = QSpinBox()
        self.cycles.setRange(0, 99999)
        self.cycles.setValue(1)
        rl.addWidget(self.cycles, 0, 1, 1, 2)
        rl.addWidget(W.muted(tr("После окончания")), 1, 0)
        self.ends = QComboBox()
        self.ends_codes = ["OFF", "ON", "LAST"]
        self.ends.addItems([tr("выключить"), tr("включить"), tr("как последний шаг")])
        rl.addWidget(self.ends, 1, 1, 1, 2)
        rl.addWidget(W.muted(tr("Остановить, если")), 2, 0)
        self.stop = QComboBox()
        self.stop_codes = ["NONE", ">V", "<V", ">C", "<C", ">P", "<P"]
        self.stop.addItems([tr("не останавливать"), "U >", "U <", "I >", "I <", "P >", "P <"])
        self.stop_val = QDoubleSpinBox()
        self.stop_val.setDecimals(3)
        self.stop_val.setRange(0, 200)
        rl.addWidget(self.stop, 2, 1)
        rl.addWidget(self.stop_val, 2, 2)
        self.start_btn = QPushButton(tr("▶ Загрузить и запустить"))
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self.start)
        stop_btn = QPushButton(tr("■ Остановить"))
        stop_btn.setObjectName("Danger")
        stop_btn.clicked.connect(self.stop_run)
        rl.addWidget(self.start_btn, 3, 0)
        rl.addWidget(stop_btn, 3, 1, 1, 2)
        self.state = W.muted(tr("Delayer не запущен"))
        rl.addWidget(self.state, 4, 0, 1, 3)
        mid.addWidget(run)
        mid.addStretch(1)
        lay.addLayout(mid, 3)

        right = QVBoxLayout()
        self.prev = W.XYPlot(tr("с"), "", W.GOOD, steps=True)
        self.prev.setMinimumHeight(150)
        right.addWidget(self.prev, 1)
        self.total = W.muted("")
        right.addWidget(self.total)
        right.addWidget(W.muted(tr("Delayer и таймер не работают одновременно. Напряжение и ток берутся из уставок канала."), wrap=True))
        lay.addLayout(right, 4)
        for on, s in [(True, 2), (False, 2), (True, 5), (False, 1)]:
            self.add_row(on, s)

    def add_row(self, on=None, s=None):
        if not isinstance(on, bool):
            g = self.groups()
            on, s = (not g[-1][0], g[-1][1]) if g else (True, 1)
        r = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(r)
        for c, x in enumerate((tr("ВКЛ") if on else tr("ВЫКЛ"), "%d" % s)):
            it = QTableWidgetItem(x)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        self.preview()

    def del_row(self):
        r = self.table.currentRow()
        if r < 0:
            r = self.table.rowCount() - 1
        if r >= 0:
            self.table.removeRow(r)
        self.preview()

    def clear(self):
        self.table.setRowCount(0)
        self.preview()

    def groups(self):
        out = []
        for r in range(self.table.rowCount()):
            try:
                st = self.table.item(r, 0).text().strip().upper()
                on = st in ("1", "ON", "ВКЛ", "УВІМК", "+", "ДА", "YES")
                s = max(1, int(round(float(self.table.item(r, 1).text().replace(",", ".")))))
                out.append((on, s))
            except (AttributeError, ValueError):
                pass
        return out

    def preview(self):
        g = self.groups()
        pts, t = [], 0
        for on, s in g:
            pts.append((t, 1.0 if on else 0.0))
            t += s
        if g:
            pts.append((t, 1.0 if g[-1][0] else 0.0))
        self.prev.set_points(pts)
        self.total.setText(tr("Шагов: %d, длительность цикла: %d с") % (len(g), t))

    def _confirm(self):
        return QMessageBox.question(self, APP, tr("Программа Delayer в блоке на этом канале будет заменена. Продолжить?")) \
            == QMessageBox.StandardButton.Yes

    def read_device(self):
        if not self.win.connected:
            return
        ch = self.ch.currentIndex() + 1
        sig = self.win.worker.result
        self.win.worker.post(lambda d: sig.emit("delay_prog", (ch, d.delay_read(ch))))

    def generate(self):
        if not self.win.connected or not self._confirm():
            return
        ch = self.ch.currentIndex() + 1
        n, pat = self.gcount.value(), ["01P", "10P"][self.gpat.currentIndex()]
        mode, t0, t1 = ["FIX", "INC", "DEC"][self.gmode.currentIndex()], self.gt0.value(), self.gt1.value()
        sig = self.win.worker.result
        self.win.worker.post(lambda d: sig.emit("delay_prog", (ch, d.delay_generate(ch, n, pat, mode, t0, t1))))

    def on_program(self, data):
        ch, (groups, cycles, ends, stop) = data
        self.table.setRowCount(0)
        for on, s in groups:
            self.add_row(on, s)
        self.cycles.setValue(cycles)
        e = ends[:4].rstrip()
        self.ends.setCurrentIndex(self.ends_codes.index(e) if e in self.ends_codes else 0)
        cond, _, val = stop.partition(",")
        if cond in self.stop_codes:
            self.stop.setCurrentIndex(self.stop_codes.index(cond))
        try:
            self.stop_val.setValue(float(val))
        except ValueError:
            pass
        self.state.setText(tr("Программа CH%d из блока: %d шагов") % (ch, len(groups)))

    def start(self):
        g = self.groups()
        if not g or not self._confirm():
            return
        ch = self.ch.currentIndex() + 1
        cyc, ends = self.cycles.value(), self.ends_codes[self.ends.currentIndex()]
        stop, sv = self.stop_codes[self.stop.currentIndex()], self.stop_val.value()

        def job(d):
            d.delay_upload(ch, g, cyc, ends, stop, sv)
            d.delay_run(ch, True)
        self.win.worker.post(job)
        self.state.setText(tr("Запущено на CH%d") % ch)

    def stop_run(self):
        ch = self.ch.currentIndex() + 1
        self.win.worker.post(lambda d: d.delay_run(ch, False))
        self.state.setText(tr("Остановлено"))


class SweepTab(QWidget):
    """Развёртка напряжения с измерением тока: ВАХ диодов, светодиодов, нагрузок."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.points = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        form_w = W.panel()
        form_w.setFixedWidth(430)
        f = QGridLayout(form_w)
        f.setContentsMargins(10, 8, 10, 8)
        f.setVerticalSpacing(5)
        f.addWidget(W.title(tr("Развёртка (ВАХ)")), 0, 0, 1, 4)
        self.ch = QComboBox()
        self.ch.addItems(["CH1", "CH2", "CH3"])
        self.v0, self.v1, self.vs, self.ilim = (QDoubleSpinBox() for _ in range(4))
        for s, val, dec, mx in ((self.v0, 0.0, 3, 32), (self.v1, 3.0, 3, 32), (self.vs, 0.05, 3, 10), (self.ilim, 0.02, 4, 3.2)):
            s.setDecimals(dec)
            s.setRange(0.0 if s is not self.vs else 0.001, mx)
            s.setValue(val)
        self.dwell = QSpinBox()
        self.dwell.setRange(50, 10000)
        self.dwell.setValue(300)
        self.dwell.setSuffix(tr(" мс"))
        for r, pairs in enumerate([((tr("Канал"), self.ch), (tr("Пауза на шаге"), self.dwell)),
                                   ((tr("Начало, V"), self.v0), (tr("Конец, V"), self.v1)),
                                   ((tr("Шаг, V"), self.vs), (tr("Предел тока, A"), self.ilim))], 1):
            for c, (lbl, wdg) in enumerate(pairs):
                f.addWidget(W.muted(lbl), r, c * 2)
                f.addWidget(wdg, r, c * 2 + 1)
        self.off_after = QCheckBox(tr("Выключить выход после"))
        self.off_after.setChecked(True)
        f.addWidget(self.off_after, 4, 0, 1, 4)
        self.run_btn = QPushButton(tr("▶ Запустить"))
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self.run)
        self.stop_btn = QPushButton(tr("■ Стоп"))
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.clicked.connect(lambda: self.win.worker.abort.set())
        exp = QPushButton(tr("Сохранить CSV…"))
        exp.clicked.connect(self.export)
        btns = QHBoxLayout()
        for bb in (self.run_btn, self.stop_btn, exp):
            btns.addWidget(bb)
        f.addLayout(btns, 5, 0, 1, 4)
        self.info = W.muted("", wrap=True)
        f.addWidget(self.info, 6, 0, 1, 4)
        f.addWidget(W.muted(tr("Для светодиода: предел тока 5-20 мА. Деталь подключать прямо к выходу канала, "
                               "ток ограничивает сам блок (режим CC)."), wrap=True), 7, 0, 1, 4)
        f.setRowStretch(8, 1)
        lay.addWidget(form_w)
        self.plot = W.XYPlot("V", "A", W.GOOD)
        lay.addWidget(self.plot, 1)

    def run(self):
        ch = self.ch.currentIndex() + 1
        v0, v1, step, ilim = self.v0.value(), self.v1.value(), self.vs.value(), self.ilim.value()
        if v1 > LIMITS[ch]["vmax"]:
            QMessageBox.warning(self, APP, tr("Конечное напряжение выше предела канала."))
            return
        if QMessageBox.question(self, APP, tr("Включить CH%d и пройти от %.3f до %.3f V с ограничением тока %.4f A?")
                                % (ch, v0, v1, ilim)) != QMessageBox.StandardButton.Yes:
            return
        n = int(abs(v1 - v0) / step) + 1
        sign = 1 if v1 >= v0 else -1
        dwell = self.dwell.value() / 1000.0
        off = self.off_after.isChecked()
        self.points = []
        self.plot.set_points([])
        w = self.win.worker
        w.abort.clear()
        self.run_btn.setEnabled(False)

        def job(d):
            d.set_current(ch, ilim)
            d.set_voltage(ch, v0)
            d.output(ch, True)
            time.sleep(dwell)
            msg = tr("Готово")
            for k in range(n):
                if w.abort.is_set():
                    msg = tr("Остановлено")
                    break
                v = v0 + sign * step * k
                d.set_voltage(ch, v)
                time.sleep(dwell)
                mv, mi, _ = d.measure(ch)
                w.sweep_point.emit(v, mv, mi)
            if off:
                d.output(ch, False)
            w.sweep_done.emit(msg)
        w.post(job)
        self.info.setText(tr("Идёт развёртка…"))

    def on_point(self, vset, v, i):
        self.points.append((vset, v, i))
        self.plot.set_points([(p[1], p[2]) for p in self.points])
        self.info.setText(tr("Точек: %d   U = %.3f V   I = %.5f A") % (len(self.points), v, i))

    def on_done(self, msg):
        self.run_btn.setEnabled(True)
        self.info.setText("%s. %s" % (msg, tr("Точек: %d") % len(self.points)))

    def export(self):
        if not self.points:
            return
        os.makedirs(LOGDIR, exist_ok=True)
        fn, _ = QFileDialog.getSaveFileName(self, tr("Сохранить ВАХ"), os.path.join(LOGDIR, time.strftime("vah-%Y%m%d-%H%M%S.csv")), "CSV (*.csv)")
        if not fn:
            return
        with open(fn, "w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh, delimiter=";")
            wr.writerow(["U_set_V", "U_meas_V", "I_A"])
            for row in self.points:
                wr.writerow(["%.4f" % x for x in row])


class ConsoleTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(W.mono(10))
        lay.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.cmd = QLineEdit()
        self.cmd.setFont(W.mono(11))
        self.cmd.setPlaceholderText(tr("Команда SCPI, например :MEAS:ALL? CH1  (запрос - со знаком ?)"))
        self.cmd.returnPressed.connect(self.send)
        row.addWidget(self.cmd, 1)
        b = QPushButton(tr("Отправить"))
        b.clicked.connect(self.send)
        row.addWidget(b)
        lay.addLayout(row)
        quick = QHBoxLayout()
        for c in ["*IDN?", "*OPT?", ":SYST:ERR?", ":SYST:VERS?", ":APPL? CH1", ":INST?"]:
            q = QPushButton(c)
            q.setObjectName("Small")
            q.clicked.connect(lambda _x, c=c: (self.cmd.setText(c), self.send()))
            quick.addWidget(q)
        quick.addStretch(1)
        lay.addLayout(quick)
        lay.addWidget(W.muted(tr("Справочник команд - «DP800 Programming Guide» от RIGOL.")))
        self.history = []

    def send(self):
        c = self.cmd.text().strip()
        if not c:
            return
        self.cmd.clear()
        self.history.append(c)
        sig = self.win.worker.console

        def job(d):
            if "?" in c:
                try:
                    sig.emit("> %s\n< %s" % (c, d.query(c)))
                except LinkError as e:
                    err = ""
                    try:
                        err = d.query(":SYST:ERR?")
                    except LinkError:
                        pass
                    sig.emit("> %s\n! %s %s" % (c, e, err))
            else:
                d.write(c)
                sig.emit("> %s" % c)
        self.win.worker.post(job)

    def append(self, text):
        self.log.appendPlainText(text)


class SettingsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        post = win.worker.post
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        dev = W.panel()
        f = QFormLayout(dev)
        f.addRow(W.title(tr("Блок питания")))
        self.beep = QCheckBox(tr("Звук кнопок"))
        self.beep.clicked.connect(lambda on: post(lambda d: d.set_beep(on)))
        self.otp = QCheckBox(tr("Защита от перегрева (OTP)"))
        self.otp.clicked.connect(lambda on: post(lambda d: d.set_otp(on)))
        self.sync = QCheckBox(tr("Синхронное вкл/выкл всех каналов (On/Off Sync)"))
        self.sync.clicked.connect(lambda on: post(lambda d: d.set_onoffsync(on)))
        self.lock = QCheckBox(tr("Заблокировать кнопки на панели блока"))
        self.lock.clicked.connect(lambda on: post(lambda d: d.set_lock(on)))
        for wdg in (self.beep, self.otp, self.sync, self.lock):
            f.addRow(wdg)
        self.trackm = QComboBox()
        self.trackm.addItems([tr("синхронно (SYNC)"), tr("независимо (INDE)")])
        self.trackm.activated.connect(lambda i: post(lambda d: d.set_trackmode(i == 0)))
        f.addRow(tr("Режим слежения"), self.trackm)
        self.disp = QComboBox()
        self.disp_modes = ["NORM", "WAVE", "DIAL", "CLAS"]
        self.disp.addItems([tr("цифры"), tr("графики"), tr("стрелки"), tr("классический")])
        self.disp.activated.connect(lambda i: post(lambda d: d.set_display(self.disp_modes[i])))
        f.addRow(tr("Экран блока"), self.disp)
        self.bright = QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(1, 100)
        self.bright.sliderReleased.connect(lambda: post(lambda d, v=self.bright.value(): d.set_brightness(v)))
        f.addRow(tr("Яркость"), self.bright)
        b = QPushButton(tr("Пискнуть"))
        b.clicked.connect(lambda: post(lambda d: d.beep()))
        f.addRow(b)
        mem = QHBoxLayout()
        self.slot = QSpinBox()
        self.slot.setRange(1, 10)
        mem.addWidget(self.slot)
        s = QPushButton(tr("Сохранить"))
        s.clicked.connect(lambda: post(lambda d, n=self.slot.value(): d.save_state(n)))
        r = QPushButton(tr("Загрузить"))
        r.clicked.connect(self._recall)
        mem.addWidget(s)
        mem.addWidget(r)
        f.addRow(tr("Ячейка памяти блока"), mem)
        self.info = W.muted("", wrap=True)
        self.info.setFont(W.mono(9))
        f.addRow(self.info)
        lay.addWidget(dev, 1)

        app = W.panel()
        g = QFormLayout(app)
        g.addRow(W.title(tr("Программа")))
        self.lang = QComboBox()
        self.lang.addItems(["Русский", "Українська", "English"])
        self.lang.setCurrentIndex({"ru": 0, "uk": 1, "en": 2}.get(dp_i18n.LANG, 0))
        self.lang.activated.connect(self._lang)
        g.addRow(tr("Язык"), self.lang)
        self.rate = QComboBox()
        self.rates = [(0.15, tr("быстро (≈6 раз/с)")), (0.25, tr("обычно (4 раза/с)")), (0.5, tr("2 раза/с")), (1.0, tr("1 раз/с"))]
        self.rate.addItems([t for _, t in self.rates])
        self.rate.setCurrentIndex(1)
        self.rate.activated.connect(lambda i: setattr(self.win.worker, "period", self.rates[i][0]))
        g.addRow(tr("Опрос блока"), self.rate)
        g.addRow(W.muted(tr("Горячие клавиши: F12 - выключить все выходы, F11 - табло (в табло F11 - на весь экран, Esc - выйти). "
                            "Колесо мыши над числом меняет значение, с Ctrl - в 10 раз быстрее."), wrap=True))
        g.addRow(W.muted("%s %s · RIGOL DP832 / DP832A" % (APP, VERSION)))
        beer = QLabel('<a href="%s" style="color:%s;">%s</a>' % (DONATE_URL, W.WARN, tr("Понравилась программа? Угостите автора пивом 🍺")))
        beer.setOpenExternalLinks(True)
        g.addRow(beer)
        g.addRow(W.muted("github.com/AvavaLab/DP832-Control"))
        g.addRow(W.muted(tr("Разработано Avava с помощью ИИ")))
        lay.addWidget(app, 1)

    def _recall(self):
        n = self.slot.value()
        if QMessageBox.question(self, APP, tr("Загрузить настройки из ячейки %d? Установки каналов заменятся.") % n) \
                == QMessageBox.StandardButton.Yes:
            self.win.worker.post(lambda d: d.recall_state(n))

    def _lang(self, i):
        s = dp_i18n.load_settings()
        s["lang"] = ["ru", "uk", "en"][i]
        dp_i18n.save_settings(s)
        QMessageBox.information(self, APP, "Язык сменится после перезапуска программы.\nМова зміниться після перезапуску програми.\nThe language will change after restarting the app.")

    def show_system(self, s):
        self.beep.setChecked(s.get("beep", False))
        self.otp.setChecked(s.get("otp", False))
        self.sync.setChecked(s.get("onoffsync", False))
        self.lock.setChecked(s.get("lock", False))
        self.trackm.setCurrentIndex(0 if s.get("trackmode", "SYNC").startswith("SYNC") else 1)
        mode = s.get("display", "NORM")[:4]
        if mode in self.disp_modes:
            self.disp.setCurrentIndex(self.disp_modes.index(mode))
        self.bright.setValue(int(s.get("bright", 50)))


# =============================================================================
# главное окно
# =============================================================================
class CardRow(QWidget):
    """Ряд карточек каналов: карточку можно перетащить за название на место другой."""
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().text().startswith("dp832-ch:"):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        ch = int(e.mimeData().text().split(":")[1])
        x = e.position().x()
        target = None
        for c in self.main.cards.values():
            if c.geometry().left() <= x <= c.geometry().right():
                target = c.ch
        if target is not None:
            self.main.move_card(ch, target)
        e.acceptProposedAction()


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s · %s" % (APP, tr("блок питания RIGOL DP832")))
        self.settings_store = dp_i18n.load_settings()
        self.worker = Worker()
        self.energy = {ch: [0.0, 0.0] for ch in CHANNELS}
        self.last_t = None
        self.csv_file = None
        self.csv_writer = None
        self.connected = False

        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(8, 6, 8, 4)
        v.setSpacing(6)
        v.addLayout(self._build_bar())

        split = QSplitter(Qt.Orientation.Vertical)
        cards_w = CardRow(self)
        self.cards_layout = cl = QHBoxLayout(cards_w)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        self.cards = {}
        self.big_windows = []
        for ch in CHANNELS:
            c = W.ChannelCard(ch, self.worker.post)
            c.reset_e.clicked.connect(lambda _x, ch=ch: self._reset_energy(ch))
            c.detach.connect(self.open_channel_window)
            self.cards[ch] = c
        order = [ch for ch in self.settings_store.get("order", CHANNELS) if ch in CHANNELS]
        for ch in order + [ch for ch in CHANNELS if ch not in order]:
            cl.addWidget(self.cards[ch], 1)
        split.addWidget(cards_w)

        self.tabs = QTabWidget()
        self.graph = GraphTab(self)
        self.timer = TimerTab(self)
        self.delay = DelayTab(self)
        self.sweep = SweepTab(self)
        self.console = ConsoleTab(self)
        self.sett = SettingsTab(self)
        for wdg, name in [(self.graph, tr("График")), (self.timer, tr("Таймер (программа)")),
                          (self.delay, tr("Delayer (вкл/выкл)")),
                          (self.sweep, tr("ВАХ / развёртка")), (self.console, tr("Консоль SCPI")),
                          (self.sett, tr("Настройки"))]:
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(wdg)
            sc.setMinimumHeight(200)
            self.tabs.addTab(sc, name)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        v.addWidget(split, 1)
        self.statusBar().showMessage(tr("Не подключено"))

        w = self.worker
        w.connected.connect(self.on_connected)
        w.disconnected.connect(self.on_disconnected)
        w.status.connect(self.on_status)
        w.settings.connect(self.on_settings)
        w.system.connect(self.sett.show_system)
        w.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        w.console.connect(self.console.append)
        w.sweep_point.connect(self.sweep.on_point)
        w.sweep_done.connect(self.sweep.on_done)
        w.timer_state.connect(self.timer.on_timer_state)
        w.result.connect(self.on_result)
        w.start()
        self.scan_done_sig = None
        QShortcut(QKeySequence("F12"), self, activated=self.all_off)
        QShortcut(QKeySequence("F11"), self, activated=self.open_board)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.graph.refresh)
        self.refresh_timer.start(500)
        self._kind_changed(self.kind.currentIndex())
        self._fit_combos()

    def _fit_combos(self):
        """Выпадающие списки шириной по самому длинному пункту (на macOS стиль иначе их обрезает)."""
        for cb in self.findChildren(QComboBox):
            if cb.isEditable():
                continue
            fm = cb.fontMetrics()
            w = max([fm.horizontalAdvance(cb.itemText(i)) for i in range(cb.count())] + [30])
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            cb.setMinimumWidth(w + 44)
            cb.view().setMinimumWidth(w + 36)

    # --- верхняя панель
    def _build_bar(self):
        bar = QHBoxLayout()
        logo = QLabel("DP832")
        logo.setFont(W.sans(14, True))
        logo.setStyleSheet("color:%s;" % W.ACCENT)
        bar.addWidget(logo)
        self.kind = QComboBox()
        self.kind.addItems([tr("Сеть (LAN)"), "USB", tr("Демо (без блока)")])
        self.kind.setCurrentIndex({"lan": 0, "usb": 1, "demo": 2}.get(self.settings_store.get("kind", "lan"), 0))
        self.kind.currentIndexChanged.connect(self._kind_changed)
        bar.addWidget(self.kind)
        self.addr = QComboBox()
        self.addr.setEditable(True)
        self.addr.setMinimumWidth(260)
        self.addr.lineEdit().setPlaceholderText(tr("IP-адрес блока, например 192.168.1.50"))
        bar.addWidget(self.addr)
        self.find_btn = QPushButton(tr("Найти"))
        self.find_btn.clicked.connect(self.scan)
        bar.addWidget(self.find_btn)
        self.conn_btn = QPushButton(tr("Подключить"))
        self.conn_btn.setObjectName("Primary")
        self.conn_btn.clicked.connect(self.toggle_connect)
        bar.addWidget(self.conn_btn)
        self.dev_lbl = W.muted("")
        self.dev_lbl.setFont(W.mono(9))
        self.dev_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.dev_lbl, 1)
        board = QPushButton(tr("Табло (F11)"))
        board.setToolTip(tr("Крупные цифры всех каналов в отдельном окне, на весь экран"))
        board.clicked.connect(self.open_board)
        bar.addWidget(board)
        off = QPushButton(tr("ВЫКЛЮЧИТЬ ВСЕ ВЫХОДЫ  (F12)"))
        off.setObjectName("Danger")
        off.clicked.connect(self.all_off)
        bar.addWidget(off)
        return bar

    def _kind_changed(self, i):
        self.addr.clear()
        self.addr.setEnabled(i != 2)
        self.find_btn.setEnabled(i != 2)
        if i == 0:
            self.addr.lineEdit().setPlaceholderText(tr("IP-адрес блока, например 192.168.1.50"))
            if self.settings_store.get("lan"):
                self.addr.addItem(self.settings_store["lan"])
        elif i == 1:
            self.addr.lineEdit().setPlaceholderText(tr("нажмите «Найти»"))
            if self.settings_store.get("usb"):
                self.addr.addItem(self.settings_store["usb"])

    def scan(self):
        kind = self.kind.currentIndex()
        self.find_btn.setEnabled(False)
        self.conn_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Ищу блок…"))

        def work():
            if kind == 0:
                res = dp_link.scan_lan(progress=lambda d, t: None)
            else:
                res = dp_link.scan_usb()
            self.worker.message.emit("__scan__" + repr(res))
        threading.Thread(target=work, daemon=True).start()
        if not getattr(self, "_scan_hooked", False):
            self.worker.message.connect(self._scan_result)
            self._scan_hooked = True

    def _scan_result(self, msg):
        if not msg.startswith("__scan__"):
            return
        import ast
        res = ast.literal_eval(msg[8:])
        self.find_btn.setEnabled(True)
        self.conn_btn.setEnabled(True)
        rig = [(a, idn) for a, idn in res if "RIGOL" in idn.upper() or "DP8" in idn.upper()] or res
        self.addr.clear()
        for a, idn in rig:
            self.addr.addItem(a)
        if len(rig) == 1 and not self.connected:
            self.toggle_connect()
        if rig:
            self.statusBar().showMessage(tr("Найдено: ") + "; ".join("%s - %s" % (a, idn.split(",")[1] if "," in idn else idn)
                                                                    for a, idn in rig), 15000)
        elif self.kind.currentIndex() == 1:
            self.statusBar().showMessage(tr("Блок на USB не найден. Проверьте кабель и что блок включён."), 15000)
        else:
            self.statusBar().showMessage(tr("Блок не найден. Проверьте, что LAN включён в Utility → I/O блока, "
                                            "или введите IP вручную."), 15000)

    def toggle_connect(self):
        if self.connected:
            self.worker.disconnect_dev()
            return
        kind = ["lan", "usb", "demo"][self.kind.currentIndex()]
        addr = self.addr.currentText().strip()
        if kind != "demo" and not addr:
            self.statusBar().showMessage(tr("Укажите адрес или нажмите «Найти»"), 8000)
            return
        self.conn_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Подключаюсь…"))
        self.worker.connect_to(kind, addr)
        self.settings_store["kind"] = kind
        if kind in ("lan", "usb"):
            self.settings_store[kind] = addr
        dp_i18n.save_settings(self.settings_store)

    def on_connected(self, info):
        self.connected = True
        self.conn_btn.setEnabled(True)
        self.conn_btn.setText(tr("Отключить"))
        opts = info.get("options", "")
        self.dev_lbl.setText(("%s · %s · " + tr("ПО") + " %s · %s") % (info["model"], info["serial"], info["firmware"], info["address"]))
        self.sett.info.setText("%s\n%s: %s" % (info["idn"], tr("Опции"), opts or "—"))
        for c in list(self.cards.values()) + self.big_windows:
            c.set_enabled(True)
        self.statusBar().showMessage(tr("Подключено: ") + info["idn"], 10000)
        self.last_t = None

    def on_disconnected(self, reason):
        self.connected = False
        self.conn_btn.setEnabled(True)
        self.conn_btn.setText(tr("Подключить"))
        self.dev_lbl.setText("")
        for c in list(self.cards.values()) + self.big_windows:
            c.set_enabled(False)
        self.statusBar().showMessage(reason or tr("Отключено"))

    def on_status(self, t, st):
        if self.last_t is not None:
            dt = min(5.0, t - self.last_t)
            for ch in CHANNELS:
                if st[ch]["on"]:
                    self.energy[ch][0] += st[ch]["i"] * dt / 3.6
                    self.energy[ch][1] += st[ch]["p"] * dt / 3.6
        self.last_t = t
        for ch in CHANNELS:
            self.cards[ch].show_status(st[ch])
            self.cards[ch].show_energy(*self.energy[ch])
        for bw in self.big_windows:
            bw.show_status(st)
        smp = (t, {ch: (st[ch]["v"], st[ch]["i"], st[ch]["p"]) for ch in CHANNELS})
        self.graph.plot.samples.append(smp)
        if len(self.graph.plot.samples) > 400000:
            del self.graph.plot.samples[:50000]
        if self.csv_writer:
            row = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)]
            for ch in CHANNELS:
                row += ["%.4f" % st[ch]["v"], "%.4f" % st[ch]["i"], "%.4f" % st[ch]["p"], "1" if st[ch]["on"] else "0",
                        st[ch].get("mode", "")]
            self.csv_writer.writerow(row)

    def on_result(self, tag, data):
        if tag == "timer_prog":
            self.timer.on_program(data)
        elif tag == "delay_prog":
            self.delay.on_program(data)

    def on_settings(self, s):
        for ch in CHANNELS:
            self.cards[ch].show_settings(s[ch])

    # --- крупные окна
    def _add_big(self, bw):
        bw.set_enabled(self.connected)
        bw.closed.connect(lambda w: w in self.big_windows and self.big_windows.remove(w))
        self.big_windows.append(bw)

    def open_board(self):
        for bw in self.big_windows:
            if len(bw.readouts) == len(CHANNELS):
                bw.raise_(); bw.activateWindow()
                return
        bw = W.BigWindow(self.channel_order(), self.worker.post, self.all_off,
                         title="%s · %s" % (APP, tr("Табло")))
        self._add_big(bw)
        bw.resize(1200, 600)
        bw.showFullScreen()

    def open_channel_window(self, ch):
        bw = W.BigWindow([ch], self.worker.post, self.all_off, on_top=True, title="DP832 · CH%d" % ch)
        self._add_big(bw)
        bw.resize(420, 300)
        bw.show()

    def channel_order(self):
        lay = self.cards_layout
        return [lay.itemAt(i).widget().ch for i in range(lay.count())]

    def move_card(self, ch, target_ch):
        """Поменять местами два канала в ряду и запомнить порядок."""
        if ch == target_ch:
            return
        order = self.channel_order()
        i, j = order.index(ch), order.index(target_ch)
        order[i], order[j] = order[j], order[i]
        lay = self.cards_layout
        for c in order:
            lay.removeWidget(self.cards[c])
        for c in order:
            lay.addWidget(self.cards[c], 1)
        self.settings_store["order"] = order
        dp_i18n.save_settings(self.settings_store)

    def _reset_energy(self, ch):
        self.energy[ch] = [0.0, 0.0]
        self.cards[ch].show_energy(0, 0)

    def all_off(self):
        self.worker.post(lambda d: d.all_off())
        self.statusBar().showMessage(tr("Все выходы выключены"), 5000)

    def toggle_csv(self, on):
        if on:
            os.makedirs(LOGDIR, exist_ok=True)
            fn = os.path.join(LOGDIR, time.strftime("dp832-%Y%m%d-%H%M%S.csv"))
            self.csv_file = open(fn, "w", newline="", encoding="utf-8")
            self.csv_writer = csv.writer(self.csv_file, delimiter=";")
            head = ["time"]
            for ch in CHANNELS:
                head += ["CH%d_V" % ch, "CH%d_A" % ch, "CH%d_W" % ch, "CH%d_on" % ch, "CH%d_mode" % ch]
            self.csv_writer.writerow(head)
            self.statusBar().showMessage(tr("Пишу журнал: ") + fn, 10000)
        else:
            if self.csv_file:
                self.csv_file.close()
                self.statusBar().showMessage(tr("Журнал сохранён: ") + self.csv_file.name, 10000)
            self.csv_file = self.csv_writer = None

    def closeEvent(self, e):
        for bw in list(self.big_windows):
            bw.close()
        self.toggle_csv(False)
        self.worker.stop()
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    icon = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "dp832.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    W.setup_fonts()
    app.setStyleSheet(W.stylesheet())
    m = Main()
    m.resize(1400, 860)
    if "--demo" in sys.argv:
        m.kind.setCurrentIndex(2)
        m.toggle_connect()
    m.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
