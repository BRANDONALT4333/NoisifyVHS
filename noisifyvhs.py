#!/usr/bin/env python3

import os
import queue
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
import webbrowser
from pathlib import Path

import numpy as np

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:
    tk = None

APP = "NoisifyVHS"
FROZEN = bool(getattr(sys, "frozen", False))
VERSION = "WINDOWS PRE-ALPHA EXPERIMENTAL 0.0.1" if FROZEN else "ALPHA 0.1.0"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
TAU = 2 * np.pi

MAX_AUDIO_SECONDS = 1800
MAX_AUDIO_RATE = 48000
FIR_TAPS = 4096
CONTROL_RATE = 400

LAYERS = [
    ("hiss", "Tape hiss"),
    ("bass", "Bass rumble"),
    ("hum", "Hum (the hummmm)"),
    ("buzz", "Buzz (ground loop)"),
    ("buzzhz", "Buzz pitch"),
    ("buzzpitch", "Buzz pitch drift (amount)"),
    ("crackle", "Crackle (classic)"),
    ("whine", "The Tinnitus (servo whine/ringing)"),
    ("flutter", "Wow & flutter"),
]
BUZZ_HZ_RANGE = (60, 400)

FX_LAYERS = [
    ("fx_mix", "Effect mix (dry / wet)"),
    ("fx_noise", "VHS noise level (under audio)"),
    ("fx_bass", "Bass boost"),
    ("fx_sub", "Sub-bass (octave down)"),
    ("fx_squash", "Tape compression (squash)"),
    ("fx_sat", "Tape saturation (warmth)"),
    ("fx_bw", "Treble loss (tape bandwidth)"),
    ("fx_muffle", "Muffle drift (head wobble)"),
    ("fx_wow", "Wow (slow pitch drift)"),
    ("fx_flutter", "Flutter (fast pitch wobble)"),
    ("fx_mono", "Stereo narrowing (toward mono)"),
    ("fx_azimuth", "Channel drift (azimuth error)"),
    ("fx_dips", "Tape dropouts (level dips)"),
]
FX_KEYS = [k for k, _ in FX_LAYERS]
PREVIEW_POS = ("prevpos", "Preview position (in the audio)")
RANGES = {"buzzhz": (BUZZ_HZ_RANGE[0], BUZZ_HZ_RANGE[1], " Hz"), "prevpos": (0, 100, "%")}

NO_AUDIO_TEXT = "No audio loaded. WAV files load directly. MP3, FLAC, OGG and M4A need ffmpeg installed."


def _t(n, sr):
    return np.arange(n) / sr


def _nz(r, n):
    return r.standard_normal(n)


def _bp(x, lo, hi, sr):
    f = np.fft.rfftfreq(len(x), 1.0 / sr) + 1e-9
    h = 1.0 / np.sqrt(1 + (lo / f) ** 4) / np.sqrt(1 + (f / hi) ** 4)
    return np.fft.irfft(np.fft.rfft(x) * h, len(x))


def _env(n, att=0.1, rel=0.3):
    i = np.arange(n)
    a, r_ = max(1, int(n * att)), max(1, int(n * rel))
    return np.minimum(1.0, i / a) * np.minimum(1.0, (n - 1 - i) / r_)


def _hi(sr, top=9000.0):
    return min(top, 0.45 * sr)


def fx_pop(r, sr):
    n = int(0.06 * sr)
    t = _t(n, sr)
    return 3 * _bp(_nz(r, n), 200, _hi(sr, 6000), sr) * np.exp(-t / 0.0015) + 0.5 * np.sin(TAU * r.uniform(60, 140) * t) * np.exp(-t / 0.012)


def fx_fry(r, sr):
    n = int(r.uniform(0.5, 2) * sr)
    imp = (r.random(n) < r.uniform(1200, 3500) / sr) * _nz(r, n)
    x = _bp(np.convolve(imp, np.exp(-np.arange(8) / 2.0), "same"), 800, _hi(sr), sr)
    return x * (0.4 + 0.6 * np.sin(np.pi * np.arange(n) / n) ** 2)


def fx_fire(r, sr):
    n = int(r.uniform(1, 3) * sr)
    t = _t(n, sr)
    pops = (r.random(n) < r.uniform(15, 40) / sr) * np.minimum(r.exponential(1, n) ** 1.5, 6) * r.choice([-1.0, 1.0], n)
    x = np.convolve(pops, np.exp(-np.arange(int(0.004 * sr)) / (0.0008 * sr)), "same")
    x = x + 0.4 * _bp(_nz(r, n), 40, 200, sr) * (0.3 + 0.7 * np.abs(np.sin(TAU * r.uniform(0.5, 2) * t)))
    return x * _env(n, 0.2, 0.3)


EFFECTS = [
    ("pop", "Pop & snap", "cackle", fx_pop, 40, 0.30),
    ("fry", "Fry / sizzle", "cackle", fx_fry, 6, 0.12),
    ("fire", "Fire crackle", "cackle", fx_fire, 3, 0.20),
]
CORE = list(LAYERS)
CACKLE = [(k, lab) for k, lab, g, *_ in EFFECTS if g == "cackle"]
ALL_KEYS = [k for k, _ in CORE + CACKLE if k != "buzzhz"]


PRESETS = {
    "Worn tape": dict(hiss=55, bass=45, hum=45, buzz=35, buzzpitch=10, crackle=35, whine=10, flutter=30, pop=15),
    "70s - Early home deck": dict(hiss=70, bass=55, hum=60, buzz=30, buzzpitch=10, crackle=10, whine=7, flutter=55),
    "80s - Top-loader VCR": dict(hiss=60, bass=50, hum=45, buzz=40, buzzpitch=10, crackle=15, whine=12, flutter=35),
    "90s - Rental tape": dict(hiss=50, bass=35, hum=35, buzz=40, buzzpitch=15, crackle=25, whine=10, flutter=25, pop=10),
    "2000s - VHS/DVD combo": dict(hiss=35, bass=25, hum=30, buzz=30, whine=12, flutter=10),
    "2010s - Nostalgia VCR": dict(hiss=25, bass=15, hum=20, buzz=15, whine=5),
    "Clean VCR": dict(hiss=25, bass=20, hum=15, buzz=10, whine=4, flutter=8),
    "Dirty VHS": dict(hiss=65, bass=40, hum=45, buzz=50, buzzpitch=20, crackle=55, whine=15, flutter=40, pop=30, fry=20),
    "Broken / damaged": dict(hiss=70, bass=60, hum=55, buzz=65, buzzpitch=20, crackle=60, whine=22, flutter=70, pop=35, fry=30),
    "Haunted basement": dict(hiss=45, bass=80, hum=75, buzz=60, buzzpitch=20, crackle=50, whine=22, flutter=60),
    "Dusty & crackly": dict(hiss=50, bass=30, hum=30, buzz=25, crackle=80, whine=7, flutter=25, pop=60, fry=50),
    "Rainy-day cabin": dict(hiss=35, bass=30, hum=30, buzz=10, fire=60, fry=35, pop=25),
    "Late-night static": dict(hiss=65, bass=20, hum=40, buzz=45, buzzpitch=20, crackle=25, whine=20),
}

