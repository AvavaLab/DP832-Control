# DP832 Control — https://github.com/AvavaLab/DP832-Control
# Copyright (C) 2026 Avava (AvavaLab)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Связь с блоком питания RIGOL DP832 / DP832A (серия DP800) по SCPI.

Транспорты:
  * сеть (LAN) - прямой TCP-сокет на порт 5555 (драйвер VISA не нужен);
  * USB - через pyvisa и установленный NI-VISA (USB0::0x1AB1::...::INSTR);
  * демо - встроенный симулятор блока (dp_sim.py), чтобы проверить программу без прибора.

Класс DP832 даёт понятные методы (measure, set_voltage, output, ovp, ...) поверх команд
из «DP800 Programming Guide». Все методы вызываются только из одного потока (рабочего).
"""
import ipaddress
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

CHANNELS = (1, 2, 3)
LAN_PORT = 5555

# Пределы DP832/DP832A (по справочнику: CH1/CH2 0..32 В, CH3 0..5,3 В, ток 0..3,2 А)
LIMITS = {
    1: dict(vmax=32.0, imax=3.2, ovpmax=33.0, ocpmax=3.3, rated="30V/3A"),
    2: dict(vmax=32.0, imax=3.2, ovpmax=33.0, ocpmax=3.3, rated="30V/3A"),
    3: dict(vmax=5.3, imax=3.2, ovpmax=5.5, ocpmax=3.3, rated="5V/3A"),
}


class LinkError(Exception):
    pass


# --- транспорты ---------------------------------------------------------------
class SocketTransport:
    name = "LAN"

    def __init__(self, host, port=LAN_PORT, timeout=2.0):
        self.host, self.port = host, port
        self.address = "%s:%d" % (host, port)
        try:
            self.sock = socket.create_connection((host, port), timeout=timeout)
        except OSError as e:
            raise LinkError("Нет связи с %s: %s" % (self.address, e))
        self.sock.settimeout(timeout)
        self.buf = b""

    def write(self, cmd):
        try:
            self.sock.sendall((cmd + "\n").encode("ascii"))
        except OSError as e:
            raise LinkError("Связь прервана: %s" % e)

    def read(self):
        while b"\n" not in self.buf:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                raise LinkError("Блок не ответил (таймаут)")
            except OSError as e:
                raise LinkError("Связь прервана: %s" % e)
            if not chunk:
                raise LinkError("Блок закрыл соединение")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode("ascii", "replace").strip()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class VisaTransport:
    name = "USB"

    def __init__(self, resource, timeout=2.0):
        try:
            import pyvisa
        except ImportError:
            raise LinkError("Для USB нужен модуль pyvisa (ставится автоматически при запуске)")
        try:
            self.rm = pyvisa.ResourceManager()
            self.ins = self.rm.open_resource(resource, timeout=int(timeout * 1000))
        except Exception as e:
            raise LinkError("Не удалось открыть %s: %s" % (resource, e))
        self.ins.read_termination = "\n"
        self.ins.write_termination = "\n"
        self.address = resource

    def write(self, cmd):
        try:
            self.ins.write(cmd)
        except Exception as e:
            raise LinkError("Ошибка USB: %s" % e)

    def read(self):
        try:
            return self.ins.read().strip()
        except Exception as e:
            raise LinkError("Ошибка USB: %s" % e)

    def close(self):
        try:
            self.ins.close()
        except Exception:
            pass


class SimTransport:
    name = "DEMO"
    address = "demo"

    def __init__(self):
        from dp_sim import SimDP832
        self.sim = SimDP832()
        self.out = []

    def write(self, cmd):
        r = self.sim.handle(cmd)
        if r is not None:
            self.out.append(r)

    def read(self):
        if not self.out:
            raise LinkError("Демо: нет ответа")
        return self.out.pop(0)

    def close(self):
        pass


# --- поиск приборов -----------------------------------------------------------
def local_networks():
    """IPv4-сети /24 этого компьютера (по адресам интерфейсов)."""
    ips = set()
    for target in ("192.168.1.1", "10.0.0.1", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 80))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    nets = []
    for ip in ips:
        if ip.startswith("127.") or ip.startswith("169.254."):
            continue
        net = ipaddress.ip_network(ip + "/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets


def probe_lan(host, timeout=0.35):
    """Возвращает строку *IDN? если на host:5555 отвечает прибор RIGOL, иначе None."""
    try:
        s = socket.create_connection((str(host), LAN_PORT), timeout=timeout)
    except OSError:
        return None
    try:
        s.settimeout(1.0)
        s.sendall(b"*IDN?\n")
        data = b""
        while b"\n" not in data:
            chunk = s.recv(1024)
            if not chunk:
                break
            data += chunk
        idn = data.decode("ascii", "replace").strip()
        return idn or None
    except OSError:
        return None
    finally:
        s.close()


def scan_lan(progress=None, stop=None):
    """Ищет приборы в локальных сетях /24. Возвращает [(ip, idn)]."""
    found = []
    hosts = [h for net in local_networks() for h in net.hosts()]
    done = [0]
    lock = threading.Lock()

    def one(h):
        if stop is not None and stop.is_set():
            return
        idn = probe_lan(h)
        with lock:
            done[0] += 1
            if idn:
                found.append((str(h), idn))
            if progress:
                progress(done[0], len(hosts))

    with ThreadPoolExecutor(max_workers=64) as ex:
        list(ex.map(one, hosts))
    found.sort(key=lambda x: ipaddress.ip_address(x[0]))
    return found


def scan_usb():
    """Приборы RIGOL на USB через VISA. Возвращает [(resource, idn)]."""
    try:
        import pyvisa
        rm = pyvisa.ResourceManager()
        res = rm.list_resources("USB?*INSTR")
    except Exception:
        return []
    out = []
    for r in res:
        if "0x1AB1" not in r.upper() and "6833" not in r:   # 0x1AB1 = 6833 - код RIGOL
            continue
        try:
            ins = rm.open_resource(r, timeout=1500)
            ins.read_termination = "\n"
            ins.write_termination = "\n"
            out.append((r, ins.query("*IDN?").strip()))
            ins.close()
        except Exception:
            out.append((r, "?"))
    return out


# --- сам блок -----------------------------------------------------------------
def parse_block(s):
    """Блок вида #9000000036 1,8.000,1.0000,10;2,...;; -> [[поля], ...]"""
    s = s.strip()
    if s.startswith("#") and len(s) > 2 and s[1].isdigit():
        s = s[2 + int(s[1]):]
    return [p.split(",") for p in s.split(";") if p.strip()]


