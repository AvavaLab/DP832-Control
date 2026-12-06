# DP832 Control — https://github.com/AvavaLab/DP832-Control
# Copyright (C) 2026 Avava (AvavaLab)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Симулятор DP832A для демо-режима и тестов: понимает команды, которые шлёт dp_link.DP832.

На каждом канале «висит» нагрузка-резистор (CH1 12 Ом, CH2 47 Ом, CH3 8 Ом), так что видно и CV, и CC.
"""
import math
import random
import re
import time

from dp_link import LIMITS


class Chan:
    def __init__(self, ch, load):
        self.ch = ch
        self.v = 0.0
        self.i = 3.0
        self.on = False
        self.ovp, self.ocp = LIMITS[ch]["ovpmax"], LIMITS[ch]["ocpmax"]
        self.ovp_on = self.ocp_on = False
        self.ovp_trip = self.ocp_trip = False
        self.load = load
        self.timer = []
        self.timer_on = False
        self.timer_t0 = 0.0
        self.cycles = 1
        self.ends = "OFF"

    def effective(self):
        if self.timer_on and self.timer:
            total = sum(s for _, _, s in self.timer)
            el = time.time() - self.timer_t0
            if self.cycles and el >= total * self.cycles:
                self.timer_on = False
                if self.ends == "OFF":
                    self.on = False
                else:
                    self.v, self.i = self.timer[-1][0], self.timer[-1][1]
            else:
                el = el % total
                for v, i, s in self.timer:
                    if el < s:
                        return v, i
                    el -= s
        return self.v, self.i

    def state(self):
        if not self.on:
            return 0.0, 0.0, "CV"
        vs, isel = self.effective()
        r = self.load * (1 + 0.15 * math.sin(time.time() / 7.0 + self.ch))
        i = vs / r
        mode = "CV"
        v = vs
        if i > isel:
            i = isel
            v = i * r
            mode = "CC"
        v += random.gauss(0, 0.0004)
        i = max(0.0, i + random.gauss(0, 0.00015))
        if self.ovp_on and v > self.ovp:
            self.ovp_trip, self.on = True, False
        if self.ocp_on and i > self.ocp:
            self.ocp_trip, self.on = True, False
        return max(0.0, v), i, mode


class SimDP832:
    def __init__(self):
        self.ch = {1: Chan(1, 12.0), 2: Chan(2, 47.0), 3: Chan(3, 8.0)}
        self.sel = 1
        self.sys = dict(BEEP="ON", OTP="ON", ONOFFS="OFF", TRACKM="SYNC", BRIG="50", MODE="NORM", LOCK="OFF")
        self.track = False
        self.mem = {}
        self.errs = []
        self.temp = {"SEL": "SINE", "OBJ": "V,1", "MAXV": "1", "MINV": "0", "POINT": "10", "INTE": "1"}

    def _construct(self, k):
        import math
        kind = self.temp.get("SEL", "SINE")
        obj, fixed = self.temp.get("OBJ", "V,1").split(",")
        hi, lo = float(self.temp.get("MAXV", 1)), float(self.temp.get("MINV", 0))
        if kind == "SQUARE":
            per, wid = int(self.temp.get("PER", 10)), int(self.temp.get("WIDT", 5))
            vals = [(hi, wid), (lo, per - wid)]
        else:
            n, dt = int(self.temp.get("POINT", 10)), int(self.temp.get("INTE", 1))
            vals = []
            for j in range(n):
                x = j / max(1, n - 1)
                y = {"SINE": 0.5 + 0.5 * math.sin(2 * math.pi * j / n), "RAMP": 2 * x if x < .5 else 2 - 2 * x,
                     "UP": x, "DN": 1 - x, "UPDN": 2 * x if x < .5 else 2 - 2 * x,
                     "RISE": 1 - math.exp(-4 * x), "FALL": math.exp(-4 * x)}.get(kind, x)
                vals.append((lo + (hi - lo) * y, dt))
        f = float(fixed)
        k.timer = [((v, f, t) if obj == "V" else (f, v, t)) for v, t in vals]

    def _delay(self, k, u):
        if not hasattr(k, "dl"):
            k.dl = dict(groups=[(False, 1)], cycles=1, ends="OFF", stop="NONE", on=False)
        d = k.dl
        if u == ":DELAY:GROUP?":
            return str(len(d["groups"]))
        if u.startswith(":DELAY:GROUP "):
            n = int(u.split()[-1])
            d["groups"] = [(j % 2 == 1, 1) for j in range(n)]
            return None
        if u.startswith(":DELAY:STAT:GEN "):
            p = u.split()[-1]
            d["groups"] = [((j % 2 == 1) if p == "01P" else (j % 2 == 0), t) for j, (_, t) in enumerate(d["groups"])]
            return None
        if u.startswith(":DELAY:TIME:GEN "):
            mode, t0, t1 = (u.split(" ", 1)[1].split(",") + ["1", "1"])[:3]
            t0, t1 = int(t0), int(t1)
            d["groups"] = [(on, t0 if mode == "FIX" else max(1, t0 + (t1 if mode == "INC" else -t1) * j))
                           for j, (on, _) in enumerate(d["groups"])]
            return None
        if u.startswith(":DELAY:PARA? "):
            a, n = (int(x) for x in u.split(" ", 1)[1].split(","))
            data = "".join("%d,%s,%d;" % (j, "ON" if on else "OFF", t) for j, (on, t) in enumerate(d["groups"]) if a <= j < a + n) + ";"
            return "#9%09d%s" % (len(data), data)
        if u.startswith(":DELAY:PARA "):
            n, st, t = u.split(" ", 1)[1].split(",")
            d["groups"][int(n)] = (st == "ON", int(t))
            return None
        if u == ":DELAY:CYCLE?":
            return "I" if d["cycles"] == 0 else "N,%d" % d["cycles"]
        if u.startswith(":DELAY:CYCLE"):
            d["cycles"] = 0 if u.endswith("I") else int(u.split(",")[-1])
            return None
        if u == ":DELAY:ENDS?":
            return d["ends"]
        if u.startswith(":DELAY:ENDS"):
            d["ends"] = u.split()[-1]
            return None
        if u == ":DELAY:STOP?":
            return d["stop"]
        if u.startswith(":DELAY:STOP"):
            d["stop"] = u.split(" ", 1)[1]
            return None
        if u == ":DELAY?":
            return "ON" if d["on"] else "OFF"
        if u.startswith(":DELAY "):
            d["on"] = u.endswith("ON")
            return None
        return None

    @staticmethod
    def _chn(s, default):
        m = re.search(r"CH([123])", s.upper())
        return int(m.group(1)) if m else default

    def handle(self, cmd):
        c = cmd.strip()
        u = c.upper()
        if u == "*IDN?":
            return "RIGOL TECHNOLOGIES,DP832A,DP8C000000000,00.01.16"
        if u == "*OPT?":
            return "DP8-ACCURACY,DP8-LAN,DP8-RS232,DP8-ANALYZER"
        if u.startswith(":MEAS:ALL?"):
            v, i, _ = self.ch[self._chn(u, self.sel)].state()
            return "%.4f,%.4f,%.4f" % (v, i, v * i)
        if u.startswith(":OUTP:MODE?") or u.startswith(":OUTP:CVCC?"):
            return self.ch[self._chn(u, self.sel)].state()[2] if self.ch[self._chn(u, self.sel)].on else "CV"
        m = re.match(r":SOUR([123]):(VOLT|CURR)(\?)?\s*([\d.]+)?", u)
        if m:
            k = self.ch[int(m.group(1))]
            attr = "v" if m.group(2) == "VOLT" else "i"
            if m.group(3):
                return "%.4f" % getattr(k, attr)
            setattr(k, attr, float(m.group(4)))
            if self.track and k.ch in (1, 2) and attr == "v":
                self.ch[3 - k.ch].v = k.v
            return None
        m = re.match(r":OUTP:(OVP|OCP):VAL(\?)?\s*CH([123])(?:,([\d.]+))?", u)
        if m:
            k = self.ch[int(m.group(3))]
            attr = m.group(1).lower()
            if m.group(2):
                return "%.4f" % getattr(k, attr)
            setattr(k, attr, float(m.group(4)))
            return None
        m = re.match(r":OUTP:(OVP|OCP):QUES\?\s*CH([123])", u)
        if m:
            return "YES" if getattr(self.ch[int(m.group(2))], m.group(1).lower() + "_trip") else "NO"
        m = re.match(r":OUTP:(OVP|OCP):CLEAR\s*CH([123])", u)
        if m:
            setattr(self.ch[int(m.group(2))], m.group(1).lower() + "_trip", False)
            return None
        m = re.match(r":OUTP:(OVP|OCP)(\?)?\s*CH([123])(?:,(ON|OFF))?$", u)
        if m:
            k = self.ch[int(m.group(3))]
            attr = m.group(1).lower() + "_on"
            if m.group(2):
                return "ON" if getattr(k, attr) else "OFF"
            setattr(k, attr, m.group(4) == "ON")
            return None
        m = re.match(r":OUTP:TRAC(\?)?\s*CH([123])(?:,(ON|OFF))?", u)
        if m:
            if m.group(1):
                return ("ON" if self.track else "OFF") if m.group(2) != "3" else "NONE"
            self.track = m.group(3) == "ON"
            return None
        m = re.match(r":OUTP(\?)?\s*CH([123])(?:,(ON|OFF))?$", u)
        if m:
            k = self.ch[int(m.group(2))]
            if m.group(1):
                return "ON" if k.on else "OFF"
            if m.group(3) == "ON" and (k.ovp_trip or k.ocp_trip):
                return None
            k.on = m.group(3) == "ON"
            return None
        m = re.match(r":INST\s+CH([123])", u)
        if m:
            self.sel = int(m.group(1))
            return None
        k = self.ch[self.sel]
        if u == ":TIME:GROUP?":
            return str(len(k.timer))
        if u.startswith(":TIME:GROUP"):
            k.timer = [(0, 0, 1)] * int(u.split()[-1])
            return None
        if u.startswith(":TIME:PARA? "):
            a, n = (int(x) for x in u.split(" ", 1)[1].split(","))
            data = "".join("%d,%.3f,%.4f,%d;" % (j, v, i, t) for j, (v, i, t) in enumerate(k.timer) if a <= j < a + n) + ";"
            return "#9%09d%s" % (len(data), data)
        if u.startswith(":TIME:PARA "):
            n, v, i, s = u.split(" ", 1)[1].split(",")
            k.timer[int(n)] = (float(v), float(i), float(s))
            return None
        if u == ":TIME:CYCLE?":
            return "I" if k.cycles == 0 else "N,%d" % k.cycles
        if u.startswith(":TIME:CYCLE"):
            k.cycles = 0 if u.endswith("I") else int(u.split(",")[-1])
            return None
        if u == ":TIME:ENDS?":
            return k.ends
        if u.startswith(":TIME:ENDS"):
            k.ends = u.split()[-1]
            return None
        if u.startswith(":TIME:TEMP:"):
            key, _, val = u[len(":TIME:TEMP:"):].partition(" ")
            self.temp[key] = val
            if key == "CONST":
                self._construct(k)
            return None
        if u.startswith(":DELAY"):
            return self._delay(k, u)
        if u == ":TIME?":
            k.effective()
            return "ON" if k.timer_on else "OFF"
        if u.startswith(":TIME "):
            k.timer_on = u.endswith("ON")
            k.timer_t0 = time.time()
            return None
        m = re.match(r":SYST:(BEEP|OTP|ONOFFS|TRACKM|BRIG|LOCK)(\?)?\s*(\S+)?", u)
        if m and not u.startswith(":SYST:BEEP:IMM"):
            if m.group(2):
                return self.sys[m.group(1)]
            self.sys[m.group(1)] = m.group(3)
            return None
        m = re.match(r":DISP:MODE(\?)?\s*(\S+)?", u)
        if m:
            if m.group(1):
                return self.sys["MODE"]
            self.sys["MODE"] = m.group(2)
            return None
        m = re.match(r"\*(SAV|RCL)\s+(\d+)", u)
        if m:
            slot = int(m.group(2))
            if m.group(1) == "SAV":
                self.mem[slot] = {n: (c.v, c.i) for n, c in self.ch.items()}
            elif slot in self.mem:
                for n, (v, i) in self.mem[slot].items():
                    self.ch[n].v, self.ch[n].i = v, i
            return None
        if u == ":SYST:ERR?":
            return self.errs.pop(0) if self.errs else '0,"No error"'
        if u.endswith("?"):
            self.errs.append('-113,"Undefined header"')
            return "0"
        return None
