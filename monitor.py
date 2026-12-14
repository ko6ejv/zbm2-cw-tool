"""Listen to the radio through this PC's speakers (remote operators).

The radio's receive audio is already coming in for the decoder; this plays it back out to the
PC speakers with a volume and a mute. Remote-desktop tools (Windows Remote Desktop, AnyDesk, Chrome
Remote Desktop) carry the PC's sound to the computer you're sitting at.

Safety: it never plays into the radio's own sound card (that would transmit it).
"""
import threading
from collections import deque

import numpy as np

RADIO_CODEC_HINTS = ('usb audio codec', 'codec', 'digirig', 'signalink', 'rigblaster', 'ftx-1', 'ft-991',
                     'ic-7300', 'ic-705', 'kx3', 'trusdx', 'ftx', 'usb audio device')


class Monitor:
    MAX_S = 0.3                      # keep latency low: drop audio older than this

    def __init__(self):
        self.stream = None
        self.fs = 48000
        self.volume = 0.7
        self.on = False
        self.buf = deque()
        self.n = 0
        self.lock = threading.Lock()
        self.device_name = ''
        self.device_index = None
        self.ch = 1

    # ---- control ----
    PREFER = ('primary sound driver', 'voicemeeter input', 'voicemeeter vaio', 'speakers', 'headphones',
              'headset', 'realtek', 'lg ', 'monitor', 'hdmi', 'nvidia')

    def _is_radio(self, name):
        return any(h in name.lower() for h in RADIO_CODEC_HINTS)

    def candidates(self, sd, device, forbid):
        """The chosen device first, then the Windows default, then likely PC speakers. Never the radio."""
        out, seen = [], set()

        def add(i):
            if i is None or i in seen or (forbid is not None and i == forbid):
                return
            try:
                d = sd.query_devices(i)
                if d['max_output_channels'] <= 0 or self._is_radio(d['name']):
                    return
            except Exception:
                return
            seen.add(i)
            out.append((i, d['name']))
        add(device)
        try:
            for a in sd.query_hostapis():
                if a.get('default_output_device', -1) >= 0:
                    add(a['default_output_device'])
        except Exception:
            pass
        try:
            devs = list(enumerate(sd.query_devices()))
        except Exception:
            devs = []
        for pref in self.PREFER:
            for i, d in devs:
                if pref in d['name'].lower():
                    add(i)
        return out

    def start(self, device, fs, forbid=None):
        """device: sounddevice index or None (Windows default). forbid: the TX audio device index.
        Tries the chosen speakers, then the Windows default, then other PC speakers (Voicemeeter etc.)
        until one opens. -> (ok, message)"""
        self.stop()
        import sounddevice as sd
        if device is not None:
            try:
                nm = sd.query_devices(device)['name']
            except Exception:
                nm = ''
            if (forbid is not None and device == forbid) or self._is_radio(nm):
                return False, (f'"{nm}" looks like the radio\'s sound card - playing there would transmit it. '
                               'Pick your PC speakers in Rig Setup > Audio > "Hear the radio on this PC through".')
        tried = []
        chosen = None
        if device is not None:
            try:
                chosen = sd.query_devices(device)['name']
            except Exception:
                chosen = None
        for idx, name in self.candidates(sd, device, forbid):
            for ch in (1, 2):
                try:
                    st = sd.OutputStream(device=idx, channels=ch, samplerate=fs, blocksize=1024,
                                         dtype='float32', callback=self._cb)
                    st.start()
                except Exception:
                    continue
                self.fs, self.ch, self.stream = fs, ch, st
                with self.lock:
                    self.buf.clear()
                    self.n = 0
                self.device_name, self.device_index = name, idx
                if chosen and idx != device:
                    return True, (f'"{chosen}" is busy or unavailable (another program such as Voicemeeter may '
                                  f'have it) - hearing the radio on {name} instead')
                return True, f'Hearing the radio on {name}'
            tried.append(name)
        if not tried:
            return False, ('No PC speakers found (only the radio\'s sound card). Plug in speakers or headphones, '
                           'then pick them in Rig Setup > Audio.')
        return False, ('Could not open any PC speakers (tried ' + ', '.join(tried[:4]) +
                       '). Close any program that has the sound device locked, or pick speakers in '
                       'Rig Setup > Audio.')

    def stop(self):
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass

    # ---- audio ----
    def push(self, x):
        """Called from the input callback with each block of radio audio."""
        if not self.on or self.stream is None:
            return
        with self.lock:
            self.buf.append(np.asarray(x, dtype=np.float32))
            self.n += len(x)
            cap = int(self.MAX_S * self.fs)
            while self.n > cap and self.buf:
                self.n -= len(self.buf.popleft())

    def _cb(self, out, frames, t, status):
        g = self.volume if self.on else 0.0
        out[:] = 0
        o = out[:, 0]
        i = 0
        with self.lock:
            while i < frames and self.buf:
                b = self.buf[0]
                k = min(frames - i, len(b))
                o[i:i + k] = b[:k] * g
                if k == len(b):
                    self.buf.popleft()
                else:
                    self.buf[0] = b[k:]
                self.n -= k
                i += k
        if out.shape[1] > 1:
            out[:, 1] = o
