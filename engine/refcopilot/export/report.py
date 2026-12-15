"""Plain-text report shown in the plugin (and printed by the CLI)."""
from __future__ import annotations

from ..analysis.harmony import midi_name


def bar_label(bar: int) -> str:
    return f"{bar + 1}.1.1"


def render(result: dict) -> str:
    L = []
    t = result["tempo"]
    L.append(f"{result['name']}")
    L.append(f"{t['bpm']:g} BPM · {result['key']['name']} · {result['bars']} bars"
             + (" · stems: Demucs" if result.get("used_stems") else " · stems: off (install demucs for better detail)"))
    if t["confidence"] < 0.5:
        L.append("  ! Low beat-tracking confidence: check the tempo before building on it.")
    L.append("")
    L.append("STRUCTURE (locators)")
    for m in result["markers"]:
        L.append(f"  {bar_label(m['bar']):>8}  {m['name']}")
        if m["kind"] == "section" and m["detail"]:
            L.append(f"            {m['detail']}")
    L.append("")
    L.append("SOUND DESIGN (measured in the drops)")
    sd = result["sound_design"]
    for key, title in (("kick", "Kick"), ("bass", "Bass"), ("claps", "Claps/snares"), ("hats", "Hats/tops"),
                       ("chords_leads", "Chords & leads")):
        if key in sd:
            L.append(f"  {title}: {sd[key]['tip']}")
    if "mix" in sd:
        L.append(f"  Mix: {sd['mix']['low_end']}.")
    L.append("")
    samples = result.get("samples")
    L.append("SAMPLES FROM YOUR LIBRARY")
    if not samples:
        L.append("  Index your sample folders to get matches (Library button).")
    else:
        for kind, title in (("kick", "Kick"), ("clap", "Clap/snare"), ("hat", "Hats"), ("top_loop", "Top loops")):
            hits = samples.get(kind) or []
            if hits:
                L.append(f"  {title}:")
                for h in hits[:5]:
                    L.append(f"    {round(h['similarity'] * 100):>3}%  {h['name']}")
    L.append("")
    h = result["harmony"]["style"]
    L.append("HARMONY")
    L.append(f"  Key {h['key']}, {h['harmonic_rhythm']}, {h['loop_length_chords']}-chord loop; "
             + "; ".join(h["flavour"]) + ".")
    for i, idea in enumerate(result["harmony"]["ideas"], 1):
        L.append(f"  Idea {i}: {' – '.join(idea['chord_names'])}  ({' '.join(idea['numerals'])}, {idea['voicing_style']} voicing)")
        L.append("     " + " | ".join(" ".join(midi_name(n) for n in v) for v in idea["voicings"]))
        L.append(f"     {idea['why']}")
    L.append("")
    L.append("LEAD MELODY")
    mel = result["melody"]
    if mel["found"]:
        s = mel["stats"]
        L.append(f"  ~{s['notes_per_bar']} notes/bar, range {s['range']}, {s['steps_pct']}% steps / "
                 f"{s['leaps_pct']}% leaps, {s['syncopation_pct']}% off the 8th grid, contour {s['contour']}.")
        L.append(f"  Most common intervals (semitones): {', '.join(s['common_intervals'])}.")
    else:
        L.append("  No clear lead line found; sketches use genre defaults.")
    L.append(f"  {len(mel['sketches'])} new melody sketch(es) written over the chord ideas, checked to not reuse "
             "the reference's phrases.")
    return "\n".join(L)
