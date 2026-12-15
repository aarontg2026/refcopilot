"""Index the user's sample folders and match reference drum hits against them."""
from __future__ import annotations

import contextlib
import logging
import os
import re
import sqlite3
import threading
from typing import Callable, Iterable

import librosa
import numpy as np

from ..config import data_dir
from .features import HIT_DIMS, LOOP_DIMS, hit_features, loop_features

log = logging.getLogger(__name__)
AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg"}
SR = 44100
MAX_ONESHOT_S = 3.0
MAX_LOOP_S = 32.0

# Order matters: the first match wins.
KIND_PATTERNS = [
    ("top_loop", r"(top|hat|shaker|perc|groove|drum|full).{0,12}loop|loop.{0,12}(top|hat|shaker|perc|drum)"),
    ("loop", r"loop|\d{2,3}\s?bpm"),
    ("kick", r"kick|kik|kck|\bbd\b|bassdrum"),
    ("clap", r"clap|clp"),
    ("snare", r"snare|snr|\bsd\b|rim"),
    ("hat", r"hat|\bhh\b|\boh\b|\bch\b|shaker|ride|cymbal"),
    ("perc", r"perc|tom|conga|bongo|tamb|cowbell|block|clave"),
    ("fx", r"fx|riser|sweep|impact|crash|uplifter|downlifter|noise"),
    ("vocal", r"vox|vocal|acapella|chant"),
    ("bass", r"bass|808|sub"),
]
MATCH_KINDS = {"kick": ["kick"], "clap": ["clap", "snare"], "hat": ["hat"], "top_loop": ["top_loop", "loop"]}


def guess_kind(path: str, duration: float) -> str:
    # Folder names often carry the category ("Kicks/", "Hats/"), so search the last 3 path parts.
    hay = " ".join(path.replace("\\", "/").lower().split("/")[-3:])
    hay = re.sub(r"[_\-.]", " ", hay)
    for kind, pat in KIND_PATTERNS:
        if re.search(pat, hay):
            if kind in ("kick", "clap", "snare", "hat", "perc") and duration > MAX_ONESHOT_S:
                return "loop"
            return kind
    return "loop" if duration > MAX_ONESHOT_S else "oneshot"


class SampleLibrary:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "library.sqlite")
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS samples (
                path TEXT PRIMARY KEY, mtime REAL, kind TEXT, duration REAL, feat BLOB)""")
            c.execute("CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY)")

    @contextlib.contextmanager
    def _conn(self):
        """Commit and *close* each time: an open handle locks the file on Windows."""
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def roots(self) -> list[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT path FROM roots")]

    def stats(self) -> dict:
        with self._conn() as c:
            rows = c.execute("SELECT kind, COUNT(*) FROM samples GROUP BY kind").fetchall()
        return {"roots": self.roots(), "by_kind": dict(rows), "total": sum(n for _, n in rows)}

    def index(self, folders: Iterable[str], progress: Callable[[float, str], None] = lambda p, m: None) -> dict:
        folders = [os.path.abspath(os.path.expanduser(f)) for f in folders]
        files = []
        for root in folders:
            if not os.path.isdir(root):
                raise ValueError(f"Not a folder: {root}")
            for dp, _, fns in os.walk(root):
                files += [os.path.join(dp, f) for f in fns if os.path.splitext(f)[1].lower() in AUDIO_EXT]
        with self._conn() as c:
            c.executemany("INSERT OR IGNORE INTO roots VALUES (?)", [(f,) for f in folders])
            known = dict(c.execute("SELECT path, mtime FROM samples"))
        added = skipped = failed = 0
        batch = []
        for i, path in enumerate(files):
            if i % 25 == 0:
                progress(i / max(1, len(files)), f"Indexing {i}/{len(files)}: {os.path.basename(path)}")
            try:
                mtime = os.path.getmtime(path)
                if known.get(path) == mtime:
                    skipped += 1
                    continue
                row = self._analyse_file(path, mtime)
                if row:
                    batch.append(row)
                    added += 1
            except Exception as exc:  # corrupt/unsupported files shouldn't stop a big index
                log.debug("skip %s: %s", path, exc)
                failed += 1
            if len(batch) >= 200:
                self._write(batch)
                batch = []
        self._write(batch)
        progress(1.0, "Library indexed")
        return {"files": len(files), "added": added, "unchanged": skipped, "failed": failed}

    def _write(self, rows):
        if rows:
            with self._lock, self._conn() as c:
                c.executemany("INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?)", rows)

    def _analyse_file(self, path: str, mtime: float):
        duration = librosa.get_duration(path=path)
        kind = guess_kind(path, duration)
        if kind in ("loop", "top_loop"):
            if duration > MAX_LOOP_S:
                return None
            y, _ = librosa.load(path, sr=SR, mono=True, duration=8.0)
            feat = loop_features(y, SR)
        else:
            if duration > MAX_ONESHOT_S:
                return None
            y, _ = librosa.load(path, sr=SR, mono=True, duration=1.0)
            onset = librosa.onset.onset_detect(y=y, sr=SR, units="samples", backtrack=True)
            start = int(onset[0]) if len(onset) else 0
            win = 0.12 if kind == "hat" else 0.25
            seg = y[start:start + int(win * SR)]
            hk = kind if kind in ("kick", "clap", "snare", "hat") else "perc"
            if kind == "oneshot":
                hk = "perc"
            feat = hit_features(seg, SR, hk)
        return (path, mtime, kind, float(duration), feat.astype(np.float32).tobytes())

    def match(self, hits: dict, top_k: int = 5) -> dict:
        """hits: {"kick": [...], "clap": [...], "hat": [...], "top_loop": [...]} feature vectors."""
        out = {}
        with self._conn() as c:
            for ref_kind, feat in hits.items():
                kinds = MATCH_KINDS.get(ref_kind, [ref_kind])
                rows = c.execute(f"SELECT path, kind, feat FROM samples WHERE kind IN ({','.join('?' * len(kinds))})",
                                 kinds).fetchall()
                dims = LOOP_DIMS if ref_kind == "top_loop" else HIT_DIMS
                rows = [r for r in rows if len(r[2]) == dims * 4]
                if not rows:
                    out[ref_kind] = []
                    continue
                X = np.stack([np.frombuffer(r[2], dtype=np.float32) for r in rows])
                q = np.asarray(feat, dtype=np.float32)
                scale = X.std(axis=0) + 0.05  # standardise so no single feature dominates
                d = np.sqrt((((X - q) / scale) ** 2).mean(axis=1))
                order = np.argsort(d)[:top_k]
                out[ref_kind] = [{"path": rows[i][0], "name": os.path.basename(rows[i][0]),
                                  "similarity": round(float(np.exp(-d[i] / 2)), 3)} for i in order]
        return out
