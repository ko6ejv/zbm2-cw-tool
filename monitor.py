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
                     'ic-7300', 'ic-705', 'kx3', 'trusdx')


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

    # ---- control ----
    def start(self, device, fs, forbid=None):
        """device: sounddevice index or None (Windows default). forbid: the TX audio device index.
        -> (ok, message)"""
        self.stop()
        import sounddevice as sd
        try:
            info = sd.query_devices(device if device is not None else sd.default.device[1])
        except Exception as e:
            return False, f'no speakers found ({e})'
        try:
            idx, name = info.get('index', device), info['name']
        except (AttributeError, KeyError, TypeError):
            return False, 'no speakers found'
        if (forbid is not None and idx == forbid) or any(h in name.lower() for h in RADIO_CODEC_HINTS):
            return False, (f'"{name}" looks like the radio\'s sound card - playing there would transmit it. '
                           'Pick your PC speakers in Rig Setup > Audio > "Listen on this PC through".')
        self.fs = fs
        with self.lock:
            self.buf.clear()
            self.n = 0
        try:
            self.stream = sd.OutputStream(device=device, channels=1, samplerate=fs, blocksize=1024,
                                          dtype='float32', callback=self._cb)
            self.stream.start()
        except Exception as e:
            self.stream = None
            return False, f'speakers would not open: {e}'
        self.device_name = name
        return True, f'Listening on {name}'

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
        o = out[:, 0]
        o[:] = 0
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
