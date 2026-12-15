"""Sections, section labels and arrangement events -> Live locators."""
from __future__ import annotations

from dataclasses import dataclass, field

import librosa
import numpy as np

from .elements import ElementTrack, per_bar
from .features import Spectra

PHRASE = 4  # bars


@dataclass
class Section:
    label: str
    start_bar: int
    end_bar: int  # exclusive
    loudness_db: float
    elements: list[str]

    @property
    def bars(self) -> int:
        return self.end_bar - self.start_bar


@dataclass
class Marker:
    bar: int
    name: str           # short locator name shown in Live
    detail: str         # longer description for the plugin UI
    kind: str           # "section" | "event"


@dataclass
class Structure:
    sections: list[Section]
    markers: list[Marker]
    phrase_offset: int
    bar_loudness: np.ndarray = field(repr=False)


def _bar_feature_matrix(sp: Spectra, spans, tracks: list[ElementTrack]) -> np.ndarray:
    chroma = librosa.feature.chroma_stft(S=sp.H ** 2, sr=sp.sr)
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(librosa.feature.melspectrogram(S=sp.S ** 2, sr=sp.sr)),
                                n_mfcc=13)
    feats = [np.stack([per_bar(c, spans) for c in chroma]),
             np.stack([per_bar(m, spans) for m in mfcc]),
             np.stack([t.bar_db for t in tracks]) / 3.0,  # element levels matter most for arrangement moves
             np.stack([t.active.astype(float) * 3 for t in tracks])]
    F = np.concatenate(feats, axis=0).T  # bars x dims
    return (F - F.mean(axis=0)) / (F.std(axis=0) + 1e-9)


def _novelty(F: np.ndarray, width: int = PHRASE) -> np.ndarray:
    n = len(F)
    nov = np.zeros(n)
    for b in range(1, n):
        lo, hi = max(0, b - width), min(n, b + width)
        nov[b] = np.linalg.norm(F[lo:b].mean(axis=0) - F[b:hi].mean(axis=0))
    return nov


def segment(sp: Spectra, spans, tracks: list[ElementTrack]) -> Structure:
    n_bars = len(spans)
    loud = 10 * np.log10(per_bar((sp.S ** 2).sum(axis=0), spans) + 1e-12)
    F = _bar_feature_matrix(sp, spans, tracks)
    nov = _novelty(F)

    # Phrases in produced music start every 4/8 bars; find which bar offset they're on.
    offset = int(np.argmax([nov[o::PHRASE].sum() / max(1, len(nov[o::PHRASE])) for o in range(PHRASE)]))
    cand = np.arange(offset if offset else PHRASE, n_bars, PHRASE)
    cand = cand[cand < n_bars - 1]

    changed = {b for b in cand if any(t.active[b] != t.active[b - 1] for t in tracks if t.present)}
    vals = nov[cand] if len(cand) else np.array([0.0])
    thr = np.median(vals) + 0.35 * vals.std()
    bounds = [0]
    for i, b in enumerate(cand):
        prev_v = nov[cand[i - 1]] if i > 0 else 0
        next_v = nov[cand[i + 1]] if i + 1 < len(cand) else 0
        is_peak = nov[b] >= prev_v and nov[b] >= next_v
        strong = nov[b] > thr and (is_peak or b in changed)
        if strong and b - bounds[-1] >= PHRASE:
            bounds.append(int(b))
    bounds.append(n_bars)

    sections = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        els = [t.name for t in tracks if t.present and t.active[a:b].mean() >= 0.5]
        sections.append(Section("", a, b, float(np.mean(loud[a:b])), els))
    highs = 10 * np.log10(per_bar(sp.band(sp.S, 4000, 16000), spans) + 1e-12)
    _label(sections, loud, highs)
    markers = _markers(sections, tracks, offset, n_bars)
    return Structure(sections=sections, markers=markers, phrase_offset=offset, bar_loudness=loud)