FX_PRESETS = {
    "Light VHS": dict(noise="Clean VCR", fx_mix=75, fx_noise=45, fx_bass=35, fx_sub=10, fx_squash=25, fx_sat=25,
                      fx_bw=25, fx_muffle=15, fx_wow=12, fx_flutter=8, fx_mono=25, fx_azimuth=10, fx_dips=4),
    "Classic 90s VHS": dict(noise="90s - Rental tape", fx_mix=100, fx_noise=60, fx_bass=45, fx_sub=25, fx_squash=45,
                            fx_sat=40, fx_bw=50, fx_muffle=30, fx_wow=25, fx_flutter=20, fx_mono=55, fx_azimuth=25,
                            fx_dips=12),
    "Bass-heavy VHS": dict(noise="Worn tape", fx_mix=100, fx_noise=50, fx_bass=85, fx_sub=60, fx_squash=50,
                           fx_sat=45, fx_bw=45, fx_muffle=25, fx_wow=20, fx_flutter=15, fx_mono=50, fx_azimuth=20,
                           fx_dips=8),
    "Worn rental copy": dict(noise="Dirty VHS", fx_mix=100, fx_noise=65, fx_bass=50, fx_sub=30, fx_squash=55,
                             fx_sat=55, fx_bw=65, fx_muffle=45, fx_wow=40, fx_flutter=30, fx_mono=70, fx_azimuth=35,
                             fx_dips=22),
    "Third-generation dub": dict(noise="Dirty VHS", fx_mix=100, fx_noise=70, fx_bass=40, fx_sub=20, fx_squash=65,
                                 fx_sat=65, fx_bw=85, fx_muffle=60, fx_wow=45, fx_flutter=40, fx_mono=100,
                                 fx_azimuth=40, fx_dips=30),
    "Old home movie (70s)": dict(noise="70s - Early home deck", fx_mix=100, fx_noise=65, fx_bass=30, fx_sub=10,
                                 fx_squash=50, fx_sat=50, fx_bw=75, fx_muffle=40, fx_wow=55, fx_flutter=35,
                                 fx_mono=100, fx_azimuth=30, fx_dips=15),
    "Broken / damaged": dict(noise="Broken / damaged", fx_mix=100, fx_noise=80, fx_bass=60, fx_sub=40, fx_squash=70,
                             fx_sat=75, fx_bw=80, fx_muffle=70, fx_wow=80, fx_flutter=70, fx_mono=80, fx_azimuth=60,
                             fx_dips=55),
}


class Continuous:

    def __init__(self, rng, sr, H, shape):
        self.rng, self.H = rng, H
        f = np.fft.rfftfreq(2 * H, 1.0 / sr)
        self.h = shape(f)
        self.h = self.h / np.sqrt(np.mean(self.h ** 2) + 1e-12)
        self.w = np.sin(np.pi * (np.arange(2 * H) + 0.5) / (2 * H))
        self.tail = self._block()[H:]

    def _block(self):
        x = np.fft.irfft(np.fft.rfft(self.rng.standard_normal(2 * self.H)) * self.h, 2 * self.H)
        return x * self.w

    def next(self):
        x = self._block()
        out = x[: self.H] + self.tail
        self.tail = x[self.H:]
        return out


def shape_hiss(sr):
    fc = min(9500.0, 0.45 * sr)
    return lambda f: np.clip(f / 2500.0, 0, 1) ** 0.7 / np.sqrt(1 + (f / fc) ** 6)


def shape_bass(f):
    return ((f / 18.0) ** 2 / np.sqrt(1 + (f / 18.0) ** 4)) / np.sqrt(1 + (f / 70.0) ** 4) / np.sqrt(1 + (f / 40.0) ** 2)


class Crackle:

    def __init__(self, rng, sr, lv):
        self.rng, self.sr, self.lv = rng, sr, lv
        self.rate = 1.0 + 60.0 * lv
        self.kernels = []
        for tau in (0.0002, 0.0007, 0.0022):
            n = int(tau * sr * 8) + 2
            for _ in range(8):
                k = rng.standard_normal(n) * np.exp(-np.arange(n) / (tau * sr))
                self.kernels.append(k / np.abs(k).max())
        self.maxk = max(len(k) for k in self.kernels)
        self.tail = np.zeros(self.maxk)

    def next(self, H):
        r, sr = self.rng, self.sr
        n = r.poisson(self.rate * H / sr)
        pos = r.integers(0, H, n)
        amp = np.minimum(r.exponential(1.0, n) ** 1.5, 6.0) * r.choice([-1.0, 1.0], n)
        nc = r.poisson(self.rate / 12.0 * H / sr)
        if nc:
            cnt = r.integers(10, 50, nc)
            span = r.uniform(0.02, 0.25, nc) * sr
            cpos = np.repeat(r.integers(0, H, nc), cnt) + (r.random(cnt.sum()) * np.repeat(span, cnt)).astype(int)
            camp = np.minimum(r.exponential(1.0, cnt.sum()) ** 1.5, 4.0) * r.choice([-1.0, 1.0], cnt.sum()) * 0.5
            pos = np.concatenate([pos, np.minimum(cpos, H - 1)])
            amp = np.concatenate([amp, camp])
        full = np.zeros(H + self.maxk)
        ks = r.integers(0, len(self.kernels), len(pos))
        for p, a, k in zip(pos, amp, ks):
            kern = self.kernels[k]
            full[p:p + len(kern)] += a * kern
        full[: self.maxk] += self.tail
        self.tail = full[H:].copy()
        return full[:H] * 0.12 * (0.4 + 0.6 * self.lv)


