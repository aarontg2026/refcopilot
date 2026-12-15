"""Shared spectral features, computed once per reference track."""
from __future__ import annotations

from dataclasses import dataclass, field

import librosa
import numpy as np

from ..audio_io import ReferenceAudio

N_FFT = 2048
HOP = 512


@dataclass
class Spectra:
    sr: int
    hop: int
    freqs: np.ndarray          # (bins,)
    times: np.ndarray          # (frames,)
    S: np.ndarray              # magnitude of the mono mix
    H: np.ndarray              # harmonic part
    P: np.ndarray              # percussive part
    side: np.ndarray           # magnitude of (L-R)/2
    mid: np.ndarray            # magnitude of (L+R)/2
    onset_env: np.ndarray
    low_onset_env: np.ndarray  # onsets below 200 Hz: kicks, which define the beat in dance music
    stems: dict[str, np.ndarray] = field(default_factory=dict)  # optional demucs stem magnitudes

    def band(self, comp: np.ndarray, lo: float, hi: float) -> np.ndarray:
        """Per-frame power of `comp` between lo and hi Hz."""
        idx = (self.freqs >= lo) & (self.freqs < hi)
        return (comp[idx] ** 2).sum(axis=0)

    def frame_of(self, t: float | np.ndarray) -> np.ndarray:
        return np.clip(np.round(np.asarray(t) * self.sr / self.hop).astype(int), 0, self.S.shape[1] - 1)


def compute_spectra(audio: ReferenceAudio, stems: dict[str, np.ndarray] | None = None) -> Spectra:
    y = audio.mono
    sr = audio.sr
    D = librosa.stft(y, n_fft=N_FFT, hop_length=HOP)
    S = np.abs(D).astype(np.float32)
    H, P = librosa.decompose.hpss(S, margin=1.0)
    left, right = audio.stereo
    side = np.abs(librosa.stft((left - right) / 2, n_fft=N_FFT, hop_length=HOP)).astype(np.float32)
    mid = np.abs(librosa.stft((left + right) / 2, n_fft=N_FFT, hop_length=HOP)).astype(np.float32)
    onset_env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(S, ref=np.max), sr=sr, hop_length=HOP)
    low = S[librosa.fft_frequencies(sr=sr, n_fft=N_FFT) < 200]
    low_onset_env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(low, ref=np.max), sr=sr, hop_length=HOP)
    stem_mags = {}
    for name, sig in (stems or {}).items():
        stem_mags[name] = np.abs(librosa.stft(sig, n_fft=N_FFT, hop_length=HOP)).astype(np.float32)[:, : S.shape[1]]
    return Spectra(
        sr=sr,
        hop=HOP,
        freqs=librosa.fft_frequencies(sr=sr, n_fft=N_FFT),
        times=librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=HOP),
        S=S,
        H=H.astype(np.float32),
        P=P.astype(np.float32),
        side=side,
        mid=mid,
        onset_env=onset_env,
        low_onset_env=low_onset_env,
        stems=stem_mags,
    )
