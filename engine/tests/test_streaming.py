"""Streaming links, with yt-dlp replaced by a stand-in (tests can't reach YouTube)."""
import os
import shutil
import subprocess
import sys
import types

import pytest

from refcopilot import audio_io, streaming
from refcopilot.audio_io import SourceError, load_file, load_source

from synth_track import build


@pytest.fixture(scope="module")
def ref_wav(tmp_path_factory):
    return build(str(tmp_path_factory.mktemp("s") / "ref.wav"))


def fake_ytdlp(monkeypatch, *, source=None, info=None, error=None):
    """Installs a fake yt_dlp that 'downloads' `source` into the requested folder."""
    calls = {}

    class DownloadError(Exception):
        pass

    class YoutubeDL:
        def __init__(self, opts):
            calls["opts"] = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            calls["url"] = url
            if error:
                raise DownloadError(error)
            for hook in self_opts()["progress_hooks"]:
                hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
                hook({"status": "finished"})
            out = self_opts()["outtmpl"].replace("%(ext)s", "wav")
            shutil.copy(source, out)
            return info or {"title": "Silence (Tiesto Remix)", "uploader": "Delerium", "duration": 180}

    def self_opts():
        return calls["opts"]

    mod = types.ModuleType("yt_dlp")
    mod.YoutubeDL = YoutubeDL
    utils = types.ModuleType("yt_dlp.utils")
    utils.DownloadError = DownloadError
    utils.match_filter_func = lambda expr: expr
    mod.utils = utils
    monkeypatch.setitem(sys.modules, "yt_dlp", mod)
    monkeypatch.setitem(sys.modules, "yt_dlp.utils", utils)
    return calls


def test_youtube_link_downloads_converts_and_cleans_up(monkeypatch, ref_wav):
    calls = fake_ytdlp(monkeypatch, source=ref_wav)
    seen = []
    audio, cleanup = load_source("https://www.youtube.com/watch?v=abc123&list=PL1", lambda p, m: seen.append(m))
    tmp_dir = os.path.dirname(calls["opts"]["outtmpl"])
    assert audio.name == "Delerium - Silence (Tiesto Remix)"
    assert audio.duration > 100
    opts = calls["opts"]
    assert opts["noplaylist"] and opts["playlist_items"] == "1"
    assert opts["postprocessors"][0]["preferredcodec"] == "wav"
    assert os.path.isfile(opts["ffmpeg_location"])
    assert "deno" in opts["js_runtimes"]
    assert any("Downloading" in m for m in seen)
    cleanup()
    assert not os.path.exists(tmp_dir)  # nothing kept


def test_soundcloud_go_preview_is_explained(monkeypatch, ref_wav, tmp_path):
    short = str(tmp_path / "preview.wav")
    y = load_file(ref_wav)
    import soundfile as sf
    sf.write(short, y.stereo[:, : 30 * y.sr].T, y.sr)
    fake_ytdlp(monkeypatch, source=short, info={"title": "x", "duration": 240})
    with pytest.raises(SourceError, match="30-second preview"):
        load_source("https://soundcloud.com/artist/track")


@pytest.mark.parametrize("msg,expect", [
    ("ERROR: [youtube] abc: Sign in to confirm you're not a bot", "blocking"),
    ("ERROR: [youtube] abc: Private video", "private"),
    ("ERROR: [youtube] abc: Video unavailable", "isn't available"),
])
def test_download_errors_are_readable(monkeypatch, msg, expect):
    fake_ytdlp(monkeypatch, error=msg)
    with pytest.raises(SourceError, match=expect):
        load_source("https://youtu.be/abc")


def test_hosts():
    assert streaming.is_supported("https://m.youtube.com/watch?v=x")
    assert streaming.is_supported("https://on.soundcloud.com/abc")
    assert streaming.is_supported("https://artist.bandcamp.com/track/x")
    assert not streaming.is_supported("https://evilyoutube.com/x")
    assert streaming.is_drm("https://open.spotify.com/track/x")


def test_m4a_files_decode_through_ffmpeg(ref_wav, tmp_path):
    m4a = str(tmp_path / "ref.m4a")
    subprocess.run([streaming.ffmpeg_exe(), "-v", "error", "-y", "-i", ref_wav, "-t", "20", "-c:a", "aac", m4a],
                   check=True)
    audio = load_file(m4a)
    assert 19 < audio.duration < 21