class Extras:

    def __init__(self, seeds, sr, total_s, levels, H):
        self.sr, self.H = sr, H
        self.maxlen = int(3.6 * sr)
        self.tail = np.zeros((self.maxlen, 2))
        self.items = []
        for i, (key, _label, _grp, fn, rate, gain) in enumerate(EFFECTS):
            lv = levels.get(key, 0.0)
            if lv <= 0:
                continue
            rng = np.random.default_rng(seeds[i])
            n = max(1, rng.poisson(rate * lv * 2.0 * total_s / 60.0))
            starts = np.sort(rng.uniform(0, max(0.5, total_s - 3.0), n))
            self.items.append((fn, rng, starts, gain * (0.4 + 0.6 * lv)))

    def next(self, t0):
        sr, H = self.sr, self.H
        buf = np.zeros((H + self.maxlen, 2))
        buf[: self.maxlen] += self.tail
        t1 = t0 + H / sr
        ramp = int(0.002 * sr)
        for fn, rng, starts, g in self.items:
            for s in starts[np.searchsorted(starts, t0):np.searchsorted(starts, t1)]:
                w = np.asarray(fn(rng, sr), dtype=float)[: self.maxlen]
                m = np.max(np.abs(w)) if len(w) else 0.0
                if not np.isfinite(m) or m < 1e-9:
                    continue
                w = w / m
                k = min(ramp, len(w) // 2)
                if k > 1:
                    w[:k] *= np.linspace(0, 1, k)
                    w[-k:] *= np.linspace(1, 0, k)
                pan = rng.uniform(0.15, 0.85)
                p = int((s - t0) * sr)
                buf[p:p + len(w), 0] += w * g * np.cos(pan * np.pi / 2) * 1.2
                buf[p:p + len(w), 1] += w * g * np.sin(pan * np.pi / 2) * 1.2
        self.tail = buf[H:].copy()
        return buf[:H]


class NoiseEngine:

    def __init__(self, total_s, sr, lv, mains, fade_hiss, fade_buzz, fade_flutter, buzz_drift, buzz_hz, seed):
        self.sr = sr
        self.H = H = sr * 5
        self.lv = lv
        self.mains = mains
        self.fade_hiss = fade_hiss
        self.fade_buzz = fade_buzz
        self.fade_flutter = fade_flutter
        self.buzz_drift = buzz_drift
        seeds = np.random.SeedSequence(seed).spawn(8 + len(EFFECTS))
        rg = lambda i: np.random.default_rng(seeds[i])
        self.ph = rg(0).uniform(0, TAU, 8)
        self.chans = []
        for c in range(2):
            r = rg(3 + c * 2)
            r2 = rg(4 + c * 2)
            self.chans.append(dict(
                hiss=Continuous(r, sr, H, shape_hiss(sr)) if lv["hiss"] > 0 else None,
                bass=Continuous(r, sr, H, shape_bass) if lv["bass"] > 0 else None,
                crackle=Crackle(r2, sr, lv["crackle"]) if lv["crackle"] > 0 else None,
            ))
        self.extras = Extras(seeds[8:], sr, total_s, lv, H)
        self.fw = min(15734.0, 0.42 * sr)
        base = float(buzz_hz) if buzz_hz else 2.0 * mains
        self.base = min(max(base, 20.0), 1000.0)
        self.nh = max(3, int(min(2400.0, 0.45 * sr) // (self.base * 1.5)))
        ref = np.sqrt(sum(k ** -1.6 for k in range(1, 21)))
        hn = np.sqrt(sum(k ** -1.6 for k in range(1, self.nh + 1)))
        self.buzz_comp = ref / hn
        self.buzz_phase = 0.0

    def chunk(self, done):
        sr, H, lv, ph, mains = self.sr, self.H, self.lv, self.ph, self.mains
        fl = lv["flutter"]
        t = (done + np.arange(H)) / sr
        if self.fade_flutter:
            fla = fl * (0.5 + 0.3 * np.sin(TAU * 0.05 * t + ph[2]) + 0.2 * np.sin(TAU * 0.17 * t + ph[5]))
        else:
            fla = fl
        am = 1 + 0.25 * fla * np.sin(TAU * 5.7 * t + ph[0])
        if self.fade_hiss:
            hs = 1 + 0.25 * np.sin(TAU * 0.11 * t + ph[1]) + 0.15 * np.sin(TAU * 0.37 * t + ph[2])
        else:
            hs = 1.0

        shared = np.zeros(H)
        if lv["hum"] > 0:
            p = TAU * mains * t + 3.0 * fla * np.sin(TAU * 0.37 * t + ph[3])
            hum = sum(a * np.sin((k + 1) * p + ph[4] * k) for k, a in enumerate((1.0, 0.7, 0.25, 0.08)))
            hum = hum + 0.4 * np.sin(TAU * 29.97 * t) * (1 + 0.5 * np.sin(TAU * 0.2 * t + ph[5]))
            swell = 0.85 + 0.15 * np.sin(TAU * 0.06 * t + ph[6]) + 0.08 * np.sin(TAU * 0.23 * t + ph[2])
            shared += 0.20 * lv["hum"] / 1.8 * hum * swell
        if lv["buzz"] > 0:
            if self.buzz_drift and lv["buzzpitch"] > 0:
                octs = 0.5 * lv["buzzpitch"] * (0.55 * np.sin(TAU * 0.045 * t + ph[1])
                                                + 0.3 * np.sin(TAU * 0.13 * t + ph[2])
                                                + 0.15 * np.sin(TAU * 0.41 * t + ph[3]))
            else:
                octs = 0.0
            fr = self.base * 2.0 ** octs * (1 + 0.01 * fla * np.sin(TAU * 5.7 * t))
            bp = self.buzz_phase + np.cumsum(TAU * fr / sr)
            self.buzz_phase = float(bp[-1] % TAU)
            buzz = np.zeros(H)
            for k in range(1, self.nh + 1):
                buzz += np.sin(k * bp + ph[k % 8]) / k ** 0.8
            buzz *= 0.35 * self.buzz_comp
            if self.fade_buzz:
                bsw = 0.7 + 0.3 * np.sin(TAU * 0.04 * t + ph[4]) + 0.1 * np.sin(TAU * 0.31 * t + ph[7])
            else:
                bsw = 0.75
            shared += 0.26 * lv["buzz"] * buzz * bsw * am
        if lv["whine"] > 0:
            p = TAU * self.fw * t + 40.0 * fla * np.sin(TAU * 0.5 * t + ph[7])
            a = 0.6 + 0.4 * np.sin(TAU * 0.05 * t + ph[6])
            shared += 0.012 * lv["whine"] * a * np.sin(p)

        ex = self.extras.next(done / sr)
        cols = []
        for ci, ch in enumerate(self.chans):
            x = shared + ex[:, ci]
            if ch["hiss"]:
                x += 0.15 * lv["hiss"] * ch["hiss"].next() * am * hs
            if ch["bass"]:
                x += 0.30 * lv["bass"] * ch["bass"].next() * am
            if ch["crackle"]:
                x += ch["crackle"].next(H)
            cols.append(x)
        return np.stack(cols, axis=1)


def generate(path, minutes, sr=22050, levels=None, mains=60, master=70,
             fade_hiss=False, fade_buzz=False, fade_flutter=False,
             buzz_drift=True, buzz_hz=None,
             progress=None, cancel=None, seed=None):
    lv = {k: 0.0 for k in ALL_KEYS}
    lv.update({k: v for k, v in (levels or {}).items() if k in lv})
    total = max(1, int(round(minutes * 60 * sr)))
    engine = NoiseEngine(total / sr, sr, lv, mains, fade_hiss, fade_buzz, fade_flutter, buzz_drift, buzz_hz, seed)
    gain = (master / 100.0) * 1.2
    done = 0
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        while done < total:
            if cancel is not None and cancel.is_set():
                return False
            n = min(engine.H, total - done)
            pcm = (np.tanh(engine.chunk(done) * gain)[:n] * 32767).astype("<i2")
            wf.writeframes(pcm.tobytes())
            done += n
            if progress:
                progress(done / total)
    return True


class AudioError(Exception):
    pass


def decode_wav(data):
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AudioError("not a RIFF/WAVE file")
    view = memoryview(data)
    pos = 12
    fmt = None
    raw = None
    while pos + 8 <= len(data):
        cid = bytes(view[pos:pos + 4])
        size = struct.unpack_from("<I", data, pos + 4)[0]
        start = pos + 8
        if cid == b"fmt ":
            fmt = bytes(view[start:start + size])
        elif cid == b"data":
            raw = view[start:start + size] if size <= len(data) - start else view[start:]
            break
        pos = start + size + (size & 1)
    if fmt is None or len(fmt) < 16 or raw is None:
        raise AudioError("damaged WAV file")
    tag, ch, sr, _, _, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == 0xFFFE and len(fmt) >= 26:
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if ch < 1 or sr < 1000 or bits % 8 or bits < 8:
        raise AudioError("unsupported WAV layout")
    width = bits // 8
    frames = len(raw) // (width * ch)
    raw = raw[:frames * width * ch]
    if tag == 1 and bits == 8:
        a = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif tag == 1 and bits == 16:
        a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif tag == 1 and bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        a = ((v ^ 0x800000) - 0x800000).astype(np.float32) / 8388608.0
    elif tag == 1 and bits == 32:
        a = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    elif tag == 3 and bits == 32:
        a = np.frombuffer(raw, "<f4").astype(np.float32)
    elif tag == 3 and bits == 64:
        a = np.frombuffer(raw, "<f8").astype(np.float32)
    else:
        raise AudioError(f"unsupported WAV encoding (format {tag}, {bits}-bit)")
    a = np.nan_to_num(a.reshape(-1, ch), nan=0.0, posinf=0.0, neginf=0.0)
    if ch == 1:
        a = np.repeat(a, 2, axis=1)
    elif ch > 2:
        a = a[:, :2]
    return np.ascontiguousarray(a, dtype=np.float32), int(sr)


def decode_with_ffmpeg(path, reason):
    exe = shutil.which("ffmpeg") or shutil.which("ffmpeg", path=str(Path(sys.executable).parent))
    if not exe:
        raise AudioError(
            f"This file isn't a plain WAV ({reason}) and ffmpeg isn't installed. "
            "Install ffmpeg to load MP3, FLAC, OGG, M4A and similar files, or convert the file to WAV first.")
    with tempfile.TemporaryDirectory(prefix="noisifyvhs_") as d:
        out = os.path.join(d, "decoded.wav")
        cmd = [exe, "-v", "error", "-nostdin", "-y", "-i", str(path), "-vn", "-ac", "2",
               "-f", "wav", "-acodec", "pcm_f32le", out]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags)
        if res.returncode != 0 or not os.path.exists(out):
            raise AudioError("ffmpeg could not decode this file. " + res.stderr.strip()[-300:])
        return decode_wav(Path(out).read_bytes())


def read_audio(path):
    data = Path(path).read_bytes()
    try:
        return decode_wav(data)
    except AudioError as e:
        reason = str(e)
    del data
    return decode_with_ffmpeg(path, reason)


def _mag_lp(fc, k):
    return lambda f: 1.0 / np.sqrt(1.0 + (f / fc) ** (2 * k))


def _mag_hp(fc, k):
    return lambda f: 1.0 / np.sqrt(1.0 + (fc / np.maximum(f, 1e-6)) ** (2 * k))


def _mag_bp(lo, hi, k):
    hp, lp = _mag_hp(lo, k), _mag_lp(hi, k)
    return lambda f: hp(f) * lp(f)


def design_fir(mag_fn, sr, taps=FIR_TAPS):
    f = np.fft.rfftfreq(taps, 1.0 / sr)
    h = np.roll(np.fft.irfft(mag_fn(f), taps), taps // 2)
    return h * np.blackman(taps + 1)[:taps]


def fir_apply(x, h):
    n, taps = len(x), len(h)
    nfft = 1 << int(np.ceil(np.log2(n + taps - 1)))
    spec = np.fft.rfft(x, nfft, axis=0) * np.fft.rfft(h, nfft).reshape((-1,) + (1,) * (x.ndim - 1))
    off = taps // 2
    return np.fft.irfft(spec, nfft, axis=0)[off:off + n]


def _delay_read(x, pos):
    i = np.clip(np.floor(pos).astype(np.int64), 1, len(x) - 3)
    f = pos - i
    xm, x0, x1, x2 = x[i - 1], x[i], x[i + 1], x[i + 2]
    a = -0.5 * xm + 1.5 * x0 - 1.5 * x1 + 0.5 * x2
    b = xm - 2.5 * x0 + 2.0 * x1 - 0.5 * x2
    c = -0.5 * xm + 0.5 * x1
    return ((a * f + b) * f + c) * f + x0


def resample(x, sr_in, sr_out):
    if sr_in == sr_out:
        return x
    ratio = sr_in / sr_out
    n_out = int(len(x) / ratio)
    h = design_fir(_mag_lp(0.45 * min(sr_in, sr_out), 8), sr_in, 2048) if sr_out < sr_in else None
    pad = 2048
    block = int(8 * sr_out)
    out = np.zeros((n_out, 2), dtype=np.float32)
    for o0 in range(0, n_out, block):
        o1 = min(n_out, o0 + block)
        p = np.arange(o0, o1) * ratio
        lo = max(0, int(p[0]) - pad)
        hi = min(len(x), int(p[-1]) + pad + 4)
        seg = x[lo:hi].astype(np.float64)
        if h is not None:
            seg = fir_apply(seg, h)
        for c in range(2):
            out[o0:o1, c] = _delay_read(seg[:, c], p - lo)
    return out


def load_audio(path):
    x, sr = read_audio(path)
    trimmed = len(x) > int(MAX_AUDIO_SECONDS * sr)
    if trimmed:
        x = x[:int(MAX_AUDIO_SECONDS * sr)]
    if sr > MAX_AUDIO_RATE:
        x = resample(x, sr, MAX_AUDIO_RATE)
        sr = MAX_AUDIO_RATE
    if len(x) < sr // 10:
        raise AudioError("That audio is too short to process.")
    return np.ascontiguousarray(x, dtype=np.float32), sr, trimmed


def smooth_noise(rng, n, rate, cutoff):
    f = np.fft.rfftfreq(n, 1.0 / rate)
    y = np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) / np.sqrt(1.0 + (f / cutoff) ** 4), n)
    return y / (np.std(y) + 1e-12)


def band_noise(rng, n, rate, lo, hi):
    f = np.fft.rfftfreq(n, 1.0 / rate)
    h = _mag_bp(lo, hi, 2)(f)
    y = np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) * h, n)
    return y / (np.std(y) + 1e-12)


