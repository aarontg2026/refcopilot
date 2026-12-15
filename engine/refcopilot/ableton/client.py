"""Talks to the RefCoPilot Remote Script running inside Ableton Live."""
from __future__ import annotations

import itertools
import json
import socket

from ..config import ABLETON_PORT

_ids = itertools.count(1)


class LiveNotConnected(RuntimeError):
    pass


class LiveClient:
    def __init__(self, host: str = "127.0.0.1", port: int = ABLETON_PORT, timeout: float = 10.0):
        self.addr = (host, port)
        self.timeout = timeout

    def call(self, cmd: str, **args):
        req = {"id": next(_ids), "cmd": cmd, "args": args}
        try:
            with socket.create_connection(self.addr, timeout=self.timeout) as s:
                s.sendall((json.dumps(req) + "\n").encode())
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
        except OSError as exc:
            raise LiveNotConnected(
                "Can't reach Ableton Live. Open Live, then in Settings > Link, Tempo & MIDI pick "
                "'RefCoPilot' as a Control Surface."
            ) from exc
        resp = json.loads(buf.decode() or "{}")
        if not resp.get("ok"):
            raise RuntimeError(resp.get("error", "Live returned no response"))
        return resp.get("result")

    def ping(self) -> dict:
        return self.call("ping")


def apply_to_live(result: dict, tempo: bool = True, locators: bool = True, guide_clips: bool = True,
                  client: LiveClient | None = None) -> dict:
    client = client or LiveClient()
    done = {}
    if tempo:
        done["tempo"] = client.call("set_tempo", bpm=result["tempo"]["bpm"])
    if locators:
        done["locators"] = client.call(
            "set_locators",
            locators=[{"beat": m["beat"], "name": m["name"]} for m in result["markers"]],
        )
    if guide_clips:
        start = result["placement"]["first_drop_bar"] * 4
        clips = []
        for n, idea in enumerate(result["harmony"]["ideas"], 1):
            beats = idea["bars_per_chord"] * 4
            notes = [(p, i * beats, beats - 0.05, 90 if k == 0 else 80)
                     for i, chord in enumerate(idea["voicings"]) for k, p in enumerate(chord)]
            clips.append({"track_name": f"Chord idea {n} ({' '.join(idea['chord_names'])})",
                          "start_beat": start, "length_beats": beats * len(idea["voicings"]), "notes": notes})
        for n, sk in enumerate(result["melody"]["sketches"], 1):
            notes = [(x["pitch"], x["start"], x["dur"] - 0.02, 95) for x in sk]
            clips.append({"track_name": f"Melody sketch {n}", "start_beat": start, "length_beats": 16,
                          "notes": notes})
        done["clips"] = client.call("create_guide_clips", clips=clips)
    return done
