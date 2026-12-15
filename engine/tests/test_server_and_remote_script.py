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
    bad = client.post("/analyze", json={"source": "https://soundcloud.com/someone/track"}).json()
    for _ in range(50):
        job = client.get(f"/jobs/{bad['job_id']}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "error" and "Listen mode" in job["error"]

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
    # Live isn't running in tests -> clear 503 with setup instructions.
    r = client.post(f"/jobs/{job_id}/apply", json={})
    assert r.status_code == 503 and "Control Surface" in r.json()["detail"]


# ---------------------------------------------------------------- Remote Script with a fake Live
class FakeCue:
    def __init__(self, time, name=""):
        self.time, self.name = time, name


class FakeSong:
    def __init__(self):
        self.tempo = 120.0
        self.current_song_time = 0.0
        self.cue_points = []
        self.tracks = []

    def set_or_delete_cue(self):  # Live's semantics: toggle a locator at the playhead
        hit = [c for c in self.cue_points if abs(c.time - self.current_song_time) < 1e-6]
        if hit:
            self.cue_points.remove(hit[0])
        else:
            self.cue_points.append(FakeCue(self.current_song_time))

    def begin_undo_step(self):
        pass

    def end_undo_step(self):
        pass


@pytest.fixture
def remote_script(monkeypatch):
    song = FakeSong()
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
