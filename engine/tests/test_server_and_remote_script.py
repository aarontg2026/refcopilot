import importlib.util
import os
import sys
import time
import types

import pytest
from fastapi.testclient import TestClient

from synth_track import build

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_http_api_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("REFCOPILOT_HOME", str(tmp_path / "home"))
    import refcopilot.server as server
    from refcopilot.library.index import SampleLibrary
    monkeypatch.setattr(server, "library", SampleLibrary(str(tmp_path / "lib.sqlite")))
    client = TestClient(server.app)

    assert client.get("/health").json()["ok"]
    bad = client.post("/analyze", json={"source": "https://open.spotify.com/track/abc"}).json()
    for _ in range(50):
        job = client.get(f"/jobs/{bad['job_id']}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "error" and "DRM" in job["error"]

    path = build(str(tmp_path / "ref.wav"))
    job_id = client.post("/analyze", json={"source": path, "use_stems": False}).json()["job_id"]
    for _ in range(600):
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.2)
    assert job["status"] == "done", job
    assert "_drum_hits" not in job["result"]          # internal data never leaves the engine
    assert "STRUCTURE" in job["report"]
    midi = client.post(f"/jobs/{job_id}/midi").json()["path"]
    assert os.path.isfile(midi)
    # A restarted engine still knows finished analyses (they're saved to disk).
    server._jobs.clear()
    again = client.get(f"/jobs/{job_id}").json()
    assert again["status"] == "done" and again["report"] == job["report"]
    assert client.get("/jobs/../../etc").status_code == 404
    # Live isn't running in tests -> clear 503 with setup instructions.
    r = client.post(f"/jobs/{job_id}/apply", json={})
    assert r.status_code == 503 and "Control Surface" in r.json()["detail"]


# ---------------------------------------------------------------- Remote Script with a fake Live
class FakeCue:
    def __init__(self, time, name=""):
        self.time, self.name = time, name


class FakeClip:
    def __init__(self, length):
        self.length = length


class FakeSlot:
    def __init__(self):
        self.clip = None

    def create_clip(self, length):
        self.clip = FakeClip(length)


class FakeTrack:
    """Arrangement clips are (start, end) pairs; they're what makes a Set long."""

    def __init__(self, song, api):
        self.song, self.name, self.arrangement = song, "", []
        self.clip_slots = [FakeSlot()]
        if api >= 12.1:
            self.create_midi_clip = lambda start, length: self.arrangement.append((start, start + length))
        if api >= 11:
            self.duplicate_clip_to_arrangement = lambda clip, t: self.arrangement.append((t, t + clip.length))


class FakeSong:
    def __init__(self, api=12.1, loop_extends=False, content_end=16.0):
        self.api, self.loop_extends, self.content_end = api, loop_extends, content_end
        self.tempo = 120.0
        self._time = 0.0
        self.cue_points = []
        self.tracks = []
        self.loop_start, self.loop_length = 0.0, 16.0

    @property
    def song_length(self):
        ends = [self.content_end] + [e for t in self.tracks for _, e in t.arrangement]
        if self.loop_extends:
            ends.append(self.loop_start + self.loop_length)
        return max(ends) + 0.0

    @property
    def current_song_time(self):
        return self._time

    @current_song_time.setter
    def current_song_time(self, t):  # real Live refuses this
        if t > self.song_length:
            raise RuntimeError("Cannot set the Songtime behind the Songlength")
        self._time = t

    def set_or_delete_cue(self):  # Live's semantics: toggle a locator at the playhead
        hit = [c for c in self.cue_points if abs(c.time - self._time) < 1e-6]
        if hit:
            self.cue_points.remove(hit[0])
        else:
            self.cue_points.append(FakeCue(self._time))

    def create_midi_track(self, index):
        self.tracks.append(FakeTrack(self, self.api))

    def delete_track(self, index):
        del self.tracks[index]

    def begin_undo_step(self):
        pass

    def end_undo_step(self):
        pass


