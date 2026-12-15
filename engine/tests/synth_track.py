"""Builds a synthetic EDM track with a known arrangement, for testing the analysis."""
from __future__ import annotations

import numpy as np
import scipy.signal
import soundfile as sf

SR = 44100
BPM = 128
BEAT = 60 / BPM
BAR = 4 * BEAT
LEAD_IN = 0.3  # seconds of silence before bar 1
CHORDS = [(57, "min"), (53, "maj"), (60, "maj"), (55, "maj")]  # Am F C G (roots as MIDI)

# (label, start bar, bars, elements)
ARRANGEMENT = [
    ("Intro", 0, 16, {"kick", "hats"}),
    ("Breakdown", 16, 16, {"chords"}),
    ("Build-up", 32, 8, {"chords", "riser", "claps"}),
    ("Drop", 40, 16, {"kick", "bass", "claps", "hats", "chords", "lead"}),
    ("Breakdown", 56, 8, {"chords"}),
    ("Drop", 64, 16, {"kick", "bass", "claps", "hats", "chords", "lead"}),
    ("Outro", 80, 8, {"kick", "hats"}),
]
LEAD = [(0, 69, 0.5), (0.75, 72, 0.5), (1.5, 76, 1.0), (3, 74, 0.5), (4, 72, 0.75), (5, 71, 0.5), (6, 69, 1.5),
        (8, 76, 0.5), (8.75, 77, 0.5), (9.5, 76, 0.5), (10.5, 72, 1.0), (12, 74, 0.5), (13, 71, 0.5), (14, 67, 1.5)]


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def env(n, decay):
    return np.exp(-np.arange(n) / (decay * SR))


def kick():
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    f = 50 + 120 * np.exp(-t / 0.03)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(n, 0.12)


def noise_hit(lo, hi, decay, length):
    n = int(length * SR)
    sos = scipy.signal.butter(4, [lo, hi] if hi else lo, btype="band" if hi else "high", fs=SR, output="sos")
    return scipy.signal.sosfilt(sos, np.random.default_rng(1).standard_normal(n)) * env(n, decay)


def saw(freq, n, detune=0.0):
    t = np.arange(n) / SR
    out = np.zeros(n)
    for d in ((-detune, 0, detune) if detune else (0,)):
        f = freq * (1 + d)
        out += 2 * ((t * f) % 1.0) - 1
    return out / (3 if detune else 1)


def build(path: str):
    total_bars = max(s + b for _, s, b, _ in ARRANGEMENT)
    n = int((LEAD_IN + total_bars * BAR + 1) * SR)
    L = np.zeros(n)
    R = np.zeros(n)
    K, C, H = kick(), noise_hit(900, 3000, 0.06, 0.25), noise_hit(8000, None, 0.02, 0.08)
    lp = scipy.signal.butter(2, 400, fs=SR, output="sos")

    def add(sig, t, gain=1.0, pan=0.0):
        a = int((LEAD_IN + t) * SR)
        b = min(n, a + len(sig))
        L[a:b] += sig[: b - a] * gain * (1 - pan)
        R[a:b] += sig[: b - a] * gain * (1 + pan)

    for _, start, bars, els in ARRANGEMENT:
        for bar in range(start, start + bars):
            t_bar = bar * BAR
            root, q = CHORDS[(bar // 2) % 4]  # chord every 2 bars
            third = 3 if q == "min" else 4
            for beat in range(4):
                tb = t_bar + beat * BEAT
                if "kick" in els:
                    add(K, tb, 0.9)
                if "hats" in els:
                    add(H, tb + BEAT / 2, 0.25, pan=0.2)
                if "claps" in els and (beat in (1, 3) or ("riser" in els and bar >= start + 6)):
                    add(C, tb, 0.35)
                if "bass" in els:
                    note = saw(hz(root - 24), int(BEAT / 2 * SR))
                    note = scipy.signal.sosfilt(lp, note) * env(len(note), 0.25)
                    add(note, tb + BEAT / 2, 0.5)
            if "chords" in els:
                nlen = int(BAR * SR)
                stab = sum(saw(hz(root + iv), nlen, detune=0.006) for iv in (0, third, 7, 12)) / 4
                stab = scipy.signal.sosfilt(scipy.signal.butter(2, 3000, fs=SR, output="sos"), stab)
                gain = 0.22 if "kick" in els else 0.3
                add(stab, t_bar, gain, pan=-0.3)
                add(np.roll(stab, 300), t_bar, gain, pan=0.3)
            if "riser" in els:
                nlen = int(BAR * SR)
                rise = noise_hit(2000, None, 10.0, BAR) * np.linspace((bar - start) / 8, (bar - start + 1) / 8, nlen)
                add(rise, t_bar, 0.15)
            if "lead" in els and (bar - start) % 4 == 0:
                for beat_off, m, dur in LEAD:
                    nlen = int(dur * BEAT * SR)
                    note = saw(hz(m), nlen, detune=0.003) * env(nlen, 0.4)
                    add(note, t_bar + beat_off * BEAT, 0.25)
    y = np.stack([L, R], axis=1)
    y /= np.abs(y).max() * 1.05
    sf.write(path, y, SR)
    return path


if __name__ == "__main__":
    import sys
    build(sys.argv[1] if len(sys.argv) > 1 else "synth_reference.wav")
