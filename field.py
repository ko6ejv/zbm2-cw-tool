"""Field / handheld helpers (uConsole and laptops): battery, GPS grid square, gamepad buttons,
and an RTL-SDR as the receiver when no radio audio is connected. Everything here is optional and
fails quietly: a desktop with none of this hardware just never sees it."""
import glob
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

import numpy as np


# ---------------- battery ----------------
def battery():
    """-> (percent 0-100, charging bool) or None when there is no battery."""
    if sys.platform.startswith('linux'):
        for d in glob.glob('/sys/class/power_supply/*'):
            try:
                with open(os.path.join(d, 'type')) as f:
                    if f.read().strip() != 'Battery':
                        continue
                with open(os.path.join(d, 'capacity')) as f:
                    pct = int(f.read().strip())
                st = ''
                try:
                    with open(os.path.join(d, 'status')) as f:
                        st = f.read().strip().lower()
                except OSError:
                    pass
                return max(0, min(100, pct)), st in ('charging', 'full', 'not charging')
            except (OSError, ValueError):
                continue
        return None
    if os.name == 'nt':
        try:
            import ctypes

            class SPS(ctypes.Structure):
                _fields_ = [('ACLineStatus', ctypes.c_ubyte), ('BatteryFlag', ctypes.c_ubyte),
                            ('BatteryLifePercent', ctypes.c_ubyte), ('SystemStatusFlag', ctypes.c_ubyte),
                            ('BatteryLifeTime', ctypes.c_ulong), ('BatteryFullLifeTime', ctypes.c_ulong)]
            s = SPS()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
                return None
            if s.BatteryFlag & 128 or s.BatteryLifePercent == 255:
                return None                                    # desktop: no battery
            return int(s.BatteryLifePercent), s.ACLineStatus == 1
        except Exception:
            return None
    if sys.platform == 'darwin':
        try:
            return parse_pmset(subprocess.run(['pmset', '-g', 'batt'], capture_output=True, text=True,
                                              timeout=5).stdout)
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def parse_pmset(text):
    """macOS `pmset -g batt` -> (percent, plugged in) or None (desktop Mac: no battery line)."""
    m = re.search(r'InternalBattery.*?(\d+)%', text)
    return (min(100, int(m.group(1))), "'AC Power'" in text) if m else None


