# RefCoPilot

A co-producer plugin for Ableton Live. Give it a reference track and it sets your project up
so you can write *your own* track with the same vibe:

- **Tempo** set in Live, and **named locators** for every section and arrangement move
  ("Drop 1 – Kick + bass come in", "Breakdown 2 – Everything drops out except chords/leads").
- **Sound-design notes** per element: kick tail and tuning, bass weight/rhythm/sidechain,
  clap placement and space, hat pattern, chord/lead brightness, width and envelope.
- **Samples from your library** that match the reference's kick, clap, hats and top loops.
- **New chord ideas** in the reference's key and harmonic style, with voicings.
- **Lead-melody guidance**: interval, rhythm and range statistics, plus *new* melody sketches.
- Everything also comes as a **MIDI guide** you can drag onto the arrangement.

It is deliberately **not** a track-cloning tool:

| The reference's… | What RefCoPilot gives you |
|---|---|
| Arrangement | Copied in full (sections, bar lengths, what enters/leaves where). This is the useful part. |
| Stems | Used inside the analysis only. Never written to disk or exported. |
| Chord progression | Described as style (key, harmonic rhythm, chord functions). Suggestions are checked so none is the reference's loop, a rotation of it, or within one chord of it. |
| Melody | Reduced to statistics. Sketches are generated over *your* chord ideas and rejected if they share a 5-note shape or rhythm bars with the reference. |
| Links | YouTube, SoundCloud and Bandcamp links (via yt-dlp) and direct audio-file links. The audio is downloaded to a temporary folder, analysed and deleted. DRM services (Spotify, Apple Music, Tidal, Deezer, Beatport) can't be downloaded; use **Listen** mode for those. |

## How it fits together

```
 Ableton Live
 ┌───────────────────────────┐        ┌─────────────────────────────┐
 │ RefCoPilot VST3/AU (JUCE) │ HTTP   │ Engine (Python, local only) │
 │ drop / link / Listen      ├───────►│ 127.0.0.1:8765              │
 │ report, drag-out MIDI     │        │ analysis, sample index, MIDI│
 └───────────────────────────┘        └──────────────┬──────────────┘
 ┌───────────────────────────┐   TCP 127.0.0.1:9877  │
 │ RefCoPilot Remote Script  │◄──────────────────────┘
 │ tempo, locators, clips    │
 └───────────────────────────┘
```

A VST can't change Live's tempo or add locators, but a **Remote Script** (Live's own Python
control-surface API) can. Heavy analysis runs in a separate engine process so it can never
glitch or crash Live.

```
plugin/    JUCE plugin (VST3, AU on macOS, Standalone)
engine/    Python analysis engine + HTTP API + CLI
ableton/   RefCoPilot Remote Script for Live 11/12
```

## Setup

### Windows: the easy way

Every push to `main` builds the plugin on GitHub (`.github/workflows/windows.yml`):

1. On GitHub, open **Actions → Windows build → the latest run** and download **RefCoPilot-Windows**.
2. Unzip it and double-click **Install RefCoPilot.bat**. If Python 3.12 isn't installed, it
   installs it for you with winget (built into Windows 10 and 11).
3. Double-click **Start RefCoPilot Engine.bat**, then follow the "Every session" steps in the
   zip's `README.txt`.

The manual steps below are for building it yourself.

### 1. Engine (Python 3.10+)

```bash
cd engine
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .
```

Optional, much better element separation (installs PyTorch, ~2 GB):

```bash
.venv/bin/pip install -e ".[stems]"
```

Run it (leave it open while you work):

```bash
.venv/bin/refcopilot serve
```

M4A/AAC files need `ffmpeg` on your PATH; WAV/AIFF/FLAC/MP3 work without it.

### 2. Remote Script

Copy `ableton/RefCoPilot` into your User Library's Remote Scripts folder (create it if missing):

- macOS: `~/Music/Ableton/User Library/Remote Scripts/RefCoPilot`
- Windows: `Documents\Ableton\User Library\Remote Scripts\RefCoPilot`

