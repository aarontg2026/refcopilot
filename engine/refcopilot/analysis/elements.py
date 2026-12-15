"""Which musical elements are playing in each bar.

Without stems we approximate elements with harmonic/percussive frequency bands.
With Demucs stems the same element names map to cleaner sources.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .features import Spectra

# name, label used in marker text, plural?, (component, lo Hz, hi Hz) without stems, (stem, lo, hi) with stems
ELEMENT_SPECS = [
    ("kick", "Kick", False, ("P", 30, 120), ("drums", 30, 120)),
    ("bass", "Bass", False, ("H", 30, 250), ("bass", 20, 400)),
    ("claps", "Claps/snares", True, ("P", 800, 3000), ("drums", 800, 3000)),
    ("hats", "Hats & top loops", True, ("P", 7000, 16000), ("drums", 7000, 16000)),
    ("mids", "Chords/leads", True, ("H", 300, 5000), ("other", 200, 8000)),
    ("vocals", "Vocals", True, None, ("vocals", 100, 8000)),
]

ACTIVE_DROP_DB = {"kick": 10, "bass": 12, "claps": 10, "hats": 12, "mids": 12, "vocals": 15}


@dataclass
class ElementTrack:
    name: str
    label: str
    plural: bool
    bar_db: np.ndarray     # level per bar, dB
    active: np.ndarray     # bool per bar
    present: bool          # appears anywhere in the track


def bar_frames(sp: Spectra, bar_times: np.ndarray, period: float) -> list[tuple[int, int]]:
    starts = sp.frame_of(bar_times)
    ends = sp.frame_of(bar_times + 4 * period)
    return [(int(a), int(max(b, a + 1))) for a, b in zip(starts, ends)]


def per_bar(values: np.ndarray, spans: list[tuple[int, int]], agg=np.mean) -> np.ndarray:
    return np.array([agg(values[a:b]) for a, b in spans])


KICK_TAIL_DB = 12.0  # a kick's own low end decays at least this much by the back of the beat


def element_tracks(sp: Spectra, spans: list[tuple[int, int]],
                   beat_phase: np.ndarray | None = None) -> list[ElementTrack]:
    """beat_phase: position of each frame inside its beat (0..1). Without stems a kick's low tail
    looks like bass, so bass is measured in the back of the beat, and only counts when it hasn't
    decayed like a kick tail would."""
    use_stems = bool(sp.stems)
    mix_db = 10 * np.log10(per_bar((sp.S ** 2).sum(axis=0), spans) + 1e-12)
    mix_ref = np.percentile(mix_db, 90)
    tracks = []
    for name, label, plural, plain, stemmed in ELEMENT_SPECS:
        spec = stemmed if use_stems else plain
        if spec is None:
            continue
        comp_name, lo, hi = spec
        comp = sp.stems.get(comp_name) if use_stems else getattr(sp, comp_name)
        if comp is None:
            continue
        power = sp.band(comp, lo, hi)
        if name == "bass" and not use_stems and beat_phase is not None:
            late = (beat_phase > 0.55) & (beat_phase < 0.95)
            early = beat_phase < 0.25
            late_db = 10 * np.log10(per_bar(np.where(late, power, np.nan), spans, np.nanmean) + 1e-12)
            early_db = 10 * np.log10(per_bar(np.where(early, power, np.nan), spans, np.nanmean) + 1e-12)
            db = np.where(late_db < early_db - KICK_TAIL_DB, late_db - 30, late_db)
        else:
            db = 10 * np.log10(per_bar(power, spans) + 1e-12)
        ref = np.percentile(db, 90)
        present = ref > mix_ref - 30
        active = _hysteresis(db, ref - ACTIVE_DROP_DB[name], margin=3.0) & present
        active = _smooth(active)
        tracks.append(ElementTrack(name, label, plural, db, active, bool(present and active.any())))
    return tracks


def _hysteresis(db: np.ndarray, thr: float, margin: float) -> np.ndarray:
    """On above thr+margin/2, off below thr-margin/2: no flicker for parts hovering at the line."""
    out = np.zeros(len(db), dtype=bool)
    state = bool(db[0] > thr) if len(db) else False
    for i, v in enumerate(db):
        if state and v < thr - margin / 2:
            state = False
        elif not state and v > thr + margin / 2:
            state = True
        out[i] = state
    return out


def _smooth(active: np.ndarray) -> np.ndarray:
    """Remove single-bar blips (fills, crashes) so markers follow real arrangement moves."""
    a = active.copy()
    for i in range(1, len(a) - 1):
        if a[i - 1] == a[i + 1] != a[i]:
            a[i] = a[i - 1]
    return a
