"""Optional source separation with Demucs (pip install 'refcopilot[stems]').

Stems are used only inside the analysis and are never written to disk or exported:
the tool is meant to describe a reference, not hand back its parts.
"""
from __future__ import annotations

import logging

import numpy as np

from ..audio_io import ReferenceAudio

log = logging.getLogger(__name__)


def demucs_available() -> bool:
    try:
        import demucs  # noqa: F401
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


def separate(audio: ReferenceAudio) -> dict[str, np.ndarray] | None:
    """Returns mono stems {drums, bass, vocals, other} at audio.sr, or None if Demucs isn't installed."""
    if not demucs_available():
        return None
    import torch
    import librosa
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    model = get_model("htdemucs")
    model.eval()
    wav = audio.stereo
    if audio.sr != model.samplerate:
        wav = librosa.resample(wav, orig_sr=audio.sr, target_sr=model.samplerate)
    device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
    with torch.no_grad():
        out = apply_model(model, torch.from_numpy(wav)[None].float(), device=device, progress=False)[0]
    stems = {}
    for i, name in enumerate(model.sources):
        mono = out[i].mean(dim=0).cpu().numpy()
        if model.samplerate != audio.sr:
            mono = librosa.resample(mono, orig_sr=model.samplerate, target_sr=audio.sr)
        stems[name] = mono[: audio.stereo.shape[1]].astype(np.float32)
    log.info("Separated stems: %s", list(stems))
    return stems