@pytest.fixture
def remote_script(monkeypatch, request):
    song = FakeSong(**getattr(request, "param", {}))
    live = types.ModuleType("Live")
    live.Application = types.SimpleNamespace(get_application=lambda: types.SimpleNamespace(get_document=lambda: song))
    fw = types.ModuleType("_Framework")
    cs = types.ModuleType("_Framework.ControlSurface")

    class ControlSurface:
        def __init__(self, c_instance):
            pass

        def log_message(self, *a):
            pass

        def show_message(self, *a):
            pass

        def schedule_message(self, *a):
            pass

        def disconnect(self):
            pass

    cs.ControlSurface = ControlSurface
    monkeypatch.setitem(sys.modules, "Live", live)
    monkeypatch.setitem(sys.modules, "_Framework", fw)
    monkeypatch.setitem(sys.modules, "_Framework.ControlSurface", cs)
    spec = importlib.util.spec_from_file_location("RefCoPilotRS", os.path.join(ROOT, "ableton", "RefCoPilot", "RefCoPilot.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PORT = 0  # don't grab the real port
    surface = mod.RefCoPilot(None)
    yield surface, song, mod
    surface.disconnect()


def test_remote_script_locators_keep_user_markers(remote_script):
    surface, song, mod = remote_script
    song.cue_points.append(FakeCue(64.0, "my idea"))
    song.current_song_time = 12.0
    out = surface.cmd_set_locators([{"beat": 0, "name": "Intro"}, {"beat": 64, "name": "Breakdown"},
                                    {"beat": 128, "name": "Build-up"}])
    assert out == {"removed": 0, "created": 2, "skipped_user_locators": 1}
    names = {c.time: c.name for c in song.cue_points}
    assert names[64.0] == "my idea" and names[0.0] == mod.PREFIX + "Intro"
    assert song.current_song_time == 12.0  # playhead restored

    out = surface.cmd_set_locators([{"beat": 32, "name": "Drop"}])  # re-apply replaces only ours
    assert out["removed"] == 2 and out["created"] == 1
    assert sorted(c.name for c in song.cue_points) == sorted(["my idea", mod.PREFIX + "Drop"])


def test_remote_script_tempo_and_dispatch(remote_script):
    surface, song, _ = remote_script
    reply = surface._handle(b'{"id": 1, "cmd": "set_tempo", "args": {"bpm": 128}}')
    assert reply == {"id": 1, "ok": True, "result": {"tempo": 128.0}}
    assert surface._handle(b'{"id": 2, "cmd": "nope"}')["ok"] is False


REFERENCE_LOCATORS = [{"beat": b, "name": n} for b, n in
                      [(0, "Intro"), (64, "Breakdown"), (160, "Drop 1"), (320, "Outro")]]


@pytest.mark.parametrize("remote_script", [{"api": 12.1}, {"api": 11}, {"api": 10, "loop_extends": True}],
                         indirect=True, ids=["live12.1-clip", "live11-duplicate", "loop-brace"])
def test_locators_past_the_end_of_a_short_set(remote_script):
    surface, song, _ = remote_script
    song.current_song_time = 8.0
    out = surface.cmd_set_locators(REFERENCE_LOCATORS)
    assert out["created"] == 4 and "failed_beats" not in out
    assert sorted(c.time for c in song.cue_points) == [0, 64, 160, 320]
    assert song.tracks == []                        # temporary track removed
    assert (song.loop_start, song.loop_length) == (0.0, 16.0)  # loop restored
    assert song.current_song_time == 8.0


@pytest.mark.parametrize("remote_script", [{"api": 10}], indirect=True)
def test_locators_explain_when_live_cannot_make_room(remote_script):
    surface, song, _ = remote_script
    with pytest.raises(RuntimeError, match="Drag the reference"):
        surface.cmd_set_locators([{"beat": 320, "name": "Outro"}])
    # Locators that fit are still placed.
    out = surface.cmd_set_locators([{"beat": 8, "name": "Intro"}, {"beat": 320, "name": "Outro"}])
    assert out["created"] == 1 and out["failed_beats"] == [320.0]
