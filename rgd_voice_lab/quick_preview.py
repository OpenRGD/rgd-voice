"""One-click audible preview through the existing Voice owners.

No new provider, playback engine, capture, saved preset or durable audio file.
The HTTP response follows playback completion; PCM can start earlier.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import tempfile
import time

from . import core, pricing, progressive_audio, voice_profile


class AudioBusy(RuntimeError):
    """A local lab operation is already in progress; do not queue previews."""


@contextmanager
def audio_slot():
    """Reuse the existing process-local lab lock, not a PERIPH lease."""
    if not core.WORK_LOCK.acquire(blocking=False):
        raise AudioBusy("Audio occupato: termina il test in corso.")
    try:
        yield
    finally:
        core.WORK_LOCK.release()


def listen(data: dict, selected_sink: str) -> dict:
    if not isinstance(data, dict) or set(data) - {
        "model_id", "voice_id", "text", "controls", "confirm_cloud",
    }:
        raise ValueError("Richiesta anteprima non valida")
    model_id = data.get("model_id")
    model = core.MODELS.get(model_id) if isinstance(model_id, str) else None
    if not model or model["type"] != "tts":
        raise ValueError("Modello TTS non valido")
    if model["mode"] == "cloud" and data.get("confirm_cloud") is not True:
        raise ValueError("Richiesta cloud priva di conferma esplicita")
    text = data.get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 650:
        raise ValueError("Testo richiesto: 1–650 caratteri")
    voice = data.get("voice_id")
    controls = data.get("controls")
    _, options = voice_profile.validate(model_id, voice, controls)
    with audio_slot():
        # Resolve ONLY the explicit saved endpoint, before inference or billing.
        sink = core.select_endpoint("sinks", selected_sink)
        core.require_ready(model)
        origin = time.monotonic()
        result = {
            "status": "played",
            "model": model_id,
            "sink": sink,
            "first_pcm_seconds": None,
            "first_write_seconds": None,
            "playback_request_seconds": None,
            "physical_audio_observed": False,
        }
        with tempfile.TemporaryDirectory(prefix="rgd_voice_preview_") as folder:
            out = Path(folder) / "preview.wav"

            def full_wav():
                before = time.monotonic()
                # Preserve the existing provider's None vs explicit controls semantics.
                generated = core.synthesize(model_id, text, voice, out, controls=controls)
                play_at = time.monotonic()
                result["playback_request_seconds"] = round(play_at - origin, 4)
                core.playback(out, sink)
                result["cost_estimate"] = generated.get("cost_estimate")
                result["audio_seconds"] = generated["duration"]
                return (generated["seconds"], time.monotonic() - play_at,
                        time.monotonic() - before)

            if model["provider"] == "Piper":
                # Reuse the already implemented resident Piper producer and pacat
                # consumer. Its fallback is permitted only before any PCM write.
                profile = {"model_id": model_id, "voice_id": voice, "controls": options}
                offset = time.monotonic() - origin
                metrics = progressive_audio.speak(profile, text, sink, fallback=full_wav)
                result["mode"] = metrics["mode"]
                result["synthesis_seconds"] = metrics["synthesis_seconds"]
                if metrics["mode"] == "progressive_pcm":
                    result["first_pcm_seconds"] = round(offset + metrics["chunk_trace"][0]["produced_seconds"], 4)
                    result["first_write_seconds"] = round(offset + metrics["first_write_seconds"], 4)
                    result["audio_seconds"] = metrics["audio_seconds"]
                    try:
                        result["cost_estimate"] = pricing.record(
                            core.APP_HOME, model["provider"], model_id, "tts",
                            chars=len(text), audio_seconds=metrics["audio_seconds"],
                            request_seconds=metrics["synthesis_seconds"])
                    except (OSError, RuntimeError, ValueError):
                        result["cost_estimate"] = {"estimated_usd": None, "rate_status": "ledger_unavailable"}
                else:
                    result["fallback_reason"] = metrics["fallback_reason"]
            else:
                synthesis, _, _ = full_wav()
                result.update(mode="full_wav", synthesis_seconds=synthesis)
        result["total_seconds"] = round(time.monotonic() - origin, 4)
        return result
