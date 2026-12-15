"""Tempo, beat grid and downbeats.

Electronic music is produced on a fixed grid, so after tracking beats we fit a single
straight grid (period + offset). That grid is what Live's tempo and locators need.
"""
from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np

from .features import Spectra


@dataclass
class BeatGrid:
    bpm: float
    period: float          # seconds per beat
    first_downbeat: float  # seconds; maps to bar 1 in Live
    beats: np.ndarray      # all beat times (s) from first_downbeat - k*period >= 0 to the end
    confidence: float

    def beat_index(self, t: float) -> float:
        """Live beat position (0 = bar 1) of a time in the reference."""
        return (t - self.first_downbeat) / self.period

    def time_of_beat(self, b: float) -> float:
        return self.first_downbeat + b * self.period

    def bar_times(self, duration: float) -> np.ndarray:
        """Start time of each full bar from the first downbeat."""
        n = int((duration - self.first_downbeat) / (4 * self.period))
        return self.first_downbeat + np.arange(n) * 4 * self.period


def _fold_tempo(bpm: float, lo: float, hi: float) -> float:
    while bpm < lo:
        bpm *= 2
    while bpm >= hi:
        bpm /= 2
    return bpm


def estimate_grid(sp: Spectra, duration: float, bpm_range: tuple[float, float] = (85.0, 180.0),
                  bpm_hint: float | None = None) -> BeatGrid:
    env = sp.onset_env
    if bpm_hint:
        bpm0 = bpm_hint
    else:
        bpm0 = float(librosa.feature.tempo(onset_envelope=env, sr=sp.sr, hop_length=sp.hop, start_bpm=125)[0])
        bpm0 = _fold_tempo(bpm0, *bpm_range)
    period, offset, conf = _comb_fit(env, sp, bpm0)  # tempo from all onsets
    bpm = 60.0 / period
    if abs(bpm - round(bpm)) < 0.15:
        bpm = float(round(bpm))
    else:
        bpm = round(bpm, 2)
    period = 60.0 / bpm
    # Phase: prefer the kick (low-band onsets) when it's clearly periodic, so offbeat hats
    # can't drag the grid half a beat late.
    low_mag, _, low_off = _comb_fit(sp.low_onset_env, sp, bpm, span=0.0)
    full_mag, _, full_off = _comb_fit(env, sp, bpm, span=0.0)
    low_strength = low_mag / (np.abs(sp.low_onset_env - sp.low_onset_env.mean()).sum() + 1e-9)
    offset = low_off if low_strength > 0.15 else full_off

    grid = offset + np.arange(int((duration - offset) / period) + 1) * period
    downbeat_phase = _downbeat_phase(sp, grid)
    first_db = float(grid[downbeat_phase])
    # Fill beats before the first downbeat so pickups still have positions.
    beats = first_db + np.arange(-int(first_db / period), int((duration - first_db) / period) + 1) * period
    return BeatGrid(bpm=bpm, period=period, first_downbeat=first_db, beats=beats, confidence=conf)


def _downbeat_phase(sp: Spectra, grid: np.ndarray) -> int:
    """Pick which of the first 4 beats is beat 1 of the bar.

    Downbeats are where things change: chords move, elements enter, crashes hit.
    Score each phase by the harmonic + energy change landing on it.
    """
    frames = sp.frame_of(grid)
    if len(frames) < 16:
        return 0
    chroma = librosa.feature.chroma_stft(S=sp.H ** 2, sr=sp.sr)
    chroma_b = librosa.util.sync(chroma, frames, aggregate=np.mean, pad=False)
    rms_b = librosa.util.sync(librosa.amplitude_to_db(sp.S.mean(axis=0, keepdims=True) + 1e-9), frames,
                              aggregate=np.mean, pad=False)[0]
    low_b = librosa.util.sync(sp.band(sp.P, 30, 120)[None], frames, aggregate=np.max, pad=False)[0]
    chroma_change = np.r_[0, np.linalg.norm(np.diff(chroma_b, axis=1), axis=0)]
    energy_change = np.r_[0, np.abs(np.diff(rms_b))]
    low_norm = low_b / (low_b.max() + 1e-9)

    def z(x):
        return (x - x.mean()) / (x.std() + 1e-9)

    score = z(chroma_change) + 0.7 * z(energy_change) + 0.3 * z(low_norm)
    n = len(score) - len(score) % 4
    per_phase = score[:n].reshape(-1, 4).mean(axis=0)
    return int(np.argmax(per_phase))


def _comb_fit(env: np.ndarray, sp: Spectra, bpm0: float, span: float = 0.03, step: float = 0.005):
    """Fit a constant-tempo grid to the onset envelope.

    For each candidate tempo, the onset envelope's Fourier component at the beat frequency
    tells us how well a grid fits (magnitude) and where it sits (phase). Searching finely
    avoids the frame-quantised tempo drift of a plain beat tracker.
    """
    t = librosa.frames_to_time(np.arange(len(env)), sr=sp.sr, hop_length=sp.hop)
    e = env - np.convolve(env, np.ones(64) / 64, mode="same")
    e = np.maximum(e, 0)
    bpms = np.arange(bpm0 * (1 - span), bpm0 * (1 + span) + step / 2, step) if span else np.array([bpm0])
    best = (0.0, 60 / bpm0, 0.0)  # (magnitude, period, offset)
    mags = []
    for chunk in np.array_split(bpms, max(1, len(bpms) // 64)):
        freqs = chunk / 60.0
        comps = np.exp(-2j * np.pi * np.outer(freqs, t)) @ e
        for f, c in zip(freqs, comps):
            mags.append(abs(c))
            if abs(c) > best[0]:
                period = 1 / f
                offset = (-np.angle(c) / (2 * np.pi)) * period % period
                best = (abs(c), period, offset)
    mags = np.array(mags)
    conf = float(np.clip((best[0] / (np.median(mags) + 1e-9) - 1) / 2, 0, 1)) if span else 1.0
    if not span:
        return best[0], best[1], best[2]
    return best[1], best[2], conf
