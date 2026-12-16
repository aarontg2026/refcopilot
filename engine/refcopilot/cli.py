"""Command line: run the engine server, or analyse a track directly."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from .config import DEFAULT_PORT, export_dir


def main(argv=None):
    p = argparse.ArgumentParser(prog="refcopilot")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="Run the local engine the plugin talks to")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)

    a = sub.add_parser("analyze", help="Analyse a file or direct audio URL and print the report")
    a.add_argument("source")
    a.add_argument("--bpm", type=float)
    a.add_argument("--no-stems", action="store_true")
    a.add_argument("--json", help="Write the full result JSON here")
    a.add_argument("--midi", action="store_true", help="Also write the guide MIDI file")
    a.add_argument("--apply", action="store_true", help="Send tempo + locators to Ableton Live")

    i = sub.add_parser("index", help="Index sample folders")
    i.add_argument("folders", nargs="+")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("refcopilot.server:app", host="127.0.0.1", port=args.port, log_level="info")
        return 0

    if args.cmd == "index":
        from .library.index import SampleLibrary
        print(json.dumps(SampleLibrary().index(args.folders, lambda pr, m: print(f"\r{m[:70]:<70}", end="")),
                         indent=2))
        return 0

    from .analysis.pipeline import analyse
    from .audio_io import SourceError, load_source
    from .export.midi import build_midi, safe_filename
    from .export.report import render
    from .library.index import SampleLibrary

    try:
        audio, cleanup = load_source(args.source, lambda pr, m: print(f"[{int(pr * 100):3d}%] {m}", file=sys.stderr))
    except SourceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        result = analyse(audio, lambda pr, m: print(f"[{int(pr * 100):3d}%] {m}", file=sys.stderr),
                         use_stems=not args.no_stems, bpm_hint=args.bpm)
    finally:
        cleanup()
    lib = SampleLibrary()
    if result.get("_drum_hits") and lib.stats()["total"]:
        result["samples"] = lib.match(result["_drum_hits"])
    print(render(result))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({k: v for k, v in result.items() if not k.startswith("_")}, fh, indent=2)
    if args.midi:
        path = build_midi(result, os.path.join(export_dir(), f"RefCoPilot - {safe_filename(result['name'])}.mid"))
        print(f"\nMIDI: {path}")
    if args.apply:
        from .ableton.client import apply_to_live
        print(apply_to_live(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
