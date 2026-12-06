"""VOICE-0.5A.2C: matched post-capture digital gain experiment (local lab only).

Fixed-duration PCM, without the legacy VAD gain or trimming. No analog/mixer
changes, automatic device selection, cloud, playback, RI or runtime changes.
"""
from __future__ import annotations

import argparse
from array import array
import gc
import importlib.metadata
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import wave

from . import core
from .benchmark_italian_stt import (
    PROMPTS, MAX_ATTEMPTS, MAX_WAV_SECONDS, ensure_no_capture,
    resolve_models, word_errors, words,
)

GAINS = (1, 3, 6, 9, 12, 18, 24)
RATE = 16000
SPEECH_SECONDS = 7
NOISE_SECONDS = 4


def read_pcm(path: Path) -> array:
    if not path.is_file() or path.stat().st_size > MAX_WAV_SECONDS * RATE * 2 + 65536:
        raise ValueError("WAV mancante o troppo grande")
    with wave.open(str(path), "rb") as f:
        n = f.getnframes()
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (1, 2, RATE, "NONE"):
            raise ValueError("Richiesto PCM16 mono 16 kHz")
        if not 0 < n <= MAX_WAV_SECONDS * RATE:
            raise ValueError("Durata WAV non valida")
        raw = f.readframes(n)
    if len(raw) != n * 2:
        raise ValueError("WAV troncato")
    result = array("h")
    result.frombytes(raw)
    if sys.byteorder != "little":
        result.byteswap()
    return result


def write_pcm(path: Path, samples: array) -> None:
    data = array("h", samples)
    if sys.byteorder != "little":
        data.byteswap()
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(data.tobytes())


def apply_gain(samples: array, gain: int) -> tuple[array, int]:
    """Integer PCM16 scaling, saturating not wrapping; count out-of-range values."""
    if type(gain) is not int or gain not in GAINS:
        raise ValueError("Guadagno non ammesso")
    result = array("h")
    clipped = 0
    for sample in samples:
        scaled = sample * gain
        if scaled > 32767 or scaled < -32768:
            clipped += 1
        result.append(min(32767, max(-32768, scaled)))
    return result, clipped


def signal_stats(samples: array, clipped: int = 0) -> dict:
    n = len(samples)
    if not n:
        raise ValueError("PCM vuoto")
    return {
        "seconds": n / RATE,
        "peak_pct": 100 * max(abs(x) for x in samples) / 32768,
        "rms_pct": 100 * math.sqrt(sum(x * x for x in samples) / n) / 32768,
        "near_clip_pct": 100 * sum(abs(x) >= 32760 for x in samples) / n,
        "clip_pct": 100 * clipped / n,
    }


def level_ratio_db(signal_rms: float, noise_rms: float) -> float | None:
    """Whole utterance-window RMS / quiet-window RMS, NOT a calibrated SNR."""
    if signal_rms <= 0 or noise_rms <= 0:
        return None
    return 20 * math.log10(signal_rms / noise_rms)


def character_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    # Same lexical normalization as the previous benchmark; spaces excluded.
    ref, hyp = "".join(words(reference)), "".join(words(hypothesis))
    if not ref:
        raise ValueError("Riferimento vuoto")
    row = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        next_row = [i]
        for j, b in enumerate(hyp, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1, row[j - 1] + (a != b)))
        row = next_row
    return row[-1], len(ref)


def diagnostic_values(segments, key: str) -> list[float]:
    vals = []
    for seg in segments:
        value = getattr(seg, key, None)
        if isinstance(value, (int, float)) and math.isfinite(value):
            vals.append(float(value))
    return vals


def decode(model, path: Path) -> tuple[str, float, dict]:
    start = time.monotonic()
    segments, _ = model.transcribe(
        str(path), task="transcribe", language="it", beam_size=5,
        vad_filter=False, condition_on_previous_text=False,
    )
    segments = list(segments)
    text = " ".join(seg.text.strip() for seg in segments).strip()
    elapsed = time.monotonic() - start
    logprobs = diagnostic_values(segments, "avg_logprob")
    no_speech = diagnostic_values(segments, "no_speech_prob")
    compression = diagnostic_values(segments, "compression_ratio")
    return text, elapsed, {
        "segments": len(segments),
        "mean_segment_logprob": statistics.mean(logprobs) if logprobs else None,
        "max_no_speech_prob": max(no_speech) if no_speech else None,
        "max_compression_ratio": max(compression) if compression else None,
    }


def capture_one(source: str, seconds: int, path: Path, *, guard=ensure_no_capture,
                capture=core.capture) -> array:
    guard()  # Advisory occupancy check, NOT a PERIPH lease.
    path.unlink(missing_ok=True)
    capture(source, seconds, path)
    samples = read_pcm(path)
    if not seconds - 1 <= len(samples) / RATE <= seconds + 1.5:
        raise RuntimeError("Durata acquisizione inattesa; nessun confronto")
    return samples


