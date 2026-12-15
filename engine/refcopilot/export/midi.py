"""Standard MIDI File with tempo, locator markers, chord ideas and melody sketches.

Drag it into Live's arrangement (or any DAW). Only *new* material is written: chord ideas
and melody sketches are generated, never the reference's transcription.
"""
from __future__ import annotations

import os
import re

import mido

TPB = 480


def _abs_to_delta(events):
    events = [(int(round(t)), m) for t, m in events]
    events.sort(key=lambda e: (e[0], 0 if e[1].type == "note_off" else 1))
    out, last = [], 0
    for t, msg in events:
        out.append(msg.copy(time=t - last))
        last = t
    return out


def build_midi(result: dict, path: str, include_markers: bool = True) -> str:
    mf = mido.MidiFile(ticks_per_beat=TPB, type=1)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name", name="Reference map", time=0))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(result["tempo"]["bpm"]), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    if include_markers:
        events = [(m["beat"] * TPB, mido.MetaMessage("marker", text=_ascii(m["name"]))) for m in result["markers"]]
        meta.extend(_abs_to_delta(events))
    mf.tracks.append(meta)

    start_beat = result["placement"]["first_drop_bar"] * 4
    for n, idea in enumerate(result["harmony"]["ideas"], 1):
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=_ascii(f"Chord idea {n}: {' '.join(idea['chord_names'])}"), time=0))
        ev = []
        beats = idea["bars_per_chord"] * 4
        for i, chord in enumerate(idea["voicings"]):
            t0 = (start_beat + i * beats) * TPB
            t1 = t0 + beats * TPB - 10
            for k, note in enumerate(chord):
                vel = 90 if k == 0 else 80
                ev.append((t0, mido.Message("note_on", note=note, velocity=vel)))
                ev.append((t1, mido.Message("note_off", note=note, velocity=0)))
        tr.extend(_abs_to_delta(ev))
        mf.tracks.append(tr)

    for n, sketch in enumerate(result["melody"]["sketches"], 1):
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=f"Melody sketch {n} (over chord idea {n})", time=0))
        ev = []
        for note in sketch:
            t0 = (start_beat + note["start"]) * TPB
            ev.append((t0, mido.Message("note_on", note=note["pitch"], velocity=95)))
            ev.append((t0 + note["dur"] * TPB - 10, mido.Message("note_off", note=note["pitch"], velocity=0)))
        tr.extend(_abs_to_delta(ev))
        mf.tracks.append(tr)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    mf.save(path)
    return path


def _ascii(text: str) -> str:
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u25b8", ">")
    return text.encode("latin-1", "replace").decode("latin-1")[:60]


def safe_filename(name: str) -> str:
    base = os.path.splitext(name)[0]
    return re.sub(r"[^A-Za-z0-9 _\-]+", "", base).strip()[:60] or "reference"
