"""Loading reference audio from disk or from a direct URL."""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from urllib.parse import urlparse

import librosa
import numpy as np
import requests

ANALYSIS_SR = 44100
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
AUDIO_EXTENSIONS = {".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".opus"}

# Streaming services: we never scrape these. Users should use Listen mode instead,
# which analyses the audio while they play it back themselves.
STREAMING_HOSTS = re.compile(
    r"(^|\.)(youtube\.com|youtu\.be|spotify\.com|soundcloud\.com|music\.apple\.com|"
    r"tidal\.com|deezer\.com|beatport\.com|bandcamp\.com|music\.amazon\.)",
    re.IGNORECASE,
)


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
    except Exception as exc:  # decoder errors vary by backend
        raise SourceError(
            f"Couldn't decode {os.path.basename(path)} ({exc}). "
            "WAV/AIFF/FLAC/MP3 always work; M4A/AAC need ffmpeg installed."
        ) from exc
    if y.ndim == 1:
        y = np.stack([y, y])
    elif y.shape[0] > 2:
        y = y[:2]
    if y.shape[1] < sr * 5:
        raise SourceError("The audio is shorter than 5 seconds. Use at least a full section of the track.")
    peak = float(np.max(np.abs(y))) or 1.0
    return ReferenceAudio(stereo=(y / peak).astype(np.float32), sr=sr, name=os.path.basename(path))


def download_url(url: str, dest_dir: str | None = None) -> str:
    """Download a *direct* audio file URL. Streaming-service pages are refused."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SourceError("Only http(s) links are supported.")
    if STREAMING_HOSTS.search(parsed.hostname or ""):
        raise SourceError(
            "Streaming-service links aren't downloaded (their terms forbid it). "
            "Use Listen mode: put RefCoPilot on a track, play the reference into it, and press Listen."
        )
    try:
        resp = requests.get(url, stream=True, timeout=20, headers={"User-Agent": "RefCoPilot/0.1"})
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise SourceError(f"Download failed: {exc}") from exc

    ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
    ext = os.path.splitext(parsed.path)[1].lower()
    if not (ctype.startswith("audio/") or ext in AUDIO_EXTENSIONS or ctype == "application/octet-stream"):
        raise SourceError(
            f"That link returned '{ctype or 'unknown'}', not an audio file. "
            "Paste a direct link to a .wav/.mp3/.flac file, or use Listen mode."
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


def load_source(source: str) -> tuple[ReferenceAudio, str | None]:
    """Returns the audio and a temp path to delete afterwards (for URLs)."""
    if source.startswith(("http://", "https://")):
        path = download_url(source)
        try:
            audio = load_file(path)
        except SourceError:
            os.remove(path)
            raise
        audio.name = os.path.basename(urlparse(source).path) or "downloaded track"
        return audio, path
    return load_file(source), None