def capture_session(source: str, folder: Path, *, ask=input):
    # Two independent quiet windows bracket the speech. Same gain/mixer/position.
    def quiet(name: str):
        if ask("Invio = registra rumore ambientale (resta in silenzio), q = annulla: ").strip().lower() == "q":
            raise KeyboardInterrupt
        print("[SILENZIO] Non parlare per quattro secondi.", flush=True)
        return capture_one(source, NOISE_SECONDS, folder / (name + ".wav"))

    noise_before = quiet("noise_before")
    cases = []
    for case_id, ref in PROMPTS:
        for attempt in range(MAX_ATTEMPTS):
            print(f"\n[FRASE {case_id}/{len(PROMPTS):02d}] {ref}", flush=True)
            if ask("Invio = registra, q = annulla: ").strip().lower() == "q":
                raise KeyboardInterrupt
            print("[PARLA ORA] Attendi circa un secondo, poi leggi UNA volta l'intera frase; resta in silenzio fino alla fine.", flush=True)
            samples = capture_one(source, SPEECH_SECONDS, folder / (case_id + ".wav"))
            answer = ask("Frase completa ed esatta? Invio = sì, r = ripeti, q = annulla: ").strip().lower()
            if answer == "q":
                raise KeyboardInterrupt
            if answer == "":
                cases.append((case_id, ref, samples))
                break
            print("[RIPROVA] Registrazione esclusa.")
        else:
            raise RuntimeError(f"Frase {case_id} non accettata dopo {MAX_ATTEMPTS} tentativi")
    noise_after = quiet("noise_after")
    return cases, (noise_before, noise_after)


def experiment(cases, noise, folder: Path, model_path: Path, factory, *, show_text=False):
    if not cases or len(noise) != 2 or not all(len(x) for x in noise):
        raise ValueError("Corpus/rumore incompleti")
    noise_stats = {}
    for gain in GAINS:
        noise_stats[gain] = []
        for sample in noise:
            transformed, clipped = apply_gain(sample, gain)
            noise_stats[gain].append(signal_stats(transformed, clipped))
    started = time.monotonic()
    model = factory(str(model_path), device="cpu", compute_type="int8", local_files_only=True)
    load_seconds = time.monotonic() - started
    temp = folder / "derived.wav"
    rows = {g: [] for g in GAINS}
    try:
        # One unscored warm-up, then rotate order to mitigate order/thermal effects.
        warm, _ = apply_gain(cases[0][2], 6)
        write_pcm(temp, warm)
        _, warmup, _ = decode(model, temp)
        for index, (case_id, ref, samples) in enumerate(cases):
            offset = index % len(GAINS)
            for gain in GAINS[offset:] + GAINS[:offset]:
                transformed, clipped = apply_gain(samples, gain)
                stats = signal_stats(transformed, clipped)
                write_pcm(temp, transformed)
                hypothesis, elapsed, diagnostic = decode(model, temp)
                errors, count = word_errors(ref, hypothesis)
                chars, char_count = character_errors(ref, hypothesis)
                floor = statistics.mean(n["rms_pct"] for n in noise_stats[gain])
                row = dict(case=case_id, errors=errors, words=count, char_errors=chars,
                           chars=char_count, elapsed=elapsed, rtf=elapsed / stats["seconds"],
                           ratio_db=level_ratio_db(stats["rms_pct"], floor),
                           **stats, **diagnostic)
                if show_text:
                    row["hypothesis"] = hypothesis
                rows[gain].append(row)
        return rows, noise_stats, load_seconds, warmup
    finally:
        temp.unlink(missing_ok=True)
        del model
        gc.collect()


def summarize(data: list[dict], noise: list[dict]) -> dict:
    def median(key):
        return statistics.median(row[key] for row in data)
    errors, count = sum(x["errors"] for x in data), sum(x["words"] for x in data)
    ce, cc = sum(x["char_errors"] for x in data), sum(x["chars"] for x in data)
    ratios = [x["ratio_db"] for x in data if x["ratio_db"] is not None]
    return dict(errors=errors, words=count, wer_pct=100 * errors / count,
                char_errors=ce, chars=cc, cer_pct=100 * ce / cc,
                peak_pct=max(x["peak_pct"] for x in data), rms_pct=median("rms_pct"),
                clip_cases=sum(x["clip_pct"] > 0 for x in data),
                max_clip_pct=max(x["clip_pct"] for x in data),
                near_clip_cases=sum(x["near_clip_pct"] > 0 for x in data),
                noise_near_clip=any(x["near_clip_pct"] > 0 for x in noise),
                ratio_db=statistics.median(ratios) if ratios else None,
                median_seconds=median("elapsed"), max_seconds=max(x["elapsed"] for x in data),
                rtf=median("rtf"))


