"""Timbre features shared by library samples and reference drum hits.

Hand-crafted features (mel-band shape + envelope) keep this dependency-light. The
`kind` decides which frequency range matters, so a kick is compared on its body and
a hat on its top end. Swap in CLAP embeddings later behind the same functions.
"""
from __future__ import annotations

import librosa
import numpy as np

N_MELS = 40
FMIN, FMAX = 30, 16000
BANDS = {  # which mel bands count for each kind of hit
    "kick": (20, 400),  # above this, a kick cut from a mix is mostly other instruments
    "clap": (300, 12000),
    "snare": (150, 12000),
    "hat": (3000, 16000),
    "perc": (150, 12000),
}
# Log-spaced band centres: even resolution per octave, so kicks/subs get as much detail as hats.
MEL_FREQS = np.geomspace(FMIN, FMAX, N_MELS)
N_FFT = 4096
HIT_DIMS = N_MELS + 3
LOOP_DIMS = N_MELS + 2


_FB_CACHE: dict[int, np.ndarray] = {}


def _filterbank(sr: int) -> np.ndarray:
    """Triangular filters on a log-frequency axis (bands x fft bins)."""
    if sr not in _FB_CACHE:
        fft_f = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
        edges = np.geomspace(FMIN / 1.1, FMAX * 1.1, N_MELS + 2)
        fb = np.zeros((N_MELS, len(fft_f)))
        for i in range(N_MELS):
            lo, c, hi = edges[i], edges[i + 1], edges[i + 2]
            up = (fft_f - lo) / (c - lo)
            down = (hi - fft_f) / (hi - c)
            fb[i] = np.maximum(0, np.minimum(up, down))
            if fb[i].sum() == 0:  # band narrower than an FFT bin: use the nearest bin
                fb[i, int(np.argmin(np.abs(fft_f - c)))] = 1.0
            fb[i] /= fb[i].sum()
        _FB_CACHE[sr] = fb
    return _FB_CACHE[sr]


def _mel(y: np.ndarray, sr: int) -> np.ndarray:
    if len(y) < N_FFT:
        y = np.pad(y, (0, N_FFT - len(y)))
    P = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=256)) ** 2
    return _filterbank(sr) @ P


def hit_features(y: np.ndarray, sr: int, kind: str, subtract: np.ndarray | None = None) -> np.ndarray:
    """[mel shape (0 dB = loudest band, masked to kind's range) ..., log decay, log attack, log centroid]."""
    if len(y) < 2048:
        y = np.pad(y, (0, 2048 - len(y)))
    M = _mel(y, sr)
    if subtract is not None:
        M = np.maximum(M - _mel(subtract, sr)[:, : M.shape[1]], 1e-10)
    # Keep only what's moving: whatever is steady across the window (a pad, a held bass note
    # in the mix) is removed per band, so a hit cut from a full mix compares with a clean one-shot.
    M = np.maximum(M - M.min(axis=1, keepdims=True), 1e-10)
    lo, hi = BANDS.get(kind, BANDS["perc"])
    mask = (MEL_FREQS >= lo) & (MEL_FREQS <= hi)
    shape = librosa.power_to_db(M.mean(axis=1) + 1e-10)
    shape = shape - shape[mask].max()
    shape = np.where(mask, np.maximum(shape, -60), -60)
    env = M[mask].sum(axis=0)
    env_db = librosa.power_to_db(env + 1e-10)
    pk = int(np.argmax(env_db))
    below = np.where(env_db[pk:] < env_db[pk] - 20)[0]
    decay = (below[0] if len(below) else len(env_db) - pk) * 256 / sr
    attack = pk * 256 / sr
    spec = M.mean(axis=1)
    centroid = float((MEL_FREQS * spec * mask).sum() / ((spec * mask).sum() + 1e-12))
    return np.concatenate([shape / 10.0, [np.log(decay + 0.005), np.log(attack + 0.002) / 2, np.log(centroid + 1)]])


def loop_features(y: np.ndarray, sr: int, highpass: bool = True) -> np.ndarray:
    y = y[: sr * 8]
    if highpass:
        y = librosa.effects.preemphasis(y, coef=0.97)
    M = _mel(y, sr)
    shape = librosa.power_to_db(M.mean(axis=1) + 1e-10)
    shape = np.maximum(shape - shape.max(), -60)
    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    density = len(onsets) / max(1e-3, len(y) / sr)
    flux = float(np.mean(librosa.onset.onset_strength(S=librosa.power_to_db(M), sr=sr)))
    return np.concatenate([shape / 10.0, [np.log(density + 0.1), np.log(flux + 0.1)]])
