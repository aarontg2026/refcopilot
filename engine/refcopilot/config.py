import os

DEFAULT_PORT = 8765
ABLETON_PORT = 9877  # where the RefCoPilot Remote Script listens inside Live


def data_dir() -> str:
    d = os.environ.get("REFCOPILOT_HOME") or os.path.join(os.path.expanduser("~"), ".refcopilot")
    os.makedirs(d, exist_ok=True)
    return d


def export_dir() -> str:
    d = os.path.join(data_dir(), "exports")
    os.makedirs(d, exist_ok=True)
    return d