def fmt(value, digits=2):
    return "n/a" if value is None else f"{value:.{digits}f}"


def print_report(rows, noise_stats, load, warmup):
    print(f"\n[BASE-IT] load={load:.3f}s warmup={warmup:.3f}s (excluded)")
    print("=== MATCHED DIGITAL GAIN (fixed PCM windows) ===")
    for gain in GAINS:
        data, noise = rows[gain], noise_stats[gain]
        s = summarize(data, noise)
        print(f"[GAIN {gain:02d}x] WER={s['wer_pct']:.2f}% {s['errors']}/{s['words']} "
              f"CER={s['cer_pct']:.2f}% {s['char_errors']}/{s['chars']} "
              f"max_peak={s['peak_pct']:.2f}% median_rms={s['rms_pct']:.2f}% "
              f"clip_cases={s['clip_cases']}/{len(data)} max_clip={s['max_clip_pct']:.4f}% "
              f"near_clip_cases={s['near_clip_cases']}/{len(data)} "
              f"noise_rms_before={noise[0]['rms_pct']:.4f}% after={noise[1]['rms_pct']:.4f}% "
              f"noise_near_clip={s['noise_near_clip']} "
              f"window/noise={fmt(s['ratio_db'])}dB "
              f"median={s['median_seconds']:.3f}s max={s['max_seconds']:.3f}s RTF={s['rtf']:.3f}")
        for x in data:
            print(f"  {x['case']}: W={x['errors']}/{x['words']} C={x['char_errors']}/{x['chars']} "
                  f"peak={x['peak_pct']:.2f}% rms={x['rms_pct']:.2f}% "
                  f"clip={x['clip_pct']:.4f}% near_clip={x['near_clip_pct']:.4f}% "
                  f"time={x['elapsed']:.3f}s ratio={fmt(x['ratio_db'])}dB "
                  f"segments={x['segments']} logprob={fmt(x['mean_segment_logprob'])} "
                  f"no_speech={fmt(x['max_no_speech_prob'])} compression={fmt(x['max_compression_ratio'])}")
            if "hypothesis" in x:
                print("    [TESTO LOCALE] " + x["hypothesis"])
    print("[NOTE] Rapporto RMS finestra/rumore, non SNR calibrato; logprob non è probabilità di correttezza.")
    print("[NOTE] I campioni saturi restano nel confronto ma non candidati per il runtime. Nessuna selezione automatica.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Preflight locale (default)")
    modes.add_argument("--record", action="store_true", help="Acquisizione esplicita, interattiva")
    p.add_argument("--source", help="Sorgente PulseAudio esatta; obbligatoria per --record")
    p.add_argument("--show-text", action="store_true", help="Trascrizioni solo nel terminale locale")
    args = p.parse_args(argv)
    if args.record and (not args.source or not sys.stdin.isatty()):
        p.error("--record richiede --source esplicita e terminale interattivo")
    if args.show_text and not args.record:
        p.error("--show-text richiede --record")
    try:
        version = importlib.metadata.version("faster-whisper")
        from faster_whisper import WhisperModel
    except (ImportError, importlib.metadata.PackageNotFoundError):
        print("[CHECK] faster-whisper non disponibile")
        return 2
    paths, missing = resolve_models(["base"])
    print(f"[CHECK] faster-whisper={version} BASE-IT CPU int8 local-only")
    print("[MODEL base] " + ("MISSING_LOCAL_FILES" if missing else "READY"))
    if missing:
        return 2
    if not args.record:
        return 0
    if args.source not in core.endpoints("sources"):
        p.error("Sorgente esplicita non disponibile; nessun fallback")
    ensure_no_capture()
    # Do not let the lab publish Visual lifecycle events even if the caller set it.
    os.environ["RGD_VOICE_VISUAL_FEEDBACK"] = "0"
    print("[CONSENSO] 8 frasi + 2 finestre di silenzio, WAV temporanei locali. "
          "Chiudi gli altri test audio, niente dati personali, niente rete/TTS/RI.")
    if input("Scrivi SI per iniziare: ").strip().upper() != "SI":
        print("[STOP] Registrazione non autorizzata.")
        return 0
    print(f"[HOST] load={os.getloadavg()} gains={GAINS} speech={SPEECH_SECONDS}s")
    with tempfile.TemporaryDirectory(prefix="rgd_voice_gain_") as name:
        folder = Path(name)
        cases, noise = capture_session(args.source, folder)
        rows, noise_stats, load, warmup = experiment(cases, noise, folder, paths["base"],
                                                     WhisperModel, show_text=args.show_text)
        print_report(rows, noise_stats, load, warmup)
    print(f"[HOST END] load={os.getloadavg()}")
    print("[DONE] WAV temporanei rimossi; impostazioni Voice invariate.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n[STOP] Test annullato.", file=sys.stderr)
        raise SystemExit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, wave.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1)
