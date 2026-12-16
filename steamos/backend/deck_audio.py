"""Microphone on SteamOS: the player's PipeWire, through PortAudio (sounddevice).

deck_session.audio_env() must be in os.environ before this module loads
sounddevice (PortAudio reads it once).
"""
import ctypes.util
import os
import queue
import threading

import numpy as np

RATE = 16000

# (sounddevice looks for PortAudio with find_library: point it at ours, bin/lib)
_PA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "libportaudio.so.2")
if os.path.exists(_PA):
    _real_find = ctypes.util.find_library
    ctypes.util.find_library = lambda name: _PA if name == "portaudio" else _real_find(name)


class Recorder:
    def __init__(self, log=print):
        import sounddevice as sd
        self.sd, self.log = sd, log
        self.stream, self.q, self.rate, self.lock = None, None, RATE, threading.Lock()

    def devices(self):
        out = []
        for i, d in enumerate(self.sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                out.append((i, d["name"]))
        return out

    def start(self, device=None):
        with self.lock:
            if self.stream is not None:
                return True
            dev = self.sd.query_devices(device if device is not None else self.sd.default.device[0], "input")
            self.rate = int(dev.get("default_samplerate") or 48000)
            self.q = queue.Queue()
            last = None
            for ch in (1, 2, max(1, int(dev.get("max_input_channels", 1)))):  # (some mics are stereo only)
                try:
                    s = self.sd.InputStream(device=device, samplerate=self.rate, channels=ch, dtype="int16",
                                            callback=lambda data, n, t, st: self.q.put(data.copy()))
                    s.start()
                    self.stream = s
                    return True
                except Exception as err:
                    last = err
            self.log("microphone didn't start: %s" % (last,))
            return False

    def stop(self):
        """-> mono float32 audio at 16 kHz (empty if nothing came)."""
        with self.lock:
            s, self.stream = self.stream, None
        if s is None:
            return np.zeros(0, np.float32)
        try:
            s.stop()
            s.close()
        except Exception:
            pass
        parts = []
        while not self.q.empty():
            parts.append(self.q.get_nowait())
        if not parts:
            return np.zeros(0, np.float32)
        a = np.concatenate(parts).astype(np.float32) / 32768.0  # (scale before anything else)
        if a.ndim == 2:
            a = a.mean(axis=1)
        if self.rate != RATE and a.size:
            n = int(round(a.size * RATE / float(self.rate)))
            a = np.interp(np.linspace(0, a.size - 1, n), np.arange(a.size), a).astype(np.float32)
        return np.clip(a, -1, 1)
