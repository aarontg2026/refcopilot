"""Loading reference audio from disk or from a direct URL."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

import librosa
import numpy as np
import requests

from . import streaming

ANALYSIS_SR = 44100
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
AUDIO_EXTENSIONS = {".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".opus"}

class SourceError(ValueError):
    """The source can't be loaded; the message is safe to show to the user."""


@dataclass
class ReferenceAudio:
    stereo: np.ndarray  # shape (2, n)
    sr: int
    name: str

    @property
    def mono(self) -> np.ndarray:
        return self.stereo.mean(axis=0)

    @property
    def duration(self) -> float:
        return self.stereo.shape[1] / self.sr


def load_file(path: str, sr: int = ANALYSIS_SR) -> ReferenceAudio:
    if not os.path.isfile(path):
        raise SourceError(f"File not found: {path}")
    try:
        y, _ = librosa.load(path, sr=sr, mono=False)
    except Exception as exc:  # decoder errors vary by backend; M4A/AAC/WebM need ffmpeg
        y = _load_with_ffmpeg(path, sr)
        if y is None:
            raise SourceError(f"Couldn't decode {os.path.basename(path)} ({exc}).") from exc
    if y.ndim == 1:
        y = np.stack([y, y])
    elif y.shape[0] > 2:
        y = y[:2]
    if y.shape[1] < sr * 5:
        raise SourceError("The audio is shorter than 5 seconds. Use at least a full section of the track.")
    peak = float(np.max(np.abs(y))) or 1.0
    return ReferenceAudio(stereo=(y / peak).astype(np.float32), sr=sr, name=os.path.basename(path))


def _load_with_ffmpeg(path: str, sr: int):
    """Decode anything ffmpeg understands (M4A/AAC, WebM, Opus...) via a temporary WAV."""
    exe = streaming.ffmpeg_exe()
    if not exe:
        return None
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="refcopilot_")
    os.close(fd)
    try:
        subprocess.run([exe, "-v", "error", "-y", "-i", path, "-vn", "-ac", "2", "-ar", str(sr), wav],
                       check=True, capture_output=True, timeout=300)
        y, _ = librosa.load(wav, sr=sr, mono=False)
        return y
    except Exception:
        return None
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass


DRM_MESSAGE = ("Spotify, Apple Music, Tidal, Deezer and Beatport streams are DRM-protected, so they can't be "
               "downloaded. Paste a YouTube or SoundCloud link for the same track, or use Listen mode.")


def download_url(url: str, dest_dir: str | None = None) -> str:
    """Download a *direct* audio file URL."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SourceError("Only http(s) links are supported.")
    if streaming.is_drm(url):
        raise SourceError(DRM_MESSAGE)
    try:
        resp = requests.get(url, stream=True, timeout=20, headers={"User-Agent": "RefCoPilot/0.1"})
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise SourceError(f"Download failed: {exc}") from exc

    ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
    ext = os.path.splitext(parsed.path)[1].lower()
    if not (ctype.startswith("audio/") or ext in AUDIO_EXTENSIONS or ctype == "application/octet-stream"):
        raise SourceError(
            f"That link returned '{ctype or 'unknown'}', not an audio file. Paste a YouTube, SoundCloud or "
            "Bandcamp link, a direct link to a .wav/.mp3/.flac file, or use Listen mode."
        )
    if ext not in AUDIO_EXTENSIONS:
        ext = {"audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/flac": ".flac",
               "audio/ogg": ".ogg", "audio/aiff": ".aiff", "audio/x-aiff": ".aiff"}.get(ctype, ".audio")

    fd, path = tempfile.mkstemp(suffix=ext, prefix="refcopilot_", dir=dest_dir)
    total = 0
    with os.fdopen(fd, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=1 << 16):
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                fh.close()
                os.remove(path)
                raise SourceError("The file is larger than 300 MB.")
            fh.write(chunk)
    return path


Progress = Callable[[float, str], None]


def load_source(source: str, progress: Progress = lambda p, m: None) -> tuple[ReferenceAudio, Callable[[], None]]:
    """Returns the audio and a cleanup function that deletes any downloaded files."""
    if not source.startswith(("http://", "https://")):
        return load_file(source), (lambda: None)

    if streaming.is_drm(source):
        raise SourceError(DRM_MESSAGE)

    if streaming.is_supported(source):
        tmp_dir = tempfile.mkdtemp(prefix="refcopilot_dl_")
        cleanup = lambda: shutil.rmtree(tmp_dir, ignore_errors=True)  # noqa: E731
        try:
            path, info = streaming.download(source, tmp_dir, lambda p, m: progress(p * 0.9, m))
            progress(0.95, "Reading audio…")
            audio = load_file(path)
        except streaming.StreamError as exc:
            cleanup()
            raise SourceError(str(exc)) from exc
        except SourceError:
            cleanup()
            raise
        full = info.get("duration") or 0
        if full > 60 and audio.duration < 45 and audio.duration < full * 0.5:
            cleanup()
            raise SourceError("SoundCloud only gives a 30-second preview of this track (it's a SoundCloud Go+ "
                              "track). Use Listen mode, or another link to the full track.")
        title = info.get("title") or os.path.basename(path)
        uploader = info.get("uploader") or info.get("artist")
        audio.name = f"{uploader} - {title}" if uploader and uploader.lower() not in title.lower() else title
        return audio, cleanup

    path = download_url(source)
    cleanup = lambda: os.path.exists(path) and os.remove(path)  # noqa: E731
    try:
        audio = load_file(path)
    except SourceError:
        cleanup()
        raise
    audio.name = os.path.basename(urlparse(source).path) or "downloaded track"
    return audio, cleanup