# ---------------- GPS -> grid square ----------------
def maidenhead(lat, lon):
    """Lat/lon -> 6-character grid square, e.g. 32.97, -117.07 -> DM12LX."""
    lon += 180.0
    lat += 90.0
    a = chr(65 + int(lon // 20)) + chr(65 + int(lat // 10))
    b = str(int((lon % 20) // 2)) + str(int(lat % 10))
    c = chr(65 + int((lon % 2) * 12)) + chr(65 + int((lat % 1) * 24))
    return (a + b + c.upper()).upper()


def _nmea_deg(v, hemi):
    if not v:
        return None
    d = float(v)
    deg = int(d // 100)
    x = deg + (d - deg * 100) / 60.0
    return -x if hemi in ('S', 'W') else x


def parse_nmea(line):
    """GGA / RMC sentence -> (lat, lon) with a valid fix, else None."""
    line = line.strip()
    if not line.startswith('$') or len(line) < 10:
        return None
    body = line[1:].split('*')[0]
    f = body.split(',')
    t = f[0][-3:]
    try:
        if t == 'GGA' and len(f) > 6 and f[6] not in ('', '0'):
            return _nmea_deg(f[2], f[3]), _nmea_deg(f[4], f[5])
        if t == 'RMC' and len(f) > 6 and f[2] == 'A':
            return _nmea_deg(f[3], f[4]), _nmea_deg(f[5], f[6])
    except ValueError:
        return None
    return None


class GPS:
    """Background fix reader: gpsd first (shares the GPS with Meshtastic etc.), then the uConsole AIO
    board's serial GPS. Linux only - on Windows a COM port is far more likely to be the radio."""
    SERIAL = ('/dev/ttyS0', '/dev/serial0', '/dev/ttyAMA0')

    def __init__(self, on_fix, port=''):
        self.on_fix, self.port = on_fix, port
        self.fix = None
        self.source = ''
        self._stop = threading.Event()

    def start(self):
        if not sys.platform.startswith('linux'):
            return False
        threading.Thread(target=self._run, daemon=True, name='gps').start()
        return True

    def stop(self):
        self._stop.set()

    def _got(self, ll, src):
        if ll and ll[0] is not None and ll[1] is not None and not (ll[0] == 0 and ll[1] == 0):
            self.fix, self.source = ll, src
            self.on_fix(ll[0], ll[1], src)

    def _gpsd(self):
        try:
            s = socket.create_connection(('127.0.0.1', 2947), timeout=2)
        except OSError:
            return False
        try:
            s.sendall(b'?WATCH={"enable":true,"json":true};\n')
            s.settimeout(5)
            buf = b''
            t_end = time.time() + 60
            while not self._stop.is_set() and time.time() < t_end:
                try:
                    chunk = s.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf += chunk
                while b'\n' in buf:
                    ln, buf = buf.split(b'\n', 1)
                    try:
                        m = json.loads(ln)
                    except ValueError:
                        continue
                    if m.get('class') == 'TPV' and m.get('mode', 0) >= 2 and 'lat' in m:
                        self._got((m['lat'], m['lon']), 'gpsd')
                        return True
            return True                       # gpsd is there, no fix yet: try again later
        finally:
            s.close()

    def _serial(self):
        try:
            import serial
        except ImportError:
            return False
        for p in ([self.port] if self.port else [x for x in self.SERIAL if os.path.exists(x)]):
            try:
                with serial.Serial(p, 9600, timeout=1.5) as ser:
                    t_end = time.time() + 20
                    nmea = False
                    while time.time() < t_end and not self._stop.is_set():
                        ln = ser.readline().decode('ascii', 'replace')
                        if ln.startswith('$G'):
                            nmea = True
                        ll = parse_nmea(ln)
                        if ll:
                            self._got(ll, p)
                            return True
                    if nmea:
                        return True           # a GPS, just no fix yet
            except Exception:
                continue
        return False

    def _run(self):
        while not self._stop.is_set():
            found = self._gpsd() or self._serial()
            # with a fix: re-check every 10 min (you may drive somewhere new); without: every 30 s
            self._stop.wait(600 if self.fix else 30 if found else 300)


# ---------------- uConsole gamepad buttons (A B X Y) ----------------
class Pad:
    """Reads the Linux joystick device of the uConsole keyboard (its A/B/X/Y keys are gamepad
    buttons, not keys). The D-pad arrives as ordinary arrow keys and is bound in the app."""
    def __init__(self, on_button):
        self.on_button = on_button
        self._stop = threading.Event()
        self.name = ''

    def find(self):
        for js in sorted(glob.glob('/sys/class/input/js*')):
            try:
                with open(os.path.join(js, 'device', 'name')) as f:
                    nm = f.read().strip()
            except OSError:
                continue
            if any(k in nm.lower() for k in ('uconsole', 'clockwork', 'devterm')):
                self.name = nm
                return '/dev/input/' + os.path.basename(js)
        return None

    def start(self):
        if not sys.platform.startswith('linux'):
            return False
        dev = self.find()
        if not dev:
            return False
        threading.Thread(target=self._run, args=(dev,), daemon=True, name='pad').start()
        return True

    def stop(self):
        self._stop.set()

    def _run(self, dev):
        import struct
        try:
            with open(dev, 'rb') as f:
                while not self._stop.is_set():
                    ev = f.read(8)
                    if len(ev) < 8:
                        return
                    _t, value, typ, num = struct.unpack('IhBB', ev)
                    if typ == 0x01 and value == 1:          # button pressed (0x80 = initial state: ignored)
                        self.on_button(num)
        except OSError:
            return


# ---------------- RTL-SDR as the receiver ----------------
def rtl_available():
    from shutil import which
    return bool(which('rtl_fm'))


class SdrSource:
    """rtl_fm in USB mode -> 48 kHz audio blocks, like a sound card. Below 28.8 MHz the R820/R860
    tuner can't reach, so HF uses direct sampling (Q branch), as the uConsole AIO board needs.
    Tuned so a CW signal on `freq` comes out as a `tone` Hz beat note, like a radio in CW/USB."""
    FS = 48000
    BLOCK = 1024

    def __init__(self, freq_hz, tone=700, gain='', ppm=0):
        self.freq, self.tone, self.gain, self.ppm = int(freq_hz), int(tone), str(gain), int(ppm or 0)
        self.proc = None
        self.sink = None
        self._stop = threading.Event()
        self.err = ''

    def cmd(self):
        dial = self.freq - self.tone                           # USB: signal at dial + tone
        c = ['rtl_fm', '-M', 'usb', '-f', str(dial), '-s', str(self.FS), '-F', '9']
        if dial < 28_800_000:
            c += ['-E', 'direct2']
        if self.gain not in ('', 'auto'):
            c += ['-g', self.gain]
        if self.ppm:
            c += ['-p', str(self.ppm)]
        return c + ['-']

    def start(self, sink):
        self.sink = sink
        self._stop.clear()
        self._spawn()
        threading.Thread(target=self._run, daemon=True, name='sdr').start()

    def _spawn(self):
        self.proc = subprocess.Popen(self.cmd(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     bufsize=0)

    def tune(self, freq_hz):
        """Retune = restart rtl_fm (it has no retune command); ~0.3 s gap in the audio."""
        self.freq = int(freq_hz)
        p = self.proc
        self._spawn()
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def stop(self):
        self._stop.set()
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass

    def _run(self):
        need = self.BLOCK * 2
        while not self._stop.is_set():
            p = self.proc
            try:
                raw = p.stdout.read(need) if p else b''
            except Exception:
                raw = b''
            if not raw:
                if self._stop.is_set():
                    return
                if p is self.proc:                             # died by itself (no dongle / busy)
                    self.err = 'rtl_fm stopped - is the SDR plugged in and not used by another app?'
                    return
                continue                                       # we retuned: read the new process
            if len(raw) % 2:
                raw = raw[:-1]
            x = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
            self.sink(x)