def _label(sections: list[Section], loud: np.ndarray, highs: np.ndarray) -> None:
    if not sections:
        return
    peak = max(s.loudness_db for s in sections)
    has = lambda s, e: e in s.elements  # noqa: E731
    for i, s in enumerate(sections):
        full = has(s, "kick") and has(s, "bass")
        if full and s.loudness_db >= peak - 2.5:
            s.label = "Drop"
    if not any(s.label == "Drop" for s in sections):
        max(sections, key=lambda s: s.loudness_db).label = "Drop"

    for i, s in enumerate(sections):
        if s.label:
            continue
        nxt = sections[i + 1] if i + 1 < len(sections) else None
        seg = loud[s.start_bar:s.end_bar]
        hseg = highs[s.start_bar:s.end_bar]
        slope = np.polyfit(np.arange(len(seg)), seg, 1)[0] if len(seg) > 1 else 0.0
        hslope = np.polyfit(np.arange(len(hseg)), hseg, 1)[0] if len(hseg) > 1 else 0.0
        if nxt is not None and nxt.label == "Drop" and s.bars <= 16 and (hslope > 0.4 or slope > 0.6):
            s.label = "Build-up"
        elif i == 0:
            s.label = "Intro"
        elif i == len(sections) - 1 and s.loudness_db < peak - 1.5:
            s.label = "Outro"
        elif not has(s, "kick"):
            s.label = "Breakdown"
        else:
            s.label = "Groove"

    counts: dict[str, int] = {}
    totals = {lbl: sum(1 for s in sections if s.label == lbl) for lbl in {s.label for s in sections}}
    for s in sections:
        if totals[s.label] > 1:
            counts[s.label] = counts.get(s.label, 0) + 1
            s.label = f"{s.label} {counts[s.label]}"


def _join(labels: list[str]) -> str:
    labels = [labels[0]] + [lbl.lower() for lbl in labels[1:]]
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " + " + labels[-1]


def _clauses(parts: list[str]) -> str:
    """'A come in', 'B drop out' -> 'A come in; b drop out'."""
    return "; ".join([parts[0]] + [p[0].lower() + p[1:] for p in parts[1:]])


def _describe_change(entering: list[ElementTrack], leaving: list[ElementTrack],
                     remaining: list[ElementTrack]) -> list[str]:
    parts = []
    if entering:
        names = [t.label for t in entering]
        verb = "comes in" if len(names) == 1 and not entering[0].plural else "come in"
        if names == ["Hats & top loops"]:
            verb = "start"
        parts.append(f"{_join(names)} {verb}")
    if leaving:
        stayed = [t for t in remaining if t not in entering]
        if not remaining:
            parts.append("Everything drops out")
        elif len(stayed) == 1 and len(leaving) >= 2 and not entering:
            parts.append(f"Everything drops out except {stayed[0].label.lower()}")
        else:
            names = [t.label for t in leaving]
            verb = "drops out" if len(names) == 1 and not leaving[0].plural else "drop out"
            parts.append(f"{_join(names)} {verb}")
    return parts


def _markers(sections: list[Section], tracks: list[ElementTrack], offset: int, n_bars: int) -> list[Marker]:
    present = [t for t in tracks if t.present]
    section_starts = {s.start_bar: s for s in sections}

    def state(bar_lo: int, bar_hi: int) -> dict[str, bool]:
        return {t.name: bool(t.active[bar_lo:bar_hi].mean() >= 0.5) for t in present}

    markers = []
    phrase_starts = sorted(set([0] + list(range(offset, n_bars, PHRASE)) + list(section_starts)))
    prev = None
    for idx, b in enumerate(phrase_starts):
        nxt = phrase_starts[idx + 1] if idx + 1 < len(phrase_starts) else n_bars
        cur = state(b, nxt)
        entering = [t for t in present if prev is not None and cur[t.name] and not prev[t.name]]
        leaving = [t for t in present if prev is not None and prev[t.name] and not cur[t.name]]
        remaining = [t for t in present if cur[t.name]]
        changes = _describe_change(entering, leaving, remaining)
        if b in section_starts:
            s = section_starts[b]
            if prev is None:
                playing = [t.label for t in remaining]
                detail = f"{s.bars} bars. Starts with {_join(playing).lower()}." if playing else f"{s.bars} bars."
            else:
                detail = f"{s.bars} bars. " + (_clauses(changes) + "." if changes else "Same elements, new part.")
            short = s.label + (f" – {changes[0]}" if changes else "")
            markers.append(Marker(b, short, detail, "section"))
        elif changes:
            markers.append(Marker(b, _clauses(changes), _clauses(changes) + ".", "event"))
        prev = cur
    return markers
