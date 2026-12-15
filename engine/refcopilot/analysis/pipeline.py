"""End-to-end analysis of a reference track."""
from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Callable

import numpy as np

from ..audio_io import ReferenceAudio
from . import harmony, melody, sound_design, stems as stems_mod
from .elements import bar_frames, element_tracks
from .features import compute_spectra
from .rhythm import estimate_grid
from .structure import segment

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]


def analyse(audio: ReferenceAudio, progress: Progress = lambda p, m: None, use_stems: bool = True,
            bpm_hint: float | None = None) -> dict:
    t_start = time.time()
    raw_stems = None
    if use_stems and stems_mod.demucs_available():
        progress(0.05, "Separating stems (Demucs)…")
        raw_stems = stems_mod.separate(audio)

    progress(0.2, "Computing spectra…")
    sp = compute_spectra(audio, raw_stems)

    progress(0.35, "Finding tempo and downbeats…")
    grid = estimate_grid(sp, audio.duration, bpm_hint=bpm_hint)
    bar_times = grid.bar_times(audio.duration)
    if len(bar_times) < 8:
        raise ValueError("Couldn't find at least 8 bars. Is the audio long enough and rhythmic?")
    spans = bar_frames(sp, bar_times, grid.period)

    progress(0.45, "Mapping the arrangement…")
    phase = ((sp.times - grid.first_downbeat) / grid.period) % 1.0
    tracks = element_tracks(sp, spans, beat_phase=phase)
    struct = segment(sp, spans, tracks)

    drop_bars = np.zeros(len(spans), dtype=bool)
    for s in struct.sections:
        if s.label.startswith("Drop"):
            drop_bars[s.start_bar:s.end_bar] = True
    drop_frames = np.concatenate([np.arange(a, b) for (a, b), d in zip(spans, drop_bars) if d])
    drop_beats = np.array([t for i, bt in enumerate(bar_times) if drop_bars[i]
                           for t in bt + np.arange(4) * grid.period])

    progress(0.55, "Describing the sound design…")
    sound = sound_design.describe(sp, grid.beats, drop_frames, drop_beats)

    progress(0.65, "Reading the harmony…")
    half_times = np.sort(np.concatenate([bar_times, bar_times + 2 * grid.period]))
    half_spans = bar_frames(sp, half_times, grid.period / 2)
    drop_half = np.repeat(drop_bars, 2)
    key = harmony.detect_key(sp)
    harm = harmony.analyse(sp, half_spans, drop_half, key, sound)
    key = harm.key  # harmony may settle a relative major/minor ambiguity

    progress(0.75, "Studying the lead melody…")
    drop_spans = [(spans[s.start_bar][0], spans[s.end_bar - 1][1])
                  for s in struct.sections if s.label.startswith("Drop")]
    mel_src = sp.stems.get("other", sp.H) if sp.stems else sp.H
    mel = melody.analyse(mel_src, sp.freqs, sp.hop / sp.sr, grid.period, drop_spans, key, harm.ideas)

    progress(0.95, "Writing the report…")
    first_drop_bar = next((s.start_bar for s in struct.sections if s.label.startswith("Drop")), 0)
    result = {
        "name": audio.name,
        "duration_s": round(audio.duration, 2),
        "used_stems": bool(raw_stems),
        "tempo": {"bpm": grid.bpm, "confidence": round(grid.confidence, 2),
                  "first_downbeat_s": round(grid.first_downbeat, 3)},
        "key": {"name": key.name, "confidence": round(key.confidence, 2)},
        "bars": len(spans),
        "sections": [{"label": s.label, "start_bar": s.start_bar, "bars": s.bars,
                      "elements": s.elements, "loudness_db": round(s.loudness_db, 1)} for s in struct.sections],
        "markers": [{"bar": m.bar, "beat": m.bar * 4, "name": m.name, "detail": m.detail, "kind": m.kind}
                    for m in struct.markers],
        "elements": {t.name: {"label": t.label, "active_bars": t.active.astype(int).tolist()}
                     for t in tracks if t.present},
        "sound_design": sound,
        "harmony": {
            "style": harm.style,
            "ideas": [asdict(i) for i in harm.ideas],
        },
        "melody": {
            "found": mel.found,
            "stats": {k: v for k, v in mel.stats.items() if not k.startswith("_")},
            "sketches": [[asdict(n) for n in sk] for sk in mel.sketches],
        },
        "placement": {"first_drop_bar": first_drop_bar},
        "analysis_seconds": round(time.time() - t_start, 1),
    }
    # Embeddings for matching against the user's sample library (kept in memory with the job).
    result["_drum_hits"] = _drum_hits(audio, sp, grid, drop_beats, raw_stems)
    progress(1.0, "Done")
    return result


def _drum_hits(audio: ReferenceAudio, sp, grid, drop_beats: np.ndarray, raw_stems) -> dict:
    """Short excerpts' *features* (not audio) of the reference drums, for library matching."""
    from ..library.features import hit_features, loop_features

    y = raw_stems["drums"] if raw_stems else _percussive_audio(audio)
    sr = audio.sr
    if not len(drop_beats):
        return {}
    half = grid.period / 2

    def windows(times, length):
        return [y[int(t * sr): int((t + length) * sr)] for t in times if int((t + length) * sr) < len(y)]

    beats_1_3 = drop_beats[0::2]
    beats_2_4 = drop_beats[1::2]
    offbeats = drop_beats + half
    kick = windows(beats_1_3, 0.25)
    if not raw_stems:  # HPSS strips a kick's body, so cut kicks from the full mix instead
        y_mix = audio.mono
        kick_mix = [y_mix[int(t * sr): int((t + 0.25) * sr)] for t in beats_1_3 if int((t + 0.25) * sr) < len(y_mix)]
    else:
        kick_mix = kick
    clap_on = windows(beats_2_4, 0.25)
    hats = windows(offbeats, 0.12)
    hits = {}
    if kick:
        hits["kick"] = hit_features(np.mean(kick_mix, axis=0), sr, "kick").tolist()
    if clap_on and kick:
        n = min(len(clap_on[0]), len(kick[0]))
        # Spectral subtraction: (kick + clap) on 2/4 minus kick alone on 1/3 ≈ clap.
        hits["clap"] = hit_features(np.mean(clap_on, axis=0)[:n], sr, "clap",
                                    subtract=np.mean(kick, axis=0)[:n]).tolist()
    if hats:
        hits["hat"] = hit_features(np.mean(hats, axis=0), sr, "hat").tolist()
    t0 = drop_beats[0]
    loop = y[int(t0 * sr): int((t0 + 16 * grid.period) * sr)]
    if len(loop) > sr:
        hits["top_loop"] = loop_features(loop, sr, highpass=True).tolist()
    return hits


def _percussive_audio(audio: ReferenceAudio) -> np.ndarray:
    import librosa
    return librosa.effects.percussive(audio.mono, margin=2.0)
