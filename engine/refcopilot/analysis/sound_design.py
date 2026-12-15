"""Sound-design descriptors for each element, measured in the drop(s).

Values are estimates from the mix (or stems if available) and are phrased as
starting points for the producer's own sounds.
"""
from __future__ import annotations

import numpy as np

from .features import Spectra
from .harmony import NOTE_NAMES

EPS = 1e-12


def _db(x):
    return 10 * np.log10(np.asarray(x) + EPS)


def _fold(env: np.ndarray, sp: Spectra, beat_times: np.ndarray, bins: int) -> np.ndarray:
    """Average an envelope over beat phase (bins per beat). Returns dB profile."""
    out = np.zeros(bins)
    cnt = np.zeros(bins)
    if len(beat_times) < 2:
        return out
    step = np.median(np.diff(beat_times))
    for t0, t1 in zip(beat_times[:-1], beat_times[1:]):
        a, b = sp.frame_of(t0), sp.frame_of(t1)
        if b - a < bins or t1 - t0 > 1.5 * step:  # skip gaps between separate drops
            continue
        seg = env[a:b]
        idx = (np.arange(len(seg)) * bins) // len(seg)
        np.add.at(out, idx, seg)
        np.add.at(cnt, idx, 1)
    return _db(out / np.maximum(cnt, 1))


def _decay_ms(env: np.ndarray, sp: Spectra, onsets: np.ndarray, max_ms=600, drop_db=20) -> float:
    vals = []
    for t in onsets:
        a = sp.frame_of(t)
        b = min(len(env), a + int(max_ms / 1000 * sp.sr / sp.hop))
        seg = _db(env[a:b])
        if len(seg) < 3:
            continue
        pk = int(np.argmax(seg[:4]))
        below = np.where(seg[pk:] < seg[pk] - drop_db)[0]
        vals.append((below[0] if len(below) else len(seg) - pk) * sp.hop / sp.sr * 1000)
    return float(np.median(vals)) if vals else 0.0


def _centroid(comp: np.ndarray, sp: Spectra, frames: np.ndarray, lo=0, hi=20000) -> float:
    idx = (sp.freqs >= lo) & (sp.freqs < hi)
    spec = (comp[idx][:, frames] ** 2).mean(axis=1)
    return float((sp.freqs[idx] * spec).sum() / (spec.sum() + EPS))


def _width(sp: Spectra, frames: np.ndarray, lo, hi) -> float:
    """Side/mid energy ratio in dB."""
    idx = (sp.freqs >= lo) & (sp.freqs < hi)
    return float(_db((sp.side[idx][:, frames] ** 2).sum()) - _db((sp.mid[idx][:, frames] ** 2).sum()))