def box_smooth(x, k):
    c = np.concatenate([[0.0], np.cumsum(x)])
    idx = np.arange(len(x))
    lo = np.clip(idx - k // 2, 0, len(x))
    hi = np.clip(idx - k // 2 + k, 0, len(x))
    return (c[hi] - c[lo]) / np.maximum(hi - lo, 1)


class Dips:

    def __init__(self, rng, total_s, per_min):
        n = rng.poisson(per_min * total_s / 60.0)
        self.start = np.sort(rng.uniform(0, total_s, n))
        self.len = rng.uniform(0.02, 0.15, n)
        self.amp = rng.uniform(0.5, 1.0, n)

    def render(self, t0, count, sr):
        env = np.zeros(count)
        t1 = t0 + count / sr
        for i in np.nonzero((self.start < t1) & (self.start + self.len > t0))[0]:
            a = max(0, int((self.start[i] - t0) * sr))
            b = min(count, int((self.start[i] + self.len[i] - t0) * sr) + 1)
            u = np.clip((t0 + np.arange(a, b) / sr - self.start[i]) / self.len[i], 0, 1)
            env[a:b] = np.maximum(env[a:b], self.amp[i] * np.sin(np.pi * u) ** 2)
        return env


class VHSProcessor:

    MARGIN_S = 0.5

    def __init__(self, x, sr, fx, seed):
        self.x = x
        self.sr = sr
        self.n_total = len(x)
        self.total_s = len(x) / sr
        self.fx = {k: float(fx.get(k, 0.0)) for k in FX_KEYS}
        self.margin = int(self.MARGIN_S * sr)
        rng = np.random.default_rng(np.random.SeedSequence([int(seed), 4242]))
        self.frame = max(1, int(round(sr * 0.005)))
        peak, ms = self._scan()
        self.norm = 0.9 / peak if peak > 1e-6 else 1.0
        self.comp = self._compressor(ms)
        self._design_filters()
        nc = int(self.total_s * CONTROL_RATE) + 16
        self.tc = np.arange(nc) / CONTROL_RATE
        self.c_drift = smooth_noise(rng, nc, CONTROL_RATE, 1.0)
        self.c_flut = band_noise(rng, nc, CONTROL_RATE, 4.0, 14.0)
        self.c_muf = smooth_noise(rng, nc, CONTROL_RATE, 0.35)
        self.c_az = smooth_noise(rng, nc, CONTROL_RATE, 0.25)
        self.dips = Dips(rng, self.total_s, 18.0 * self.fx["fx_dips"])
        self.ph = rng.uniform(0, TAU, 6)
        self.sub_tail = None

    def _scan(self):
        F, x = self.frame, self.x
        nf = (len(x) + F - 1) // F
        ms = np.zeros(nf)
        peak = 0.0
        step = F * 20000
        for s0 in range(0, len(x), step):
            blk = x[s0:s0 + step].astype(np.float64)
            peak = max(peak, float(np.abs(blk).max()))
            pad = (-len(blk)) % F
            if pad:
                blk = np.concatenate([blk, np.zeros((pad, 2))])
            ms[s0 // F:s0 // F + len(blk) // F] = (blk ** 2).reshape(-1, F, 2).mean(axis=(1, 2))
        return peak, ms

    def _compressor(self, ms):
        s = self.fx["fx_squash"]
        if s <= 0:
            return None
        thr = -14.0 - 14.0 * s
        ratio = 1.0 + 5.0 * s
        lev = 10.0 * np.log10(ms + 1e-12) + 20.0 * np.log10(self.norm)
        target = (-np.maximum(lev - thr, 0.0) * (1.0 - 1.0 / ratio)).tolist()
        rate = self.sr / self.frame
        a_att = np.exp(-1.0 / (0.008 * rate))
        a_rel = np.exp(-1.0 / (0.3 * rate))
        g = 0.0
        out = np.empty(len(target))
        for i, tg in enumerate(target):
            a = a_att if tg < g else a_rel
            g = a * g + (1.0 - a) * tg
            out[i] = g
        makeup = (1.0 - 1.0 / ratio) * (-thr) * 0.5
        gains = 10.0 ** ((out + makeup) / 20.0)
        times = (np.arange(len(out)) + 0.5) * self.frame / self.sr
        return times, gains

    def _design_filters(self):
        sr = self.sr
        nyq = 0.45 * sr
        fmax = min(18000.0, nyq)
        fc = min(fmax * (3200.0 / fmax) ** self.fx["fx_bw"], nyq)
        fd = min(max(900.0, fc * 0.3), nyq)
        hp = _mag_hp(30.0, 2)
        lp_b, lp_d = _mag_lp(fc, 4), _mag_lp(fd, 3)
        self.h_bright = design_fir(lambda f: hp(f) * lp_b(f), sr)
        self.h_dull = design_fir(lambda f: hp(f) * lp_d(f), sr)
        self.h_bass = design_fir(_mag_lp(140.0, 2), sr)
        self.h_harm = design_fir(_mag_bp(120.0, min(600.0, nyq), 2), sr)
        self.h_sub = design_fir(_mag_lp(70.0, 4), sr)

    def chunk(self, start, n):
        sr, M, fx = self.sr, self.margin, self.fx
        a, b = start - M, start + n + M
        seg = np.zeros((b - a, 2))
        lo, hi = max(a, 0), min(b, self.n_total)
        if hi > lo:
            seg[lo - a:hi - a] = self.x[lo:hi]
        seg *= self.norm
        dry = seg[M:M + n].copy()
        t = np.arange(a, b) / sr
        if self.comp is not None:
            seg *= np.interp(t, self.comp[0], self.comp[1])[:, None]
        if fx["fx_mono"] > 0:
            mid = 0.5 * (seg[:, 0] + seg[:, 1])
            side = 0.5 * (seg[:, 0] - seg[:, 1]) * (1.0 - fx["fx_mono"])
            seg = np.stack([mid + side, mid - side], axis=1)
        seg = self._bass(seg, M, n)
        seg = self._saturate(seg)
        seg = self._tone(seg, t)
        seg = self._modulate(seg, t)
        mix = fx["fx_mix"]
        return dry * (1.0 - mix) + seg[M:M + n] * mix

    def _bass(self, x, M, n):
        s, ss = self.fx["fx_bass"], self.fx["fx_sub"]
        if s <= 0 and ss <= 0:
            return x
        bl = fir_apply(x, self.h_bass)
        out = x.copy()
        if s > 0:
            g = 10.0 ** (14.0 * s / 20.0)
            out += (g - 1.0) * bl
            out += 0.35 * s * fir_apply(np.tanh(5.0 * bl), self.h_harm)
            out *= 1.0 / (1.0 + 0.2 * (g - 1.0))
        if ss > 0:
            out += ss * self._sub(bl.mean(axis=1), M, n)[:, None]
        return out

    def _sub(self, b, M, n):
        sr = self.sr
        env = box_smooth(np.abs(b), max(3, int(0.04 * sr)))
        thr = 0.25 * env
        s = np.where(b > thr, 1, np.where(b < -thr, -1, 0))
        idx = np.where(s != 0, np.arange(len(s)), 0)
        np.maximum.accumulate(idx, out=idx)
        s = s[idx]
        rising = (s[1:] > 0) & (s[:-1] < 0)
        state = np.concatenate([[0], np.cumsum(rising) & 1])
        sub = fir_apply(2.0 * state - 1.0, self.h_sub) * env * 1.11
        K = int(0.1 * sr)
        if self.sub_tail is not None and float(np.dot(self.sub_tail, sub[M - K:M])) < 0:
            sub = -sub
        self.sub_tail = sub[M + n - K:M + n].copy()
        return sub

    def _saturate(self, x):
        s = self.fx["fx_sat"]
        if s <= 0:
            return x
        g = 1.0 + 3.5 * s
        return np.tanh(g * x) / np.sqrt(g)

    def _tone(self, x, t):
        fx = self.fx
        bright = fir_apply(x, self.h_bright)
        dull = fir_apply(x, self.h_dull)
        m = np.zeros(len(x))
        if fx["fx_muffle"] > 0:
            raw = np.interp(t, self.tc, self.c_muf)
            m = fx["fx_muffle"] * np.clip(0.5 + 0.35 * raw, 0.0, 1.0)
        gain = np.ones(len(x))
        if fx["fx_dips"] > 0:
            env = self.dips.render(float(t[0]), len(t), self.sr)
            m = np.maximum(m, env)
            gain = 1.0 - 0.85 * env
        return (bright * (1.0 - m)[:, None] + dull * m[:, None]) * gain[:, None]

    def _modulate(self, x, t):
        fx, sr, ph = self.fx, self.sr, self.ph
        w, f, az = fx["fx_wow"], fx["fx_flutter"], fx["fx_azimuth"]
        if w <= 0 and f <= 0 and az <= 0:
            return x
        d = np.zeros(len(t))
        if w > 0:
            d += w * (0.0011 * np.sin(TAU * 0.47 * t + ph[0])
                      + 0.0004 * np.sin(TAU * 1.13 * t + ph[1])
                      + 0.0005 * np.interp(t, self.tc, self.c_drift))
        if f > 0:
            d += f * (6e-5 * np.sin(TAU * 6.1 * t + ph[2])
                      + 3e-5 * np.sin(TAU * 11.3 * t + ph[3])
                      + 3e-5 * np.interp(t, self.tc, self.c_flut))
        da = d.copy()
        if az > 0:
            da += az * 0.0004 * (0.5 + 0.5 * np.tanh(np.interp(t, self.tc, self.c_az)))
        base = np.arange(len(t), dtype=np.float64)
        out = np.empty_like(x)
        out[:, 0] = _delay_read(x[:, 0], base + d * sr)
        out[:, 1] = _delay_read(x[:, 1], base + da * sr)
        return out


def generate_vhs(path, audio, audio_sr, fx=None, levels=None, mains=60, master=70,
                 fade_hiss=False, fade_buzz=False, fade_flutter=False,
                 buzz_drift=True, buzz_hz=None,
                 progress=None, cancel=None, seed=None):
    lv = {k: 0.0 for k in ALL_KEYS}
    lv.update({k: v for k, v in (levels or {}).items() if k in lv})
    fxv = {k: 0.0 for k in FX_KEYS}
    fxv["fx_mix"] = 1.0
    fxv.update({k: v for k, v in (fx or {}).items() if k in fxv})
    base = int(seed) if seed is not None else int(np.random.SeedSequence().generate_state(1)[0])
    sr = int(audio_sr)
    total = len(audio)
    proc = VHSProcessor(audio, sr, fxv, base)
    noise_mult = 0.35 * fxv["fx_noise"]
    engine = None
    if noise_mult > 0 and any(v > 0 for v in lv.values()):
        engine = NoiseEngine(total / sr, sr, lv, mains, fade_hiss, fade_buzz, fade_flutter, buzz_drift, buzz_hz, base)
    step = sr * 5
    gain = 0.6 + 0.8 * master / 100.0
    done = 0
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        while done < total:
            if cancel is not None and cancel.is_set():
                return False
            n = min(step, total - done)
            mixed = proc.chunk(done, n)
            if engine is not None:
                mixed = mixed + noise_mult * engine.chunk(done)[:n]
            pcm = (np.tanh(mixed * gain) * 32767).astype("<i2")
            wf.writeframes(pcm.tobytes())
            done += n
            if progress:
                progress(done / total)
    return True


def find_player():
    for cmd, args in (("paplay", []), ("aplay", ["-q"]),
                      ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
                      ("play", ["-q"]), ("mpv", ["--no-video", "--really-quiet"])):
        if shutil.which(cmd):
            return [cmd] + args
    return None


def fmt_time(seconds):
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


THEMES = {
    "light": dict(bg="#ffffff", fg="#111111", sub="#666666", field="#f1f1f1", active="#e2e2e2",
                  trough="#dddddd", accent="#222222", link="#0b57d0"),
    "dark": dict(bg="#121212", fg="#f2f2f2", sub="#9a9a9a", field="#262626", active="#363636",
                 trough="#333333", accent="#f2f2f2", link="#7ab4ff"),
}

ABOUT_TEXT = (
    f"{APP} {VERSION}. Developed by EclipseGMD and the MonroeKernelWorks Team (With Claude assistance.)\n\n"
    "Software and code is released under the MIT license (read at: https://opensource.org/license/mit)\n\n"
    "All branding and logos are released under the EWSW 2.0 license (read at: "
    "https://docs.google.com/document/d/1bUab1YLuzB_r3O1kXMcrynpjyL6lATasb4vYSSQ59Vo/edit?usp=sharing)\n\n"
    "SPECIAL THANKS: Avelyn, Adam, DeadeMMC, Cuffy, Ozzy, Butterboy, Echo, Flame, Jesper, "
    "Landon/RDRJMM, Anthoney, Azul, Mittens, Pisaac, Monnie, and Damin."
)


class Scroll(ttk.Frame if tk else object):

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.sb.pack(side="right", fill="y")


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP} {VERSION}")
        root.geometry("680x940")
        root.minsize(620, 720)
        self.style = ttk.Style(root)
        self.style.theme_use("clam")

        self.dark = tk.BooleanVar(value=False)
        self.vars = {k: tk.DoubleVar(value=0) for k in ALL_KEYS}
        self.fx = {k: tk.DoubleVar(value=0) for k in FX_KEYS}
        self.buzzhz = tk.DoubleVar(value=120)
        self.preview_pos = tk.DoubleVar(value=0)
        self.allvars = {**self.vars, **self.fx, "buzzhz": self.buzzhz, "prevpos": self.preview_pos}
        self.fade_hiss = tk.BooleanVar(value=False)
        self.fade_buzz = tk.BooleanVar(value=False)
        self.fade_flutter = tk.BooleanVar(value=False)
        self.drift_on = tk.BooleanVar(value=True)
        self.minutes = tk.IntVar(value=10)
        self.master = tk.DoubleVar(value=70)
        self.sr = tk.StringVar(value="22050")
        self.mains = tk.StringVar(value="60")
        self.preset = tk.StringVar(value="Worn tape")
        self.fx_preset = tk.StringVar(value="Classic 90s VHS")
        self.use_audio = tk.BooleanVar(value=False)
        self.audio_info = tk.StringVar(value=NO_AUDIO_TEXT)
        self.autoplay = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready")
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.player = None
        self.preview_file = None
        self.audio = None
        self.scrolls = []
        self.about = None

        self.logos = {}
        for name in ("light", "dark"):
            self.logos[name] = self._load(f"logo_{name}.png")
        self.mkw = self._load("mkw_logo.png")
        if self.logos["light"]:
            try:
                root.iconphoto(True, self.logos["light"])
            except Exception:
                pass

        self._build()
        self.load_preset()
        self.set_fx_values(FX_PRESETS[self.fx_preset.get()])
        self.apply_theme()
        root.bind_all("<MouseWheel>", self._wheel)
        root.bind_all("<Button-4>", self._wheel)
        root.bind_all("<Button-5>", self._wheel)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    @staticmethod
    def _load(name):
        try:
            return tk.PhotoImage(file=str(HERE / "assets" / name))
        except Exception:
            return None

    def _build(self):
        pad = dict(padx=18)
        top = ttk.Frame(self.root)
        top.pack(fill="x", pady=(12, 4), **pad)
        self.logo = tk.Label(top, text=APP, font=("sans", 24, "bold"), bd=0)
        self.logo.pack(side="left")
        right = ttk.Frame(top)
        right.pack(side="right")
        ttk.Button(right, text="About", command=self.open_about).pack(anchor="e")
        ttk.Checkbutton(right, text="Dark theme", variable=self.dark, command=self.apply_theme).pack(anchor="e", pady=(6, 0))

        row = ttk.Frame(self.root)
        row.pack(fill="x", pady=(8, 4), **pad)
        ttk.Label(row, text="Preset").pack(side="left")
        cb = ttk.Combobox(row, textvariable=self.preset, values=list(PRESETS), state="readonly", width=24)
        cb.pack(side="left", padx=10)
        cb.bind("<<ComboboxSelected>>", self.load_preset)
        ttk.Button(row, text="Surprise me", command=self.surprise).pack(side="left")

        menu = ttk.Frame(self.root)
        menu.pack(fill="x", pady=(6, 2), **pad)
        ttk.Label(menu, text="Fade & drift options", style="Sub.TLabel").pack(anchor="w")
        for text, var in (("Add in and out hissing? (Tape hiss)", self.fade_hiss),
                          ("Add in and out buzzing? (Buzz (ground loop))", self.fade_buzz),
                          ("Add in and out wobble? (Wow & flutter)", self.fade_flutter),
                          ("Let the buzz pitch drift? (Buzz pitch drift)", self.drift_on)):
            ttk.Checkbutton(menu, text=text, variable=var).pack(anchor="w", padx=(8, 0))

        ttk.Label(self.root, text=f"{APP} {VERSION} · MIT License", style="Sub.TLabel").pack(side="bottom", pady=8)
        ttk.Label(self.root, textvariable=self.status, style="Sub.TLabel").pack(side="bottom", anchor="w", **pad)
        self.bar = ttk.Progressbar(self.root, maximum=1.0)
        self.bar.pack(side="bottom", fill="x", pady=(8, 2), **pad)
        btns = ttk.Frame(self.root)
        btns.pack(side="bottom", fill="x", pady=(8, 2), **pad)
        ttk.Button(btns, text="Preview 10 s", command=lambda: self.start("preview")).pack(side="left")
        ttk.Button(btns, text="Generate WAV…", command=lambda: self.start("save")).pack(side="left", padx=8)
        ttk.Button(btns, text="Stop", command=self.stop).pack(side="left")
        opts = ttk.Frame(self.root)
        opts.pack(side="bottom", fill="x", pady=4, **pad)
        ttk.Label(opts, text="Sample rate (noise only)").pack(side="left")
        ttk.Combobox(opts, textvariable=self.sr, values=["22050", "32000", "44100"], state="readonly", width=7).pack(side="left", padx=(6, 16))
        ttk.Label(opts, text="Mains").pack(side="left")
        mc = ttk.Combobox(opts, textvariable=self.mains, values=["50", "60"], state="readonly", width=4)
        mc.pack(side="left", padx=(6, 16))
        mc.bind("<<ComboboxSelected>>", self.on_mains)
        ttk.Checkbutton(opts, text="Play when done", variable=self.autoplay).pack(side="left")
        box = ttk.Frame(self.root)
        box.pack(side="bottom", fill="x", pady=4, **pad)
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text="Master volume", width=24).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Scale(box, from_=10, to=100, variable=self.master).grid(row=0, column=1, sticky="ew", padx=8)
        lab = ttk.Label(box, width=4, anchor="e")
        lab.grid(row=0, column=2)
        self._bind_label(self.master, lab, lambda v: f"{int(round(v))}")
        ttk.Label(box, text="Duration (minutes, noise only)", width=24).grid(row=1, column=0, sticky="w", pady=3)
        self.dur = ttk.Scale(box, from_=1, to=30, command=lambda v: self.minutes.set(int(round(float(v)))))
        self.dur.set(self.minutes.get())
        self.dur.grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Label(box, textvariable=self.minutes, width=4, anchor="e").grid(row=1, column=2)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, pady=6, **pad)
        for title, items in (("Core", CORE), (f"Cackle types ({len(CACKLE)})", CACKLE)):
            sc = Scroll(self.nb)
            self.nb.add(sc, text=title)
            self.scrolls.append(sc)
            self._rows(sc.inner, items)
        self._build_vhs_tab()

    def _build_vhs_tab(self):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text="VHS-ify (experimental)")
        head = ttk.Frame(tab)
        head.pack(fill="x", padx=8, pady=(10, 4))
        ttk.Button(head, text="Load audio…", command=self.pick_audio).pack(side="left")
        ttk.Button(head, text="Remove", command=self.clear_audio).pack(side="left", padx=6)
        ttk.Checkbutton(head, text="Use loaded audio", variable=self.use_audio).pack(side="left", padx=6)
        ttk.Label(tab, textvariable=self.audio_info, style="Sub.TLabel", wraplength=560, justify="left").pack(anchor="w", padx=8)
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=6)
        ttk.Label(row, text="VHS-ify preset").pack(side="left")
        cb = ttk.Combobox(row, textvariable=self.fx_preset, values=list(FX_PRESETS), state="readonly", width=26)
        cb.pack(side="left", padx=10)
        cb.bind("<<ComboboxSelected>>", self.load_fx_preset)
        sc = Scroll(tab)
        sc.pack(fill="both", expand=True)
        self.scrolls.append(sc)
        self._rows(sc.inner, FX_LAYERS + [PREVIEW_POS])

    def _rows(self, parent, items):
        parent.columnconfigure(1, weight=1)
        for i, (k, label) in enumerate(items):
            ttk.Label(parent, text=label, width=32).grid(row=i, column=0, sticky="w", pady=4, padx=(8, 0))
            var = self.allvars[k]
            lo, hi, unit = RANGES.get(k, (0, 100, ""))
            ttk.Scale(parent, from_=lo, to=hi, variable=var).grid(row=i, column=1, sticky="ew", padx=8)
            lab = ttk.Label(parent, width=7, anchor="e")
            lab.grid(row=i, column=2, padx=(0, 8))
            self._bind_label(var, lab, lambda v, u=unit: f"{int(round(v))}{u}")

    @staticmethod
    def _bind_label(var, label, fmt):
        def upd(*_):
            label.configure(text=fmt(var.get()))
        var.trace_add("write", upd)
        upd()

    def _wheel(self, e):
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
        except Exception:
            return
        chain = []
        while w is not None:
            chain.append(w)
            w = getattr(w, "master", None)
        step = -3 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 3
        for sc in self.scrolls:
            if sc in chain:
                sc.canvas.yview_scroll(step, "units")
                return

    def on_mains(self, _=None):
        self.buzzhz.set(2 * int(self.mains.get()))

    def load_preset(self, _=None):
        p = PRESETS[self.preset.get()]
        for k, v in self.vars.items():
            v.set(p.get(k, 0))

    def set_fx_values(self, p):
        for k in FX_KEYS:
            self.fx[k].set(p.get(k, 0))

    def load_fx_preset(self, _=None):
        p = FX_PRESETS[self.fx_preset.get()]
        self.set_fx_values(p)
        if p.get("noise") in PRESETS:
            self.preset.set(p["noise"])
            self.load_preset()

    def surprise(self):
        core = {k for k, _ in CORE}
        extra = [k for k in ALL_KEYS if k not in core]
        on = set(random.sample(extra, 2))
        for k, v in self.vars.items():
            if k in core:
                v.set(random.randint(10, 80))
            else:
                v.set(random.randint(25, 90) if k in on else 0)
        self.buzzhz.set(random.randint(90, 240))
        self.preset.set("Custom (surprise)")
        if self.use_audio.get():
            for k in FX_KEYS:
                self.fx[k].set(random.randint(10, 80))
            self.fx["fx_mix"].set(100)
            self.fx_preset.set("Custom (surprise)")

    def apply_theme(self):
        c = THEMES["dark" if self.dark.get() else "light"]
        s = self.style
        self.root.configure(bg=c["bg"])
        s.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["field"],
                    bordercolor=c["trough"], lightcolor=c["bg"], darkcolor=c["bg"], focuscolor=c["bg"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("Sub.TLabel", background=c["bg"], foreground=c["sub"])
        s.configure("TCheckbutton", background=c["bg"], foreground=c["fg"], indicatorbackground=c["field"],
                    indicatorforeground=c["fg"])
        s.map("TCheckbutton", background=[("active", c["bg"])], indicatorbackground=[("selected", c["accent"])],
              indicatorforeground=[("selected", c["bg"])])
        s.configure("TButton", background=c["field"], foreground=c["fg"], padding=(14, 7), borderwidth=1)
        s.map("TButton", background=[("active", c["active"])])
        s.configure("TScale", background=c["accent"], troughcolor=c["trough"], bordercolor=c["trough"])
        s.configure("TProgressbar", background=c["accent"], troughcolor=c["trough"], bordercolor=c["trough"])
        s.configure("TNotebook", background=c["bg"], bordercolor=c["trough"])
        s.configure("TNotebook.Tab", background=c["field"], foreground=c["fg"], padding=(12, 6))
        s.map("TNotebook.Tab", background=[("selected", c["bg"]), ("active", c["active"])])
        s.configure("Vertical.TScrollbar", background=c["field"], troughcolor=c["bg"], arrowcolor=c["fg"],
                    bordercolor=c["trough"])
        s.configure("TCombobox", background=c["field"], foreground=c["fg"], fieldbackground=c["field"],
                    arrowcolor=c["fg"], selectbackground=c["field"], selectforeground=c["fg"])
        s.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["fg"])])
        for opt, val in (("background", c["field"]), ("foreground", c["fg"]),
                         ("selectBackground", c["accent"]), ("selectForeground", c["bg"])):
            self.root.option_add(f"*TCombobox*Listbox.{opt}", val)
        for sc in self.scrolls:
            sc.canvas.configure(bg=c["bg"])
        img = self.logos["dark" if self.dark.get() else "light"]
        if img:
            self.logo.configure(image=img, text="", bg=c["bg"])
        else:
            self.logo.configure(text=APP, bg=c["bg"], fg=c["fg"])
        self._theme_about()

    def open_about(self):
        if self.about is not None and self.about.winfo_exists():
            self.about.lift()
            self.about.focus_force()
            return
        top = tk.Toplevel(self.root)
        self.about = top
        top.title(f"About {APP}")
        top.transient(self.root)
        top.geometry("620x760")
        top.minsize(520, 560)
        self.about_logo = tk.Label(top, bd=0, text=APP, font=("sans", 22, "bold"))
        self.about_logo.pack(pady=(18, 6))
        self.about_mkw = tk.Label(top, bd=0, image=self.mkw) if self.mkw else tk.Label(top, bd=0, text="MonroeKernelWorks")
        self.about_mkw.pack(pady=(6, 10))
        ttk.Button(top, text="Close", command=top.destroy).pack(side="bottom", pady=12)
        frame = ttk.Frame(top)
        frame.pack(fill="both", expand=True, padx=18)
        sb = ttk.Scrollbar(frame, orient="vertical")
        txt = tk.Text(frame, wrap="word", bd=0, highlightthickness=0, padx=10, pady=8, height=12,
                      font=("sans", 10), cursor="arrow", yscrollcommand=sb.set)
        sb.configure(command=txt.yview)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        self.about_txt = txt
        for i, chunk in enumerate(re.split(r"(https?://[^\s)]+)", ABOUT_TEXT)):
            if chunk.startswith("http"):
                tag = f"link{i}"
                txt.insert("end", chunk, ("link", tag))
                txt.tag_bind(tag, "<Button-1>", lambda e, u=chunk: webbrowser.open(u))
            else:
                txt.insert("end", chunk)
        txt.tag_bind("link", "<Enter>", lambda e: txt.configure(cursor="hand2"))
        txt.tag_bind("link", "<Leave>", lambda e: txt.configure(cursor="arrow"))
        spot = txt.search("SPECIAL THANKS:", "1.0")
        if spot:
            txt.tag_add("bold", spot, f"{spot}+{len('SPECIAL THANKS:')}c")
        txt.configure(state="disabled")
        self._theme_about()

    def _theme_about(self):
        if self.about is None or not self.about.winfo_exists():
            return
        c = THEMES["dark" if self.dark.get() else "light"]
        self.about.configure(bg=c["bg"])
        img = self.logos["dark" if self.dark.get() else "light"]
        if img:
            self.about_logo.configure(image=img, text="", bg=c["bg"])
        else:
            self.about_logo.configure(bg=c["bg"], fg=c["fg"])
        self.about_mkw.configure(bg=c["bg"], fg=c["fg"])
        t = self.about_txt
        t.configure(bg=c["bg"], fg=c["fg"], selectbackground=c["accent"], selectforeground=c["bg"])
        t.tag_configure("link", foreground=c["link"], underline=True)
        t.tag_configure("bold", font=("sans", 10, "bold"))

    def pick_audio(self):
        if self.worker and self.worker.is_alive():
            return
        path = filedialog.askopenfilename(
            title="Load audio",
            filetypes=[("Audio files", "*.wav *.mp3 *.flac *.ogg *.oga *.opus *.m4a *.aac *.wma *.aif *.aiff"),
                       ("All files", "*.*")])
        if not path:
            return
        self.stop_player()
        self.bar["value"] = 0
        self.status.set("Loading audio…")
        self.worker = threading.Thread(target=self._load_work, args=(path,), daemon=True)
        self.worker.start()
        self.root.after(100, self._poll)

    def _load_work(self, path):
        try:
            x, sr, trimmed = load_audio(path)
            self.q.put(("loaded", path, x, sr, trimmed))
        except Exception as e:
            self.q.put(("err", str(e)))

    def clear_audio(self):
        self.audio = None
        self.use_audio.set(False)
        self.audio_info.set(NO_AUDIO_TEXT)

    def start(self, mode):
        if self.worker and self.worker.is_alive():
            return
        use = self.use_audio.get()
        if use and self.audio is None:
            self.status.set("Load an audio file first, or untick 'Use loaded audio'.")
            return
        self.stop_player()
        if mode == "save":
            minutes = self.minutes.get()
            initial = f"{self.audio['stem']}_vhs.wav" if use else f"noisifyvhs_{minutes}min.wav"
            path = filedialog.asksaveasfilename(
                title="Save as", defaultextension=".wav", initialfile=initial, filetypes=[("WAV audio", "*.wav")])
            if not path:
                return
        else:
            minutes = 10 / 60.0
            self._drop_preview()
            fd, path = tempfile.mkstemp(suffix=".wav", prefix="noisifyvhs_")
            os.close(fd)
            self.preview_file = path
        common = dict(levels={k: self.vars[k].get() / 100.0 for k in ALL_KEYS},
                      mains=int(self.mains.get()), master=self.master.get(),
                      fade_hiss=self.fade_hiss.get(), fade_buzz=self.fade_buzz.get(),
                      fade_flutter=self.fade_flutter.get(), buzz_drift=self.drift_on.get(),
                      buzz_hz=self.buzzhz.get())
        if use:
            x, sr = self.audio["x"], self.audio["sr"]
            if mode == "preview":
                span = int(10 * sr)
                s0 = int(self.preview_pos.get() / 100.0 * max(0, len(x) - span))
                x = x[s0:s0 + span]
            args = dict(audio=x, audio_sr=sr, fx={k: self.fx[k].get() / 100.0 for k in FX_KEYS}, **common)
            fn = generate_vhs
        else:
            args = dict(minutes=minutes, sr=int(self.sr.get()), **common)
            fn = generate
        self.cancel.clear()
        self.bar["value"] = 0
        self.status.set("Generating…")
        self.worker = threading.Thread(target=self._work, args=(path, mode, fn, args), daemon=True)
        self.worker.start()
        self.root.after(100, self._poll)

    def _work(self, path, mode, fn, args):
        try:
            ok = fn(path, progress=lambda f: self.q.put(("p", f)), cancel=self.cancel, **args)
            if not ok:
                if os.path.exists(path):
                    os.remove(path)
                self.q.put(("cancel", path))
            else:
                self.q.put(("done", path, mode))
        except Exception as e:
            self.q.put(("err", str(e)))

    def _poll(self):
        while True:
            try:
                msg = self.q.get_nowait()
            except queue.Empty:
                break
            if msg[0] == "p":
                self.bar["value"] = msg[1]
                self.status.set(f"Generating… {int(msg[1] * 100)}%")
            elif msg[0] == "loaded":
                _, path, x, sr, trimmed = msg
                name = Path(path).name
                self.audio = dict(x=x, sr=sr, name=name, stem=Path(path).stem)
                note = " (trimmed to the first 30:00)" if trimmed else ""
                self.audio_info.set(f"Loaded: {name} · {fmt_time(len(x) / sr)} · {sr} Hz{note}. "
                                    "The output is as long as the audio and keeps its sample rate.")
                self.use_audio.set(True)
                self.status.set("Audio loaded. Try Preview 10 s, or Generate WAV…")
            elif msg[0] == "done":
                self.bar["value"] = 1
                self.status.set("Done" if msg[2] == "preview" else f"Saved: {msg[1]}")
                if msg[2] == "preview" or self.autoplay.get():
                    self.play(msg[1])
            elif msg[0] == "cancel":
                self.bar["value"] = 0
                self.status.set("Stopped")
            elif msg[0] == "err":
                self.status.set("Error")
                messagebox.showerror(APP, msg[1])
        if (self.worker and self.worker.is_alive()) or not self.q.empty():
            self.root.after(100, self._poll)

    def play(self, path):
        if os.name == "nt":
            import winsound
            try:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            except RuntimeError:
                pass
            return
        cmd = find_player()
        if not cmd:
            messagebox.showinfo(APP, "No audio player found. Install one with:\n\nsudo apt install alsa-utils pulseaudio-utils\n\n"
                                     "The WAV file was still saved.")
            return
        self.player = subprocess.Popen(cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop_player(self):
        if os.name == "nt":
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
            return
        if self.player and self.player.poll() is None:
            self.player.terminate()
        self.player = None

    def stop(self):
        self.cancel.set()
        self.stop_player()
        if not (self.worker and self.worker.is_alive()):
            self.status.set("Stopped")

    def _drop_preview(self):
        if self.preview_file and os.path.exists(self.preview_file):
            try:
                os.remove(self.preview_file)
            except OSError:
                pass
        self.preview_file = None

    def on_close(self):
        self.cancel.set()
        self.stop_player()
        self._drop_preview()
        self.root.destroy()


class Splash:
    HOLD_MS = 700
    MAX_S = 9.0

    def __init__(self, root, path, on_done):
        self.root = root
        self.path = str(path)
        self.on_done = on_done
        self.finished = False
        self.index = 0
        self.img = None
        self.delays = self._read_delays()
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        try:
            self.win.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.label = tk.Label(self.win, bd=0, highlightthickness=0)
        self.label.pack()
        for seq in ("<Button-1>", "<Key>"):
            self.win.bind(seq, lambda e: self.finish())

    def _read_delays(self):
        with open(self.path, "rb") as fh:
            data = fh.read()
        out = []
        pos = data.find(b"\x21\xf9\x04")
        while pos != -1:
            if data[pos + 7:pos + 8] == b"\x00" and data[pos + 8:pos + 9] in (b"\x2c", b"\x21"):
                out.append(max(20, struct.unpack("<H", data[pos + 4:pos + 6])[0] * 10))
            pos = data.find(b"\x21\xf9\x04", pos + 8)
        if not out:
            raise ValueError("no frames")
        return out

    def start(self):
        self.started = time.monotonic()
        self._show(0)
        w, h = self.img.width(), self.img.height()
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.update_idletasks()
        self.win.deiconify()
        try:
            self.win.focus_force()
        except tk.TclError:
            pass

    def _show(self, i):
        self.img = tk.PhotoImage(file=self.path, format=f"gif -index {i}")
        self.label.configure(image=self.img)

    def run(self):
        self.root.after(self.delays[0], self._next)

    def _next(self):
        if self.finished:
            return
        self.index += 1
        if self.index >= len(self.delays) or time.monotonic() - self.started > self.MAX_S:
            self.root.after(self.HOLD_MS, self.finish)
            return
        t0 = time.monotonic()
        try:
            self._show(self.index)
        except tk.TclError:
            self.finish()
            return
        spent = int((time.monotonic() - t0) * 1000)
        self.root.after(max(1, self.delays[self.index] - spent), self._next)

    def finish(self):
        if self.finished:
            return
        self.finished = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.on_done()


def splash_enabled():
    return (sys.platform.startswith("linux") and not FROZEN
            and not os.environ.get("NOISIFYVHS_NO_SPLASH")
            and (HERE / "assets" / "boot.gif").exists())


def main():
    if tk is None:
        raise SystemExit("tkinter is missing. Install it with:  sudo apt install python3-tk")
    root = tk.Tk()
    splash = None
    if splash_enabled():
        root.withdraw()

        def reveal():
            root.deiconify()
            root.lift()

        try:
            splash = Splash(root, HERE / "assets" / "boot.gif", reveal)
            splash.start()
            root.update()
        except Exception:
            if splash is not None:
                splash.finish()
            else:
                root.deiconify()
            splash = None
    App(root)
    if splash is not None:
        splash.run()
    root.mainloop()


if __name__ == "__main__":
    main()
