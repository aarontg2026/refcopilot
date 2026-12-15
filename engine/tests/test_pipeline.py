import json
import os
import socket
import threading

import mido
import numpy as np
import pytest
import soundfile as sf

from refcopilot.ableton.client import LiveClient, apply_to_live
from refcopilot.analysis.pipeline import analyse
from refcopilot.audio_io import SourceError, download_url, load_file
from refcopilot.export.midi import build_midi
from refcopilot.library.index import SampleLibrary, guess_kind

from synth_track import ARRANGEMENT, SR, build, kick, noise_hit


@pytest.fixture(scope="session")
def result(tmp_path_factory):
    path = build(str(tmp_path_factory.mktemp("ref") / "synth.wav"))
    return analyse(load_file(path), use_stems=False)


def test_tempo_and_key(result):
    assert result["tempo"]["bpm"] == 128
    assert abs(result["tempo"]["first_downbeat_s"] - 0.3) < 0.03
    assert result["key"]["name"] == "A minor"


def test_sections_match_arrangement(result):
    starts = [s["start_bar"] for s in result["sections"]]
    assert starts == [start for _, start, _, _ in ARRANGEMENT]
    labels = [s["label"] for s in result["sections"]]
    assert labels == ["Intro", "Breakdown 1", "Build-up", "Drop 1", "Breakdown 2", "Drop 2", "Outro"]


def test_marker_descriptions(result):
    by_bar = {m["bar"]: m for m in result["markers"]}
    assert "Kick + bass come in" in by_bar[40]["name"]
    assert "Everything drops out except chords/leads" in by_bar[56]["name"]


def test_sound_design(result):
    sd = result["sound_design"]
    assert sd["claps"]["placement"].startswith("backbeat")
    assert sd["hats"]["pattern"] == "offbeat open hats"


def test_ideas_are_new(result):
    ideas = result["harmony"]["ideas"]
    assert len(ideas) == 3
    reference = ["Am", "F", "C", "G"]
    for idea in ideas:
        names = idea["chord_names"]
        assert all(names != reference[i:] + reference[:i] for i in range(4))
    assert result["melody"]["sketches"]


def test_midi_export(result, tmp_path):
    path = build_midi(result, str(tmp_path / "out.mid"))
    mf = mido.MidiFile(path)
    markers = [m for m in mf.tracks[0] if m.type == "marker"]
    assert len(markers) == len(result["markers"])
    tempo = next(m for m in mf.tracks[0] if m.type == "set_tempo")
    assert round(mido.tempo2bpm(tempo.tempo)) == 128
    assert len(mf.tracks) == 1 + len(result["harmony"]["ideas"]) + len(result["melody"]["sketches"])


def test_sample_library_matching(result, tmp_path):
    lib_dir = tmp_path / "Samples"
    for sub in ("Kicks", "Claps", "Hats"):
        (lib_dir / sub).mkdir(parents=True)
    k = kick()
    sf.write(lib_dir / "Kicks" / "Kick Match.wav", k, SR)
    t = np.arange(int(0.4 * SR)) / SR
    sf.write(lib_dir / "Kicks" / "Kick Click 808.wav", np.sin(2 * np.pi * 35 * t) * np.exp(-t / 0.4), SR)
    sf.write(lib_dir / "Kicks" / "Kick Bright.wav", noise_hit(3000, None, 0.01, 0.2) + 0.2 * k[: int(0.2 * SR)], SR)
    sf.write(lib_dir / "Claps" / "Clap Match.wav", noise_hit(900, 3000, 0.06, 0.25), SR)
    sf.write(lib_dir / "Claps" / "Clap Long Verb.wav", noise_hit(300, 900, 0.5, 1.0), SR)
    sf.write(lib_dir / "Hats" / "Hat Match.wav", noise_hit(8000, None, 0.02, 0.08), SR)
    sf.write(lib_dir / "Hats" / "Hat Dark Open.wav", noise_hit(3000, 6000, 0.3, 0.6), SR)

    lib = SampleLibrary(str(tmp_path / "lib.sqlite"))
    stats = lib.index([str(lib_dir)])
    assert stats["added"] == 7 and stats["failed"] == 0
    matches = lib.match(result["_drum_hits"])
    assert matches["kick"][0]["name"] == "Kick Match.wav"
    assert matches["clap"][0]["name"] == "Clap Match.wav"
    assert matches["hat"][0]["name"] == "Hat Match.wav"
    assert lib.index([str(lib_dir)])["unchanged"] == 7  # incremental re-index


def test_guess_kind():
    assert guess_kind("/x/Drums/Kicks/Big One.wav", 0.5) == "kick"
    assert guess_kind("/x/Loops/Top Loop 128bpm.wav", 7.5) == "top_loop"
    assert guess_kind("/x/OH_tight_01.wav", 0.3) == "hat"


def test_streaming_links_are_refused():
    with pytest.raises(SourceError, match="Listen mode"):
        download_url("https://www.youtube.com/watch?v=abc")
    with pytest.raises(SourceError, match="Listen mode"):
        download_url("https://open.spotify.com/track/abc")


class FakeLive(threading.Thread):
    """Speaks the Remote Script protocol and records what it was asked to do."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.calls = []

    def run(self):
        while True:
            conn, _ = self.sock.accept()
            with conn:
                buf = b""
                while not buf.endswith(b"\n"):
                    buf += conn.recv(65536)
                req = json.loads(buf)
                self.calls.append(req)
                conn.sendall((json.dumps({"id": req["id"], "ok": True, "result": {"cmd": req["cmd"]}}) + "\n").encode())


def test_apply_to_live(result):
    live = FakeLive()
    live.start()
    out = apply_to_live(result, guide_clips=True, client=LiveClient(port=live.port))
    cmds = [c["cmd"] for c in live.calls]
    assert cmds == ["set_tempo", "set_locators", "create_guide_clips"]
    assert live.calls[0]["args"]["bpm"] == 128
    locs = live.calls[1]["args"]["locators"]
    assert [l["beat"] for l in locs][:3] == [0, 64, 128]
    clips = live.calls[2]["args"]["clips"]
    assert clips[0]["start_beat"] == 40 * 4  # first drop
    assert "tempo" in out