def describe(sp: Spectra, beats: np.ndarray, drop_frames: np.ndarray, drop_beats: np.ndarray) -> dict:
    src = sp.stems
    perc = src.get("drums", sp.P) if src else sp.P
    bassc = src.get("bass", sp.H) if src else sp.H
    mids = src.get("other", sp.H) if src else sp.H
    out: dict[str, dict] = {}
    on_beats = drop_beats
    beat_period = float(np.median(np.diff(beats))) if len(beats) > 1 else 0.5

    # ---------- Kick
    kick_env = sp.band(perc, 30, 120)
    kdecay = _decay_ms(kick_env, sp, on_beats[::2], max_ms=500)  # beats 1 & 3 (no clap on top)
    win = np.concatenate([np.arange(sp.frame_of(t) + 4, sp.frame_of(t) + 13) for t in on_beats[::2]]) \
        if len(on_beats) else drop_frames
    kick_src = src.get("drums", sp.S) if src else sp.S
    win = win[win < kick_src.shape[1]]
    idx = (sp.freqs >= 35) & (sp.freqs < 120)
    spec = (kick_src[idx][:, win] ** 2).mean(axis=1) if len(win) else np.zeros(idx.sum())
    f0 = float(sp.freqs[idx][int(np.argmax(spec))]) if spec.any() else 0.0
    kick = {
        "tail": "short & punchy" if kdecay < 130 else ("medium" if kdecay < 260 else "long & boomy"),
        "decay_ms": round(kdecay),
        "fundamental_hz": round(f0, 1),
        "tuned_to": NOTE_NAMES[int(round(12 * np.log2(f0 / 440) + 69)) % 12] if f0 else None,
    }
    kick["tip"] = (f"Pick kicks with a {kick['tail']} tail, fundamental near {kick['tuned_to']} (~{kick['fundamental_hz']} Hz). "
                   "Tune the kick to the track's key so it sits with the bass.")
    out["kick"] = kick

    # ---------- Bass
    sub = sp.band(bassc, 20, 80)[drop_frames].sum()
    midb = sp.band(bassc, 80, 300)[drop_frames].sum()
    bass_env = sp.band(bassc, 30, 250) if src else sp.band(bassc, 70, 250)  # skip the kick's fundamental
    prof8 = _fold(bass_env, sp, drop_beats, 8)  # 8 bins per beat
    depth = float(prof8.max() - prof8.min())
    first_half = prof8[:4].mean()
    second_half = prof8[4:].mean()
    if second_half - first_half > 3:
        rhythm = "offbeat (bass hits between the kicks)"
    elif depth < 2:
        rhythm = "sustained/rolling"
    else:
        rhythm = "on the beat with movement"
    ratio = float(_db(sub) - _db(midb))
    bass = {
        "weight": "sub-heavy, clean" if ratio > 3 else ("balanced sub + mid-bass" if ratio > -3 else "mid-bass heavy, growly"),
        "sub_vs_mid_db": round(ratio, 1),
        "rhythm": rhythm,
        "sidechain_pump_db": round(depth, 1),
        "sidechained": bool(depth > 4 and int(np.argmin(prof8)) <= 2),
    }
    bass["tip"] = (f"{bass['weight'].capitalize()} bass, {bass['rhythm']}." +
                   (f" Strong sidechain to the kick (~{bass['sidechain_pump_db']} dB duck)." if bass["sidechained"] else ""))
    out["bass"] = bass

    # ---------- Chords / leads
    cen = _centroid(mids, sp, drop_frames, 300, 8000)
    w = _width(sp, drop_frames, 300, 5000)
    mid_env = sp.band(mids, 300, 5000)
    prof16 = _fold(mid_env, sp, drop_beats, 16)
    gate = float(prof16.max() - prof16.min())
    idx = (sp.freqs >= 300) & (sp.freqs < 5000)
    spec = (mids[idx][:, drop_frames] ** 2).mean(axis=1)
    flat = float(np.exp(np.mean(np.log(spec + EPS))) / (np.mean(spec) + EPS))
    cl = {
        "brightness": "bright" if cen > 2200 else ("warm" if cen > 1200 else "dark"),
        "centroid_hz": round(cen),
        "width": "wide" if w > -6 else ("medium" if w > -12 else "narrow/mono"),
        "side_to_mid_db": round(w, 1),
        "envelope": "plucky/gated" if gate > 6 else ("pumping" if gate > 3 else "sustained/pad-like"),
        "texture": "saw-rich / detuned" if flat > 0.25 else "cleaner / fewer harmonics",
    }
    cl["tip"] = (f"Look for {cl['brightness']}, {cl['width']} {cl['envelope']} sounds with a {cl['texture']} character. "
                 + ("Supersaw/unison patches with 5–9 voices will get you close." if cl["width"] == "wide" and "saw" in cl["texture"] else ""))
    out["chords_leads"] = cl

    # ---------- Hats
    hat_env = sp.band(perc, 7000, 16000)
    hprof = _fold(hat_env, sp, drop_beats, 4)  # 16ths
    offbeat = hprof[2] - max(hprof[0], hprof[1], hprof[3])
    hdecay = _decay_ms(hat_env, sp, on_beats + beat_period / 2, max_ms=300, drop_db=15)
    hats = {
        "pattern": "offbeat open hats" if offbeat > 3 else ("16th-note hats/shakers" if hprof.max() - hprof.min() < 3 else "busy top loop"),
        "decay_ms": round(hdecay),
        "brightness_hz": round(_centroid(perc, sp, drop_frames, 5000, 20000)),
    }
    hats["tip"] = f"{hats['pattern'].capitalize()}; decay around {hats['decay_ms']} ms."
    out["hats"] = hats

    # ---------- Claps / snares
    clap_env = sp.band(perc, 800, 3000)
    bar_prof = _fold(clap_env, sp, drop_beats[::4] if len(drop_beats) > 8 else drop_beats, 4)
    on_24 = bar_prof[1] + bar_prof[3] - bar_prof[0] - bar_prof[2]
    cdecay = _decay_ms(clap_env, sp, on_beats[1::2], max_ms=600, drop_db=20)
    claps = {
        "placement": "backbeat (2 & 4)" if on_24 > 2 else "sparse / syncopated",
        "tail_ms": round(cdecay),
        "space": "roomy/reverbed" if cdecay > 250 else "tight/dry",
    }
    claps["tip"] = (f"{claps['space'].capitalize()} clap/snare on the {claps['placement']}."
                    if claps["placement"].startswith("backbeat") else
                    f"{claps['space'].capitalize()} claps/snares, {claps['placement']}.")
    out["claps"] = claps

    # ---------- Mix overall
    out["mix"] = {
        "low_end_width_db": round(_width(sp, drop_frames, 20, 150), 1),
        "overall_width_db": round(_width(sp, drop_frames, 150, 16000), 1),
        "low_end": "mono below ~150 Hz" if _width(sp, drop_frames, 20, 150) < -15 else "some stereo in the lows",
    }
    return out
