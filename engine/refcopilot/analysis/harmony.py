"""Key, harmonic style, and *new* chord progressions + voicings in that style.

By design the reference's exact progression is only used to describe its style. Every
suggestion is checked so it is not the same loop (or a rotation of it).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import librosa
import numpy as np

from .elements import per_bar
from .features import Spectra

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]

# Roman numerals -> (semitones above tonic, quality)
NUMERALS = {
    "I": (0, "maj"), "ii": (2, "min"), "iii": (4, "min"), "IV": (5, "maj"), "V": (7, "maj"), "vi": (9, "min"),
    "i": (0, "min"), "III": (3, "maj"), "iv": (5, "min"), "v": (7, "min"), "VI": (8, "maj"), "VII": (10, "maj"),
    "bVII": (10, "maj"), "II": (2, "maj"),
}
PROGRESSIONS = {
    "minor": [["i", "VI", "III", "VII"], ["i", "iv", "VI", "V"], ["VI", "VII", "i", "i"], ["i", "VII", "VI", "VII"],
              ["iv", "VI", "i", "VII"], ["i", "III", "VII", "iv"], ["VI", "iv", "i", "VII"], ["i", "v", "VI", "iv"],
              ["i", "VI", "iv", "VII"], ["iv", "i", "VII", "VI"], ["VI", "III", "VII", "i"], ["i", "iv", "VII", "III"],
              ["i", "VII", "iv", "VI"], ["VI", "VII", "III", "i"]],
    "major": [["I", "V", "vi", "IV"], ["vi", "IV", "I", "V"], ["I", "vi", "IV", "V"], ["IV", "V", "vi", "I"],
              ["I", "iii", "vi", "IV"], ["IV", "I", "V", "vi"], ["ii", "IV", "I", "V"], ["I", "IV", "vi", "V"],
              ["vi", "V", "IV", "V"], ["I", "bVII", "IV", "I"], ["IV", "vi", "V", "I"], ["I", "V", "IV", "IV"]],
}


@dataclass
class Key:
    tonic: int  # pitch class
    mode: str   # "major" | "minor"
    confidence: float

    @property
    def name(self) -> str:
        return f"{NOTE_NAMES[self.tonic]} {self.mode}"

    @property
    def scale(self) -> list[int]:
        steps = MAJOR_SCALE if self.mode == "major" else MINOR_SCALE
        return [(self.tonic + s) % 12 for s in steps]


@dataclass
class ChordIdea:
    numerals: list[str]
    chord_names: list[str]
    bars_per_chord: float
    voicing_style: str
    voicings: list[list[int]]       # MIDI notes per chord (bass note first)
    why: str


@dataclass
class HarmonyReport:
    key: Key
    style: dict
    ideas: list[ChordIdea] = field(default_factory=list)
    reference_numerals: list[str] = field(default_factory=list, repr=False)  # internal only, never exported


def detect_key(sp: Spectra) -> Key:
    chroma = librosa.feature.chroma_stft(S=sp.H ** 2, sr=sp.sr).mean(axis=1)
    scores = []
    for mode, prof in (("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)):
        for t in range(12):
            scores.append((np.corrcoef(chroma, np.roll(prof, t))[0, 1], t, mode))
    scores.sort(reverse=True)
    best = scores[0]
    # Relative keys (A minor / C major) share notes; the profiles alone often can't tell them
    # apart. The bass usually sits on the tonic, so let the bass line decide between the two.
    rel = (best[1] + 9) % 12 if best[2] == "major" else (best[1] + 3) % 12
    rel_mode = "minor" if best[2] == "major" else "major"
    rel_score = next(s for s in scores if s[1] == rel and s[2] == rel_mode)
    bass = librosa.feature.chroma_stft(S=(sp.H * (sp.freqs[:, None] < 200)) ** 2, sr=sp.sr).mean(axis=1)
    if best[0] - rel_score[0] < 0.15 and bass[rel] > bass[best[1]] * 1.15:
        best, rel_score = rel_score, best
    others = [s for s in scores if s is not best]
    return Key(tonic=best[1], mode=best[2], confidence=float(np.clip((best[0] - others[0][0]) * 5, 0, 1)))


def _chord_templates():
    names, temps = [], []
    for root in range(12):
        for q, ivs in (("maj", (0, 4, 7)), ("min", (0, 3, 7))):
            v = np.zeros(12)
            v[[(root + i) % 12 for i in ivs]] = 1
            v[root] += 0.3
            names.append((root, q))
            temps.append(v / np.linalg.norm(v))
    return names, np.array(temps)


def _numeral(root: int, quality: str, key: Key) -> str:
    deg = (root - key.tonic) % 12
    for num, (semi, q) in NUMERALS.items():
        if semi == deg and q == quality and num != "bVII":
            return num
    base = NOTE_NAMES[root]
    return f"{base}{'m' if quality == 'min' else ''}"  # out-of-key chord: keep the name


def chord_name(root: int, quality: str) -> str:
    return NOTE_NAMES[root % 12] + ("m" if quality == "min" else "")


def analyse(sp: Spectra, spans_half_bars, drop_mask_half: np.ndarray, key: Key, sound: dict) -> HarmonyReport:
    """spans_half_bars: frame spans of half bars; drop_mask_half marks half-bars inside drops."""
    chroma = librosa.feature.chroma_stft(S=(sp.H * (sp.freqs[:, None] > 100)) ** 2, sr=sp.sr)
    bass_chroma = librosa.feature.chroma_stft(S=(sp.H * (sp.freqs[:, None] < 250)) ** 2, sr=sp.sr)
    names, temps = _chord_templates()
    seq = []
    for (a, b) in spans_half_bars:
        c = chroma[:, a:b].mean(axis=1)
        bc = bass_chroma[:, a:b].mean(axis=1)
        if c.sum() < 1e-6:
            seq.append(None)
            continue
        c = c / (np.linalg.norm(c) + 1e-9)
        score = temps @ c + 0.25 * np.array([bc[r] / (bc.max() + 1e-9) for r, _ in names])
        seq.append(names[int(np.argmax(score))])

    focus = [s for s, m in zip(seq, drop_mask_half) if m and s] or [s for s in seq if s]
    # Harmonic rhythm: how often the chord changes, in bars.
    bars_per_chord = _harmonic_rhythm(focus)
    step = int(bars_per_chord * 2)
    per_chord = focus[::step] if step else focus
    loop_chords = _find_loop(per_chord)
    if loop_chords:
        first_root, first_q = loop_chords[0]
        rel_tonic = (key.tonic + 9) % 12 if key.mode == "major" else (key.tonic + 3) % 12
        if first_root == rel_tonic and first_q == ("min" if key.mode == "major" else "maj"):
            # Loops usually start on the tonic: Am-F-C-G is A minor, not C major.
            key = Key(tonic=rel_tonic, mode="minor" if key.mode == "major" else "major", confidence=key.confidence)
    numerals = [_numeral(r, q, key) for r, q in per_chord]
    loop = [_numeral(r, q, key) for r, q in loop_chords]
    counts = Counter(q for _, q in focus)
    flavour = []
    if any(n in loop for n in ("VI", "VII", "III")) and key.mode == "minor":
        flavour.append("epic-minor movement (VI / VII / III around i)")
    if "IV" in loop and "V" in loop:
        flavour.append("classic pop/anthem cadence (IV–V)")
    if counts.get("min", 0) > counts.get("maj", 0):
        flavour.append("mostly minor colours")
    else:
        flavour.append("mostly major colours")

    style = {
        "key": key.name,
        "harmonic_rhythm": {0.5: "a chord every half bar", 1.0: "a chord every bar", 2.0: "a chord every 2 bars"}[bars_per_chord],
        "loop_length_chords": len(loop),
        "flavour": flavour,
        "voicing_hint": _voicing_hint(sound),
    }
    report = HarmonyReport(key=key, style=style, reference_numerals=loop)
    report.ideas = suggest_progressions(key, loop, bars_per_chord, sound)
    return report


def _harmonic_rhythm(focus: list) -> float:
    """Largest chord length (in bars) at which most chord changes land on its boundaries.
    Counting where changes fall is robust to the odd misread chord."""
    change_at = [i for i in range(1, len(focus)) if focus[i] != focus[i - 1]]
    if not change_at:
        return 2.0
    for bars in (4.0, 2.0, 1.0):
        step = int(bars * 2)
        if sum(1 for i in change_at if i % step == 0) / len(change_at) >= 0.7:
            return bars
    return 0.5


def _find_loop(numerals: list) -> list:
    """Shortest repeating cycle (2, 4 or 8 chords) that best explains the sequence."""
    if not numerals:
        return []
    best, best_score = numerals[:4], -1.0
    for n in (4, 8, 2):
        if len(numerals) < n:
            continue
        cycles = [tuple(numerals[i:i + n]) for i in range(0, len(numerals) - n + 1, n)]
        top, cnt = Counter(cycles).most_common(1)[0]
        score = cnt / len(cycles) + (0.1 if n == 4 else 0)
        if score > best_score:
            best, best_score = list(top), score
    return best


def _voicing_hint(sound: dict) -> str:
    mids = sound.get("chords_leads", {})
    if mids.get("width") == "wide" and mids.get("brightness") == "bright":
        return "open"
    if mids.get("envelope") == "plucky/gated":
        return "close"
    return "add9"


def _dedupe(seq: list[str]) -> list[str]:
    out = [x for i, x in enumerate(seq) if i == 0 or x != seq[i - 1]]
    if len(out) > 1 and out[0] == out[-1]:
        out = out[:-1]  # cyclic loop: last chord rolls into the first
    return out


def _edit_distance(a: list[str], b: list[str]) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[-1]


def too_close(prog: list[str], ref: list[str], max_edits: int = 1) -> bool:
    """True if `prog` is within `max_edits` chord edits of any rotation/window of the cyclic `ref`.
    Chord detection can misread, add or drop a chord, so an exact-match test isn't enough."""
    ref, prog = _dedupe(ref), _dedupe(prog)
    if not ref or not prog:
        return False
    n = len(prog)
    ext = ref * (n // len(ref) + 3)
    for start in range(len(ref)):
        for length in (n - 1, n, n + 1):
            if length > 0 and _edit_distance(prog, ext[start:start + length]) <= max_edits:
                return True
    return False


def suggest_progressions(key: Key, ref_loop: list[str], bars_per_chord: float, sound: dict,
                         n: int = 3) -> list[ChordIdea]:
    pool = PROGRESSIONS[key.mode]
    ref_set = set(ref_loop)
    ranked = []
    for prog in pool:
        if too_close(prog, ref_loop):
            continue  # never hand back the reference's own loop (or a near-copy of it)
        overlap = len(set(prog) & ref_set)
        ranked.append((overlap, prog))
    ranked.sort(key=lambda x: -x[0])
    chosen: list[tuple[int, list[str]]] = []
    for overlap, prog in ranked:  # keep ideas distinct from each other too
        if all(not (too_close(prog, other) or too_close(other, prog)) for _, other in chosen):
            chosen.append((overlap, prog))
        if len(chosen) == n:
            break
    style = _voicing_hint(sound)
    ideas = []
    for overlap, prog in chosen:
        roots_q = [((key.tonic + NUMERALS[p][0]) % 12, NUMERALS[p][1]) for p in prog]
        voicings = voice(roots_q, style)
        why = (f"Uses {overlap} of the same chord functions as the reference, in a different order, "
               "so it keeps the mood without copying the progression."
               if overlap else "Same key and harmonic rhythm, different movement.")
        ideas.append(ChordIdea(prog, [chord_name(r, q) for r, q in roots_q], bars_per_chord, style, voicings, why))
    return ideas


def voice(chords: list[tuple[int, str]], style: str) -> list[list[int]]:
    """Voice-led voicings. Bass note (octave 2) first, then the upper structure."""
    out, prev_upper = [], None
    for root, q in chords:
        third = 3 if q == "min" else 4
        bass = 36 + root  # C2..B2
        if style == "open":
            # root–5th low, 3rd + octave up top: the wide "anthem" stack
            upper_pcs = [root, (root + 7) % 12, (root + third) % 12, root]
            base = [48, 55, 64, 72]
        elif style == "add9":
            upper_pcs = [root, (root + 2) % 12, (root + third) % 12, (root + 7) % 12]  # R 9 3 5 cluster
            base = [60, 62, 64, 67]
        else:  # close triads
            upper_pcs = [root, (root + third) % 12, (root + 7) % 12]
            base = [60, 64, 67]
        candidates = []
        if style == "open":
            r = 48 + (root - 48) % 12  # root in C3..B3
            shape = [0, 7, 12 + third, 19]  # R 5 3 5: wide, no clashing low thirds
            candidates = [[r + o + s for s in shape] for o in (-12, 0) if r + o >= 43]
        for shift in range(len(upper_pcs) if style != "open" else 0):  # inversions
            pcs = upper_pcs[shift:] + upper_pcs[:shift]
            notes, last = [], base[0] - 1
            for pc in pcs:
                n = last + 1 + ((pc - (last + 1)) % 12)
                notes.append(n)
                last = n
            candidates.append(notes)
        if prev_upper is None:
            center = np.mean(base)
            upper = min(candidates, key=lambda c: abs(np.mean(c) - center))
        else:
            upper = min(candidates, key=lambda c: sum(abs(a - b) for a, b in zip(sorted(c), sorted(prev_upper))))
        prev_upper = upper
        out.append([bass] + upper)
    return out


def midi_name(n: int) -> str:
    return f"{NOTE_NAMES[n % 12]}{n // 12 - 1}"