Restart Live, then **Settings → Link, Tempo & MIDI → Control Surface → RefCoPilot**
(Input/Output: None). Live's status bar shows "RefCoPilot connected".

### 3. Plugin

Needs CMake 3.22+ and Xcode (macOS) or Visual Studio 2022 (Windows). JUCE is fetched automatically.

```bash
cd plugin
cmake -B build -DCMAKE_BUILD_TYPE=Release
```

```bash
cmake --build build --config Release
```

Copy `build/RefCoPilot_artefacts/Release/VST3/RefCoPilot.vst3` to your VST3 folder
(macOS `~/Library/Audio/Plug-Ins/VST3`, Windows `C:\Program Files\Common Files\VST3`), or use the
AU on macOS. Rescan plugins in Live.

## Using it

1. Put RefCoPilot on any audio track.
2. Give it a reference:
   - **Drop** a file on it (or click to browse), or
   - **Paste a link** (YouTube, SoundCloud, Bandcamp, or a direct audio-file link) and press
     *Analyze link*, or
   - **Listen**: route the reference into this track (e.g. play it in another app and set the
     track's input to that source), press *Listen*, play the track from the start, press *Stop*.
3. Read the report. Then:
   - **Set tempo + locators in Live**: sets the tempo and adds locators marked `▸`. Re-running
     replaces only RefCoPilot's own locators; yours are never touched.
   - **Add chord & melody idea clips**: new MIDI tracks with each chord idea and melody sketch at
     the first drop (Arrangement on Live 12.1+, Session view on older versions).
   - **Drag MIDI guide into Live**: the same tempo, markers and ideas as a MIDI file.
4. To line up the reference audio with the locators, warp it so its first downbeat is on bar 1.
5. **Sample library…**: pick a sample folder to index (incremental; re-run anytime). Matches
   appear in the report for kicks, claps/snares, hats and top loops.

Everything also works from the command line:

```bash
.venv/bin/refcopilot index ~/Samples
```

```bash
.venv/bin/refcopilot analyze "track.wav" --midi --apply
```

## About links

Downloading from YouTube or SoundCloud goes against those sites' terms of service. RefCoPilot only
keeps the audio for as long as the analysis takes, and it's built for personal use; if you ever
distribute or sell it, revisit this feature. YouTube changes often, so the engine launcher updates
yt-dlp each time it starts. If a YouTube link stops working, restarting the engine usually fixes it.
SoundCloud Go+ tracks only give a 30-second preview, which RefCoPilot detects and reports.

## Accuracy notes

Tested end to end on a synthetic 128 BPM house track with a known arrangement. Tempo, downbeat,
key, all seven section boundaries and labels, element entries/exits, clap/hat placement and
sample matching come out right, and the copy guards hold (`engine/tests`). Real mixes are
harder. Expect:

- **Without Demucs**, elements are estimated from frequency bands with a harmonic/percussive
  split. Kick vs. bass and chords vs. lead are the weak spots (e.g. the bass *rhythm* read).
  Installing `.[stems]` fixes most of this.
- Tempo assumes a fixed grid (true for nearly all electronic music). Tracks with tempo changes
  or live drummers will need the tempo checked; `--bpm` overrides half/double-time guesses.
- Section labels (Intro/Build-up/Drop/Breakdown/Groove/Outro) are tuned for dance music.

## Roadmap

- **Preset matching**: render presets of supported synths (Vital, Serum 2, …) through a JUCE
  plugin host and compare them with the reference's bass/lead/pad in the same feature space.
- CLAP audio embeddings for sample and preset similarity (drop-in behind `library/features.py`).
- Package the engine as an app (no Python install) with ONNX models.
- Show sections as a timeline in the plugin; edit labels before sending to Live.

## Development

```bash
cd engine && .venv/bin/python -m pytest -q tests
```

The tests build a synthetic reference track, run the whole pipeline, index a small fake sample
library, export MIDI, call the HTTP API, and drive the real Remote Script against a mock Live song.
