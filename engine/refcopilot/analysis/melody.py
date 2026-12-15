"""Lead-melody *statistics* and new melody sketches that share them.

The reference melody is reduced to distributions (intervals, rhythm positions, range,
note lengths). Sketches are sampled from those distributions over a *new* chord idea and
rejected if they come too close to the reference (shared interval runs / rhythm bars).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import librosa
import numpy as np
import scipy.ndimage
import scipy.signal

from .harmony import ChordIdea, Key, midi_name



@dataclass
class Note:
    pitch: int
    start: float   # beats from phrase start
    dur: float     # beats


@dataclass
class MelodyReport:
    found: bool
    stats: dict
    sketches: list[list[Note]] = field(default_factory=list)
    _ref_notes: list[Note] = field(default_factory=list, repr=False)  # internal only, never exported


def _salience(M: np.ndarray, freqs: np.ndarray, pitches: np.ndarray, n_harm: int = 5) -> np.ndarray:
    """Harmonic-sum pitch salience per frame (pitches x frames)."""
    out = np.zeros((len(pitches), M.shape[1]), dtype=np.float32)
    f0s = librosa.midi_to_hz(pitches)
    for h in range(1, n_harm + 1):
        fh = f0s * h
        idx = np.interp(fh, freqs, np.arange(len(freqs)))
        lo = np.clip(np.floor(idx).astype(int), 0, len(freqs) - 2)
        frac = (idx - lo)[:, None]
        out += (0.8 ** (h - 1)) * ((1 - frac) * M[lo] + frac * M[lo + 1])
    return out


def extract_notes(M: np.ndarray, freqs: np.ndarray, frame_s: float, beat_period: float) -> list[Note]:
    """Lead line from a harmonic magnitude spectrogram excerpt.

    Sustained pads/chords are removed first (subtract a running per-bin median over half a
    bar), so what's left is what moves: the lead. Then the strongest pitch per frame wins.
    """
    band = (freqs > 120) & (freqs < 5000)
    Mb = M[band]
    width = max(3, int(2 * beat_period / frame_s) | 1)
    sustained = scipy.ndimage.median_filter(Mb, size=(1, width), mode="nearest")
    moving = np.maximum(Mb - sustained, 0)
    pitches = np.arange(55, 97)
    sal = _salience(moving, freqs[band], pitches)
    best = sal.argmax(axis=0)
    strength = sal.max(axis=0)
    voiced = strength > 0.3 * np.percentile(strength, 95)
    midi = np.where(voiced, pitches[best], -1)
    # Median-smooth pitch to kill single-frame octave jumps.
    midi = scipy.signal.medfilt(midi, 5).astype(int)
    notes, cur, start = [], -1, 0
    for i, m in enumerate(list(midi) + [-1]):
        if m != cur:
            if cur > 0 and (i - start) * frame_s >= 0.08:
                notes.append((cur, start * frame_s, (i - start) * frame_s))
            cur, start = m, i
    sixteenth = beat_period / 4
    out = []
    for p, s, d in notes:
        sb = round(s / sixteenth) / 4
        db = max(0.25, round(d / sixteenth) / 4)
        if out and out[-1].pitch == int(p) and abs(out[-1].start + out[-1].dur - sb) < 0.01:
            out[-1].dur += db  # merge re-triggered tracking of the same held note
        else:
            out.append(Note(int(p), sb, db))
    return out


def compute_stats(notes: list[Note]) -> dict:
    pitches = [n.pitch for n in notes]
    ivs = [b - a for a, b in zip(pitches, pitches[1:])]
    ivs = [i for i in ivs if abs(i) <= 12]
    total_beats = (notes[-1].start + notes[-1].dur - notes[0].start) if notes else 1
    pos = Counter(int(round(n.start * 4)) % 16 for n in notes)
    steps = sum(1 for i in ivs if 1 <= abs(i) <= 2)
    leaps = sum(1 for i in ivs if abs(i) >= 5)
    repeats = sum(1 for i in ivs if i == 0)
    offgrid = sum(v for k, v in pos.items() if k % 2 == 1)
    n = max(1, len(ivs))
    first_half = np.mean(pitches[: len(pitches) // 2]) if pitches else 0
    second_half = np.mean(pitches[len(pitches) // 2:]) if pitches else 0
    return {
        "notes_per_bar": round(len(notes) / max(1, total_beats / 4), 1),
        "range": f"{midi_name(min(pitches))}–{midi_name(max(pitches))}" if pitches else None,
        "range_semitones": (max(pitches) - min(pitches)) if pitches else 0,
        "steps_pct": round(100 * steps / n),
        "leaps_pct": round(100 * leaps / n),
        "repeated_notes_pct": round(100 * repeats / n),
        "common_intervals": [f"{'+' if i > 0 else ''}{i}" for i, _ in Counter(ivs).most_common(5)],
        "syncopation_pct": round(100 * offgrid / max(1, len(notes))),
        "typical_note_length_beats": float(np.median([x.dur for x in notes])) if notes else 0.0,
        "contour": "rising" if second_half - first_half > 1.5 else ("falling" if first_half - second_half > 1.5 else "arching/level"),
        "_interval_hist": dict(Counter(ivs)),
        "_pos_hist": {k: v for k, v in pos.items()},
    }


def _ngrams(seq, n):
    return {tuple(seq[i:i + n]) for i in range(len(seq) - n + 1)}


def too_similar(sketch: list[Note], ref: list[Note]) -> bool:
    if len(ref) < 5:
        return False
    sk_iv = [b.pitch - a.pitch for a, b in zip(sketch, sketch[1:])]
    ref_iv = [b.pitch - a.pitch for a, b in zip(ref, ref[1:])]
    if _ngrams(sk_iv, 4) & _ngrams(ref_iv, 4):  # 5 notes with the same shape = too close
        return True
    sk_rhythm = {tuple(round((n.start % 4) * 4) for n in sketch if int(n.start // 4) == b) for b in range(4)}
    ref_rhythm = {tuple(round((n.start % 4) * 4) for n in ref if int(n.start // 4) == b) for b in range(64)}
    shared = {r for r in sk_rhythm & ref_rhythm if len(r) >= 4}
    return len(shared) >= 2


def generate(stats: dict, idea: ChordIdea, key: Key, ref: list[Note], bars: int = 4,
             seed: int = 0, attempts: int = 300) -> list[Note] | None:
    rng = np.random.default_rng(seed)
    scale = set(key.scale)
    hist = stats.get("_interval_hist") or {0: 1, 2: 3, -2: 3, 1: 1, -1: 1, 3: 2, -3: 2, 5: 1, -5: 1}
    ivs = np.array(list(map(int, hist.keys())))
    w = np.array(list(hist.values()), dtype=float)
    w /= w.sum()
    pos_hist = stats.get("_pos_hist") or {0: 4, 2: 2, 4: 3, 6: 2, 8: 4, 10: 2, 12: 3, 14: 2}
    pos_p = np.array([pos_hist.get(i, pos_hist.get(str(i), 0)) for i in range(16)], dtype=float) + 0.05
    density = max(2.0, min(12.0, stats.get("notes_per_bar", 6)))
    pos_p = np.clip(pos_p / pos_p.sum() * density, 0, 0.95)
    lo_hi = (72 - 7, 72 + max(7, min(19, stats.get("range_semitones", 12))) - 7)

    for _ in range(attempts):
        notes: list[Note] = []
        for bar in range(bars):
            chord = idea.voicings[int(bar / idea.bars_per_chord) % len(idea.voicings)] if idea.voicings else []
            chord_pcs = {n % 12 for n in chord[1:]}
            onsets = [p for p in range(16) if rng.random() < pos_p[p]] or [0]
            for p in onsets:
                if not notes:
                    pitch = min((x for x in range(lo_hi[0], lo_hi[1]) if x % 12 in chord_pcs), default=72,
                                key=lambda x: abs(x - 72))
                else:
                    pitch = notes[-1].pitch + int(rng.choice(ivs, p=w))
                    if pitch % 12 not in scale:
                        pitch += 1 if (pitch + 1) % 12 in scale else -1
                    if p in (0, 8) and pitch % 12 not in chord_pcs:  # strong beats land on chord tones
                        pitch = min((x for x in range(pitch - 2, pitch + 3) if x % 12 in chord_pcs), default=pitch,
                                    key=lambda x: abs(x - pitch))
                    pitch = int(np.clip(pitch, *lo_hi))
                notes.append(Note(pitch, bar * 4 + p / 4, 0.25))
        for a, b in zip(notes, notes[1:]):
            a.dur = max(0.25, min(b.start - a.start, stats.get("typical_note_length_beats", 0.5) * 2))
        if notes:
            notes[-1].dur = max(0.25, min(bars * 4 - notes[-1].start, 1.0))
        if len(notes) >= 4 and not too_similar(notes, ref):
            return notes
    return None


def analyse(M: np.ndarray, freqs: np.ndarray, frame_s: float, beat_period: float,
            drop_frames: list[tuple[int, int]], key: Key, ideas: list[ChordIdea]) -> MelodyReport:
    """M: harmonic magnitude spectrogram (or the 'other' stem); drop_frames: (start, end) spans."""
    notes: list[Note] = []
    for a, b in drop_frames:
        b = min(b, a + int(32 * beat_period / frame_s))  # 8 bars per drop is plenty
        if b - a < int(2 / frame_s):
            continue
        offset_beats = (np.ceil((notes[-1].start + notes[-1].dur) / 4) * 4 + 4) if notes else 0
        for n in extract_notes(M[:, a:b], freqs, frame_s, beat_period):
            n.start += offset_beats
            notes.append(n)
    found = len(notes) >= 8
    stats = compute_stats(notes) if found else {}
    report = MelodyReport(found=found, stats=stats, _ref_notes=notes)
    for i, idea in enumerate(ideas):
        sk = generate(stats, idea, key, notes, seed=i)
        if sk:
            report.sketches.append(sk)
    return report
