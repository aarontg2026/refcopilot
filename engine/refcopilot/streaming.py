"""Audio from YouTube, SoundCloud and Bandcamp links, via yt-dlp.

The audio is downloaded to a temporary folder, analysed, and deleted. Nothing is kept.
Services that sell DRM-protected streams (Spotify, Apple Music, Tidal...) can't be
downloaded at all; those still need Listen mode.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Callable
from urllib.parse import urlparse

log = logging.getLogger(__name__)

SUPPORTED_HOSTS = re.compile(r"(^|\.)(youtube\.com|youtu\.be|soundcloud\.com|bandcamp\.com)$", re.IGNORECASE)
DRM_HOSTS = re.compile(
    r"(^|\.)(spotify\.com|spotify\.link|music\.apple\.com|tidal\.com|deezer\.com|deezer\.page\.link|"
    r"music\.amazon\.[a-z.]+|beatport\.com)$",
    re.IGNORECASE,
)
MAX_SECONDS = 25 * 60
MAX_BYTES = 300 * 1024 * 1024


class StreamError(ValueError):
    """Message is safe to show the user."""


def host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_supported(url: str) -> bool:
    return bool(SUPPORTED_HOSTS.search(host(url)))


def is_drm(url: str) -> bool:
    return bool(DRM_HOSTS.search(host(url)))


def ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # not installed, or no binary for this platform
        return None


def _js_runtimes() -> dict:
    try:
        import deno
        return {"deno": {"path": deno.find_deno_bin()}}
    except Exception:
        return {"deno": {}}  # yt-dlp will look for deno on PATH


def _friendly(msg: str) -> str:
    m = msg.lower()
    if "sign in to confirm" in m or "not a bot" in m:
        return ("YouTube is blocking automated downloads from this computer right now. Restart the engine "
                "(it updates the downloader on start) and try again later, or use Listen mode.")
    if "private" in m:
        return "That video/track is private."
    if "unavailable" in m or "not available" in m or "404" in m:
        return "That video/track isn't available (removed, region-locked or the link is wrong)."
    if "does not pass filter" in m or "live" in m:
        return f"Only tracks up to {MAX_SECONDS // 60} minutes can be analysed (no live streams or long mixes)."
    if "max-filesize" in m or "larger than max" in m:
        return "That file is too large to download."
    if "unsupported url" in m:
        return "That page doesn't contain a track RefCoPilot can download. Paste the link to a single track."
    return f"Couldn't download that link: {msg.splitlines()[0][:200]}"


def download(url: str, dest_dir: str, progress: Callable[[float, str], None] = lambda p, m: None) -> tuple[str, dict]:
    """Downloads the track's audio as a WAV into dest_dir. Returns (path, info)."""
    import yt_dlp
    from yt_dlp.utils import DownloadError, match_filter_func

    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        raise StreamError("ffmpeg is missing, so links can't be converted. Reinstall RefCoPilot's engine.")

    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            frac = done / total if total else 0.0
            progress(min(0.99, frac), f"Downloading audio… {int(frac * 100)}%" if total else "Downloading audio…")
        elif d.get("status") == "finished":
            progress(1.0, "Converting audio…")

    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(dest_dir, "reference.%(ext)s"),
        "noplaylist": True,
        "playlist_items": "1",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "max_filesize": MAX_BYTES,
        "match_filter": match_filter_func(f"!is_live & duration <? {MAX_SECONDS}"),
        "ffmpeg_location": ffmpeg,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
        "js_runtimes": _js_runtimes(),
        "socket_timeout": 30,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError as exc:
        raise StreamError(_friendly(str(exc))) from exc
    if info is None:
        raise StreamError(_friendly("does not pass filter"))
    if info.get("entries"):  # a playlist/set: we asked for its first item
        info = next((e for e in info["entries"] if e), None) or {}
    wavs = [os.path.join(dest_dir, f) for f in os.listdir(dest_dir) if f.lower().endswith(".wav")]
    if not wavs:
        raise StreamError("The download finished but produced no audio. Try another link.")
    return wavs[0], info