def _f(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


class DP832:
    def __init__(self, transport):
        self.t = transport
        self.idn = ""
        self.model = ""
        self.serial = ""
        self.firmware = ""
        self.lock = threading.RLock()
        self.log = None           # функция для журнала команд (консоль)

    # базовые операции
    def write(self, cmd):
        with self.lock:
            if self.log:
                self.log(">", cmd)
            self.t.write(cmd)
            time.sleep(0.005)

    def query(self, cmd, timeout=None):
        with self.lock:
            if self.log:
                self.log(">", cmd)
            self.t.write(cmd)
            r = self.t.read()
            if self.log:
                self.log("<", r)
            return r

    def close(self):
        try:
            self.write(":SYST:LOC")
        except Exception:
            pass
        self.t.close()

    # идентификация
    def identify(self):
        self.idn = self.query("*IDN?")
        parts = [p.strip() for p in self.idn.split(",")]
        if len(parts) >= 4:
            _, self.model, self.serial, self.firmware = parts[:4]
        else:
            self.model = self.idn
        if "DP8" not in self.model.upper():
            raise LinkError("Это не блок серии DP800: %s" % self.idn)
        return self.idn

    def options(self):
        try:
            return self.query("*OPT?")
        except LinkError:
            return ""

    # измерения и состояние
    def measure(self, ch):
        r = self.query(":MEAS:ALL? CH%d" % ch).split(",")
        v, i = _f(r[0]), _f(r[1] if len(r) > 1 else 0)
        p = _f(r[2]) if len(r) > 2 else v * i
        return v, i, p

    def output_state(self, ch):
        return self.query(":OUTP? CH%d" % ch).upper().startswith("ON")

    def mode(self, ch):
        return self.query(":OUTP:MODE? CH%d" % ch).upper()

    def setpoints(self, ch):
        v = _f(self.query(":SOUR%d:VOLT?" % ch))
        i = _f(self.query(":SOUR%d:CURR?" % ch))
        return v, i

    def protection(self, ch):
        return dict(
            ovp=_f(self.query(":OUTP:OVP:VAL? CH%d" % ch)),
            ocp=_f(self.query(":OUTP:OCP:VAL? CH%d" % ch)),
            ovp_on=self.query(":OUTP:OVP? CH%d" % ch).upper().startswith("ON"),
            ocp_on=self.query(":OUTP:OCP? CH%d" % ch).upper().startswith("ON"),
        )

    def tripped(self, ch):
        ov = self.query(":OUTP:OVP:QUES? CH%d" % ch).upper().startswith("YES")
        oc = self.query(":OUTP:OCP:QUES? CH%d" % ch).upper().startswith("YES")
        return ov, oc

    def track(self):
        return self.query(":OUTP:TRAC? CH1").upper().startswith("ON")

    # управление
    def set_voltage(self, ch, v):
        v = max(0.0, min(LIMITS[ch]["vmax"], v))
        self.write(":SOUR%d:VOLT %.3f" % (ch, v))

    def set_current(self, ch, i):
        i = max(0.0, min(LIMITS[ch]["imax"], i))
        self.write(":SOUR%d:CURR %.4f" % (ch, i))

    def output(self, ch, on):
        self.write(":OUTP CH%d,%s" % (ch, "ON" if on else "OFF"))

    def all_off(self):
        for ch in CHANNELS:
            self.write(":OUTP CH%d,OFF" % ch)

    def set_ovp(self, ch, value=None, on=None):
        if value is not None:
            self.write(":OUTP:OVP:VAL CH%d,%.3f" % (ch, max(0.01, min(LIMITS[ch]["ovpmax"], value))))
        if on is not None:
            self.write(":OUTP:OVP CH%d,%s" % (ch, "ON" if on else "OFF"))

    def set_ocp(self, ch, value=None, on=None):
        if value is not None:
            self.write(":OUTP:OCP:VAL CH%d,%.4f" % (ch, max(0.001, min(LIMITS[ch]["ocpmax"], value))))
        if on is not None:
            self.write(":OUTP:OCP CH%d,%s" % (ch, "ON" if on else "OFF"))

    def clear_trip(self, ch):
        self.write(":OUTP:OVP:CLEAR CH%d" % ch)
        self.write(":OUTP:OCP:CLEAR CH%d" % ch)

    def set_track(self, on):
        self.write(":OUTP:TRAC CH1,%s" % ("ON" if on else "OFF"))

    # таймер (последовательность шагов) - работает для выбранного канала
    def timer_upload(self, ch, steps, cycles=1, endstate="OFF"):
        """steps: [(V, A, сек)]; cycles: 0 = бесконечно."""
        if not steps:
            raise LinkError("Пустая программа таймера")
        if len(steps) > 2048:
            raise LinkError("Не больше 2048 шагов")
        self.write(":INST CH%d" % ch)
        self.write(":TIME OFF")
        self.write(":TIME:GROUP %d" % len(steps))
        for n, (v, a, s) in enumerate(steps):   # номера групп с нуля: 0..2047
            v = max(0.0, min(LIMITS[ch]["vmax"], v))
            a = max(0.0, min(LIMITS[ch]["imax"], a))
            self.write(":TIME:PARA %d,%.3f,%.4f,%d" % (n, v, a, max(1, int(round(s)))))
        if cycles and cycles > 0:
            self.write(":TIME:CYCLE N,%d" % min(99999, int(cycles)))
        else:
            self.write(":TIME:CYCLE I")
        self.write(":TIME:ENDS %s" % ("LAST" if endstate == "LAST" else "OFF"))

    def _read_groups(self, cmd, count):
        """Читает группы таймера/делэйера блоками по 64: [[поля...], ...]."""
        out = []
        start = 0
        while start < count:
            n = min(64, count - start)
            out += parse_block(self.query("%s %d,%d" % (cmd, start, n)))
            start += n
        return out[:count]

    def timer_read(self, ch):
        """Программа таймера из блока: (steps[(V, A, s)], cycles (0 = без конца), endstate)."""
        self.write(":INST CH%d" % ch)
        count = int(_f(self.query(":TIME:GROUP?"), 0))
        rows = self._read_groups(":TIME:PARA?", count)
        steps = []
        for r in rows:
            if len(r) >= 4:
                steps.append((_f(r[1]), _f(r[2]), int(_f(r[3], 1))))
        cyc = self.query(":TIME:CYCLE?").upper()
        cycles = 0 if cyc.startswith("I") else int(_f(cyc.split(",")[-1], 1))
        ends = self.query(":TIME:ENDS?").upper()
        return steps, cycles, ends

    def timer_template(self, ch, kind, obj, fixed, vmax, vmin, points=10, interval=1, invert=False,
                       width=5, period=10, symmetry=50, rate=0):
        """Строит программу встроенным шаблоном блока. kind: SINE|SQUARE|RAMP|UP|DN|UPDN|RISE|FALL."""
        self.write(":INST CH%d" % ch)
        self.write(":TIME OFF")
        self.write(":TIME:TEMP:SEL %s" % kind)
        self.write(":TIME:TEMP:OBJ %s,%.4f" % ("V" if obj == "V" else "C", fixed))
        self.write(":TIME:TEMP:MAXV %.4f" % vmax)
        self.write(":TIME:TEMP:MINV %.4f" % vmin)
        if kind == "SQUARE":
            self.write(":TIME:TEMP:PER %d" % period)
            self.write(":TIME:TEMP:WIDT %d" % width)
        else:
            self.write(":TIME:TEMP:POINT %d" % points)
            self.write(":TIME:TEMP:INTE %d" % interval)
        if kind in ("SINE", "SQUARE", "RAMP"):
            self.write(":TIME:TEMP:INVE %s" % ("ON" if invert else "OFF"))
        if kind == "RAMP":
            self.write(":TIME:TEMP:SYMM %d" % symmetry)
        if kind == "RISE":
            self.write(":TIME:TEMP:RISER %d" % rate)
        if kind == "FALL":
            self.write(":TIME:TEMP:FALLR %d" % rate)
        self.write(":TIME:TEMP:CONST")
        time.sleep(0.3)
        return self.timer_read(ch)

    # Delayer: выход включается/выключается по группам (состояние, время)
    def delay_read(self, ch):
        self.write(":INST CH%d" % ch)
        count = int(_f(self.query(":DELAY:GROUP?"), 0))
        rows = self._read_groups(":DELAY:PARA?", count)
        groups = [(r[1].upper().startswith("ON"), int(_f(r[2], 1))) for r in rows if len(r) >= 3]
        cyc = self.query(":DELAY:CYCLE?").upper()
        cycles = 0 if cyc.startswith("I") else int(_f(cyc.split(",")[-1], 1))
        ends = self.query(":DELAY:ENDS?").upper()
        stop = self.query(":DELAY:STOP?").upper()
        return groups, cycles, ends, stop

    def delay_generate(self, ch, count, pattern="01P", tmode="FIX", t0=1, t1=1):
        self.write(":INST CH%d" % ch)
        self.write(":DELAY OFF")
        self.write(":DELAY:GROUP %d" % count)
        self.write(":DELAY:STAT:GEN %s" % pattern)
        self.write(":DELAY:TIME:GEN %s,%d,%d" % (tmode, t0, t1))
        time.sleep(0.2)
        return self.delay_read(ch)

    def delay_upload(self, ch, groups, cycles=1, ends="OFF", stop="NONE", stop_value=0.0):
        if not groups:
            raise LinkError("Пустая программа")
        self.write(":INST CH%d" % ch)
        self.write(":DELAY OFF")
        self.write(":DELAY:GROUP %d" % len(groups))
        for n, (on, s) in enumerate(groups):
            self.write(":DELAY:PARA %d,%s,%d" % (n, "ON" if on else "OFF", max(1, int(s))))
        self.write(":DELAY:CYCLE N,%d" % cycles if cycles > 0 else ":DELAY:CYCLE I")
        self.write(":DELAY:ENDS %s" % ends)
        if stop == "NONE":
            self.write(":DELAY:STOP NONE")
        else:
            self.write(":DELAY:STOP %s,%.4f" % (stop, stop_value))

    def delay_run(self, ch, on):
        self.write(":INST CH%d" % ch)
        if on:
            self.write(":TIME OFF")
        self.write(":DELAY %s" % ("ON" if on else "OFF"))

    def delay_state(self, ch):
        self.write(":INST CH%d" % ch)
        return self.query(":DELAY?").upper().startswith("ON")

    def timer_run(self, ch, on):
        self.write(":INST CH%d" % ch)
        if on:
            self.write(":DELAY OFF")
            self.write(":OUTP CH%d,ON" % ch)
        self.write(":TIME %s" % ("ON" if on else "OFF"))

    def timer_state(self, ch):
        self.write(":INST CH%d" % ch)
        return self.query(":TIME?").upper().startswith("ON")

    # система
    def get_system(self):
        def q(cmd, default=""):
            try:
                return self.query(cmd)
            except LinkError:
                return default
        return dict(
            beep=q(":SYST:BEEP?").upper().startswith("ON"),
            otp=q(":SYST:OTP?").upper().startswith("ON"),
            onoffsync=q(":SYST:ONOFFS?").upper().startswith("ON"),
            trackmode=q(":SYST:TRACKM?").upper(),
            bright=_f(q(":SYST:BRIG?"), 50),
            display=q(":DISP:MODE?").upper(),
            lock=q(":SYST:LOCK?").upper().startswith("ON"),
        )

    def set_beep(self, on):
        self.write(":SYST:BEEP %s" % ("ON" if on else "OFF"))

    def beep(self):
        self.write(":SYST:BEEP:IMM")

    def set_otp(self, on):
        self.write(":SYST:OTP %s" % ("ON" if on else "OFF"))

    def set_onoffsync(self, on):
        self.write(":SYST:ONOFFS %s" % ("ON" if on else "OFF"))

    def set_trackmode(self, sync):
        self.write(":SYST:TRACKM %s" % ("SYNC" if sync else "INDE"))

    def set_brightness(self, pct):
        self.write(":SYST:BRIG %d" % max(1, min(100, int(pct))))

    def set_display(self, mode):
        self.write(":DISP:MODE %s" % mode)

    def set_lock(self, on):
        self.write(":SYST:LOCK %s" % ("ON" if on else "OFF"))

    def save_state(self, slot):
        self.write("*SAV %d" % slot)

    def recall_state(self, slot):
        self.write("*RCL %d" % slot)

    def errors(self):
        out = []
        for _ in range(10):
            r = self.query(":SYST:ERR?")
            if r.startswith("0") or r.startswith("+0"):
                break
            out.append(r)
        return out
