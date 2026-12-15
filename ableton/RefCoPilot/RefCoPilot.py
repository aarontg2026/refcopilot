"""RefCoPilot Remote Script for Ableton Live 11/12.

Listens on 127.0.0.1:9877 for newline-delimited JSON commands from the RefCoPilot engine
and applies them to the open Set: tempo, named locators, and guide MIDI clips.
All work happens on Live's main thread (inside the display-tick callback), which is the
only thread allowed to touch the Live API.
"""
import json
import socket

import Live  # noqa: F401  (provided by Live)
from _Framework.ControlSurface import ControlSurface

HOST, PORT = "127.0.0.1", 9877
PREFIX = "▸ "  # "▸ " marks locators RefCoPilot created, so re-applying replaces only ours
MAX_REQUEST = 4 * 1024 * 1024


class RefCoPilot(ControlSurface):
    def __init__(self, c_instance):
        ControlSurface.__init__(self, c_instance)
        self._server = None
        self._conns = {}
        try:
            self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server.bind((HOST, PORT))
            self._server.listen(4)
            self._server.setblocking(False)
            self.log_message("RefCoPilot listening on %s:%d" % (HOST, PORT))
            self.show_message("RefCoPilot connected")
        except Exception as exc:
            self.log_message("RefCoPilot could not open port %d: %s" % (PORT, exc))
            self._server = None
        self.schedule_message(1, self._tick)

    # ------------------------------------------------------------------ plumbing
    @property
    def _song(self):
        return Live.Application.get_application().get_document()

    def disconnect(self):
        for c in list(self._conns):
            try:
                c.close()
            except Exception:
                pass
        if self._server:
            self._server.close()
        ControlSurface.disconnect(self)

    def _tick(self):
        try:
            self._poll()
        except Exception as exc:
            self.log_message("RefCoPilot tick error: %s" % exc)
        self.schedule_message(1, self._tick)

    def _poll(self):
        if not self._server:
            return
        while True:
            try:
                conn, _ = self._server.accept()
                conn.setblocking(False)
                self._conns[conn] = b""
            except (BlockingIOError, OSError):
                break
        for conn in list(self._conns):
            try:
                data = conn.recv(65536)
                if not data:
                    self._close(conn)
                    continue
                self._conns[conn] += data
            except (BlockingIOError, OSError):
                pass
            buf = self._conns.get(conn, b"")
            if len(buf) > MAX_REQUEST:
                self._close(conn)
                continue
            if b"\n" in buf:
                line, rest = buf.split(b"\n", 1)
                self._conns[conn] = rest
                reply = self._handle(line)
                try:
                    conn.setblocking(True)
                    conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                finally:
                    self._close(conn)

    def _close(self, conn):
        self._conns.pop(conn, None)
        try:
            conn.close()
        except Exception:
            pass

    def _handle(self, line):
        req_id = None
        try:
            req = json.loads(line.decode("utf-8"))
            req_id = req.get("id")
            fn = getattr(self, "cmd_" + req.get("cmd", ""), None)
            if fn is None:
                raise ValueError("Unknown command: %s" % req.get("cmd"))
            return {"id": req_id, "ok": True, "result": fn(**req.get("args", {}))}
        except Exception as exc:
            self.log_message("RefCoPilot command failed: %s" % exc)
            return {"id": req_id, "ok": False, "error": str(exc)}

    def _undo_step(self, begin):
        try:
            (self._song.begin_undo_step if begin else self._song.end_undo_step)()
        except Exception:
            pass

    # ------------------------------------------------------------------ commands
    def cmd_ping(self):
        song = self._song
        return {"live": True, "tempo": song.tempo, "tracks": len(song.tracks), "locators": len(song.cue_points)}

    def cmd_set_tempo(self, bpm):
        bpm = float(bpm)
        if not 20 <= bpm <= 999:
            raise ValueError("Tempo out of range")
        self._song.tempo = bpm
        return {"tempo": self._song.tempo}

    def cmd_set_locators(self, locators):
        """Replace RefCoPilot's locators; never touch the user's own."""
        song = self._song
        saved_pos = song.current_song_time
        self._undo_step(True)
        removed = created = skipped = 0
        try:
            for cue in list(song.cue_points):
                if cue.name.startswith(PREFIX):
                    song.current_song_time = cue.time
                    song.set_or_delete_cue()
                    removed += 1
            for loc in locators:
                beat = max(0.0, float(loc["beat"]))
                name = PREFIX + str(loc["name"])[:60]
                existing = [c for c in song.cue_points if abs(c.time - beat) < 1e-3]
                if existing:
                    skipped += 1  # the user already has a locator here; leave it alone
                    continue
                song.current_song_time = beat
                song.set_or_delete_cue()
                for c in song.cue_points:
                    if abs(c.time - beat) < 1e-3:
                        c.name = name
                        created += 1
                        break
        finally:
            song.current_song_time = saved_pos
            self._undo_step(False)
        return {"removed": removed, "created": created, "skipped_user_locators": skipped}

    def cmd_create_guide_clips(self, clips):
        song = self._song
        made = []
        self._undo_step(True)
        try:
            for spec in clips:
                song.create_midi_track(-1)
                track = song.tracks[-1]
                track.name = spec["track_name"][:60]
                length = float(spec["length_beats"])
                clip, where = None, "session"
                if hasattr(track, "create_midi_clip"):  # Live 12.1+: arrangement clips
                    try:
                        clip = track.create_midi_clip(float(spec["start_beat"]), length)
                        where = "arrangement"
                    except Exception as exc:
                        self.log_message("Arrangement clip failed, using Session view: %s" % exc)
                if clip is None:
                    slot = track.clip_slots[0]
                    slot.create_clip(length)
                    clip = slot.clip
                clip.name = spec["track_name"][:60]
                self._add_notes(clip, spec["notes"])
                made.append({"track": track.name, "where": where})
        finally:
            self._undo_step(False)
        return {"clips": made}

    def _add_notes(self, clip, notes):
        try:
            specs = tuple(
                Live.Clip.MidiNoteSpecification(pitch=int(p), start_time=float(s), duration=float(d),
                                                velocity=float(v), mute=False)
                for p, s, d, v in notes)
            clip.add_new_notes(specs)
        except AttributeError:  # Live 10/early 11 API
            clip.set_notes(tuple((int(p), float(s), float(d), int(v), False) for p, s, d, v in notes))
