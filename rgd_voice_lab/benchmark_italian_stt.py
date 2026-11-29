"""VOICE-0.5A.2 — explicitly initiated, local Italian STT comparison.

Run from a checkout. Default is read-only model preflight. The recording mode
uses the existing legacy VAD owner sequentially, no TTS, no second reader,
no cloud, no Visual events and no changed voice/runtime settings.
"""
from __future__ import annotations

import argparse
from array import array
from dataclasses import dataclass
import gc
import importlib.metadata
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave

from . import core


@dataclass(frozen=True)
class Profile:
    name: str
    model: str
    language: str | None
    beam: int


PROFILES = (
    Profile("BASE-AUTO", "base", None, 5),
    Profile("BASE-IT-FAST", "base", "it", 1),
    Profile("BASE-IT", "base", "it", 5),
    Profile("SMALL-IT-FAST", "small", "it", 1),
    Profile("SMALL-IT", "small", "it", 5),
)
PROMPTS = (
    ("01", "Buongiorno, oggi iniziamo un nuovo esperimento."),
    ("02", "Puoi ripetere quello che hai appena detto?"),
    ("03", "Il braccio destro è fermo."),
    ("04", "La temperatura del motore è stabile."),
    ("05", "Il microfono si trova vicino alla telecamera."),
    ("06", "Questa mattina il cielo è coperto, ma non piove."),
    ("07", "La riconoscibilità delle parole dipende dalla qualità del segnale."),
    ("08", "Vorrei migliorare la comprensione dell'italiano."),
)
# Match the currently commissioned foreground ECHO canary. Do NOT tune gain
# during a model comparison; all decoders receive the same captured WAV.
CAPTURE_OPTIONS = dict(
    vad_mode=2, input_gain=6.0, rms_gate_pct=0.4,
    listen_timeout=15, max_phrase=18, speech_gap_ms=900,
    min_speech_ms=240, start_window_frames=12, start_hits=8, debug_vad=False,
)
MAX_WAV_SECONDS = 22
MAX_ATTEMPTS = 3


def words(text: str) -> list[str]:
    """NFC + Unicode casefold; punctuation is a separator, accents retained.

    Written digits and spelled-out numbers are intentionally not equated.
    This is a lexical WER policy, not a semantic or phonetic score.
    """
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """Minimum word-level edit distance (S+D+I), reference word count."""
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        raise ValueError("Reference text has no words")
    row = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        next_row = [i]
        for j, b in enumerate(hyp, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1,
                                row[j - 1] + (a != b)))
        row = next_row
    return row[-1], len(ref)


def wav_stats(path: Path) -> dict:
    """Bounded signal statistics of the WAV already produced by VAD."""
    if not path.is_file() or path.stat().st_size > MAX_WAV_SECONDS * 32000 + 65536:
        raise ValueError("WAV mancante o oltre il limite della prova")
    with wave.open(str(path), "rb") as f:
        rate, n = f.getframerate(), f.getnframes()
        if (f.getnchannels(), f.getsampwidth(), rate, f.getcomptype()) != (1, 2, 16000, "NONE"):
            raise ValueError("La prova richiede PCM16 mono a 16000 Hz")
        if not 0 < n <= rate * MAX_WAV_SECONDS:
            raise ValueError("Durata WAV non valida")
        raw = f.readframes(n)
    if len(raw) != n * 2:
        raise ValueError("WAV troncato")
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(abs(x) for x in samples)
    rms = math.sqrt(sum(x * x for x in samples) / n)
    near_clip = sum(abs(x) >= 32760 for x in samples)
    return {
        "seconds": n / rate, "peak_pct": 100 * peak / 32768,
        "rms_pct": 100 * rms / 32768, "near_clip_pct": 100 * near_clip / n,
    }


@dataclass(frozen=True)
class Case:
    case_id: str
    reference: str
    path: Path
    signal: dict


def resolve_models(names: list[str]) -> tuple[dict[str, Path], list[str]]:
    """Use the existing local-only lookup; require a local tokenizer as well."""
    ready, missing = {}, []
    for name in names:
        found = core.whisper_path(name)
        path = Path(found) if found else None
        if path and all((path / name_).is_file() for name_ in
                        ("model.bin", "config.json", "tokenizer.json")):
            ready[name] = path
        else:
            missing.append(name)
    return ready, missing


def selected_source(explicit: str | None) -> str:
    sources = core.endpoints("sources")
    if explicit:
        if explicit not in sources:
            raise ValueError("Sorgente audio esplicita non disponibile")
        return explicit
    matches = [s for s in sources if s.startswith(core.BIND_SOURCE_MATCH)]
    if len(matches) != 1:
        raise ValueError("BC-Master non identificato univocamente; usare --source con una sorgente esistente")
    return matches[0]


def ensure_no_capture() -> None:
    """Conservative read-only preflight, not a cross-process resource lease."""
    result = subprocess.run(
        ["pactl", "list", "short", "source-outputs"], check=True,
        capture_output=True, text=True, timeout=3,
    )
    if result.stdout.strip():
        raise RuntimeError("Acquisizione PulseAudio già presente. Chiudi gli altri test di ascolto prima di continuare.")


def capture_cases(legacy, mic: str, folder: Path, *, ask=input,
                  guard=ensure_no_capture) -> list[Case]:
    """One accepted capture per fixed reference; retries never enter scoring."""
    cases = []
    for case_id, reference in PROMPTS:
        path = folder / (case_id + ".wav")
        for attempt in range(MAX_ATTEMPTS):
            print(f"\n[FRASE {case_id}/{len(PROMPTS):02d}] {reference}", flush=True)
            if ask("Invio = registra, q = annulla: ").strip().lower() == "q":
                raise KeyboardInterrupt
            guard()
            path.unlink(missing_ok=True)
            print("[PARLA ORA] Leggi esattamente la frase indicata.", flush=True)
            result = legacy.capture_phrase(mic, path, **CAPTURE_OPTIONS)
            if not result:
                print("[RIPROVA] Nessuna frase VAD acquisita.", flush=True)
                continue
            signal = wav_stats(path)
            answer = ask("Hai letto esattamente la frase? Invio = sì, r = ripeti, q = annulla: ").strip().lower()
            if answer == "q":
                raise KeyboardInterrupt
            if answer == "":
                cases.append(Case(case_id, reference, path, signal))
                break
            print("[RIPROVA] La registrazione non entrerà nel benchmark.", flush=True)
        else:
            raise RuntimeError(f"Frase {case_id} non acquisita/accettata dopo {MAX_ATTEMPTS} tentativi")
    return cases


def decode(model, path: Path, profile: Profile) -> tuple[str, float]:
    started = time.monotonic()
    segments, _ = model.transcribe(
        str(path), task="transcribe", language=profile.language,
        beam_size=profile.beam, vad_filter=False, condition_on_previous_text=False,
    )
    # faster-whisper yields lazily: include complete iterator consumption.
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return text, time.monotonic() - started


def benchmark(cases: list[Case], model_paths: dict[str, Path], model_factory,
              *, show_text=False) -> list[dict]:
    """Serial model residency; warm-up excluded; rotate profile order per case."""
    if not cases:
        raise ValueError("Nessuna frase disponibile")
    reports = []
    for model_name, path in model_paths.items():
        profiles = [p for p in PROFILES if p.model == model_name]
        if not profiles:
            raise ValueError("Modello non previsto dal benchmark")
        started = time.monotonic()
        model = model_factory(str(path), device="cpu", compute_type="int8",
                              local_files_only=True)
        load_seconds = time.monotonic() - started
        try:
            warmups = {p.name: decode(model, cases[0].path, p)[1] for p in profiles}
            rows = {p.name: [] for p in profiles}
            for index, case in enumerate(cases):
                offset = index % len(profiles)
                for p in profiles[offset:] + profiles[:offset]:
                    hypothesis, elapsed = decode(model, case.path, p)
                    errors, count = word_errors(case.reference, hypothesis)
                    row = {
                        "case": case.case_id, "errors": errors, "words": count,
                        "seconds": elapsed, "rtf": elapsed / case.signal["seconds"],
                    }
                    if show_text:
                        row["hypothesis"] = hypothesis
                    rows[p.name].append(row)
            for p in profiles:
                data = rows[p.name]
                total_errors = sum(r["errors"] for r in data)
                total_words = sum(r["words"] for r in data)
                reports.append({
                    "profile": p.name, "model": model_name,
                    "language": p.language or "auto", "beam": p.beam,
                    "load_seconds": load_seconds, "warmup_seconds": warmups[p.name],
                    "errors": total_errors, "words": total_words,
                    "wer_pct": 100 * total_errors / total_words,
                    "median_seconds": statistics.median(r["seconds"] for r in data),
                    "max_seconds": max(r["seconds"] for r in data),
                    "median_rtf": statistics.median(r["rtf"] for r in data),
                    "cases": data,
                })
        finally:
            del model
            gc.collect()
    return reports


def print_report(cases, reports) -> None:
    print("\n=== SEGNALE WAV (dopo VAD/guadagno, non livello analogico) ===")
    for c in cases:
        a = c.signal
        print(f"[SIGNAL {c.case_id}] {a['seconds']:.2f}s peak={a['peak_pct']:.2f}% "
              f"rms={a['rms_pct']:.2f}% near_clip={a['near_clip_pct']:.3f}%")
    print("\n=== RISULTATI STT (warm, WER corpus) ===")
    for r in reports:
        print(f"[STT {r['profile']}] WER={r['wer_pct']:.2f}% "
              f"errors={r['errors']}/{r['words']} "
              f"median={r['median_seconds']:.3f}s max={r['max_seconds']:.3f}s "
              f"RTF={r['median_rtf']:.3f} load={r['load_seconds']:.3f}s "
              f"warmup={r['warmup_seconds']:.3f}s")
        print("  " + " ".join(f"{x['case']}:{x['errors']}/{x['words']}" for x in r["cases"]))
        for x in r["cases"]:
            if "hypothesis" in x:
                print(f"  [TESTO {x['case']}] {x['hypothesis']}")
    print("[NOTE] WER lessicale; stessa registrazione per ogni profilo, nessuna scelta automatica.")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Solo disponibilità modelli locali (default)")
    mode.add_argument("--record", action="store_true", help="Consenso esplicito a registrare le otto frasi di prova")
    p.add_argument("--models", choices=("base", "small"), nargs="+", default=["base", "small"])
    p.add_argument("--source", help="Sorgente PulseAudio esatta (default: BC-Master univoco)")
    p.add_argument("--show-text", action="store_true", help="Mostra trascrizioni solo nel terminale locale")
    args = p.parse_args(argv)
    if len(args.models) != len(set(args.models)):
        p.error("Specificare ciascun modello una sola volta")
    if args.show_text and not args.record:
        p.error("--show-text richiede --record")
    try:
        version = importlib.metadata.version("faster-whisper")
        from faster_whisper import WhisperModel
    except (ImportError, importlib.metadata.PackageNotFoundError):
        print("[CHECK] faster-whisper non disponibile nella virtualenv")
        return 2
    paths, missing = resolve_models(args.models)
    print(f"[CHECK] faster-whisper={version} CPU int8, solo modelli locali")
    for name in args.models:
        print(f"[MODEL {name}] {'READY' if name in paths else 'MISSING_LOCAL_FILES'}")
    if missing:
        print("[STOP] Modello/tokenizer locale mancante. Nessun download automatico e nessuna registrazione.")
        return 2
    if not args.record:
        return 0
    if not sys.stdin.isatty():
        p.error("--record richiede un terminale interattivo")
    # Import only for the explicitly requested foreground capture. This helper
    # reuses the existing local legacy VAD; it must run from the repository.
    from paky01_vad_studio_v01 import load_legacy_vad
    legacy = load_legacy_vad()
    mic = selected_source(args.source)
    ensure_no_capture()
    print("[CONSENSO] Otto frasi fisse, WAV temporanei locali, nessuna rete/TTS/RI. "
          "Chiudi gli altri test di acquisizione. Non pronunciare dati personali.")
    if input("Scrivi SI per iniziare: ").strip().upper() != "SI":
        print("[STOP] Registrazione non autorizzata.")
        return 0
    print(f"[HOST] load={os.getloadavg()} gain={CAPTURE_OPTIONS['input_gain']}x", flush=True)
    with tempfile.TemporaryDirectory(prefix="rgd_voice_it_stt_") as folder:
        cases = capture_cases(legacy, mic, Path(folder))
        reports = benchmark(cases, paths, WhisperModel, show_text=args.show_text)
        print_report(cases, reports)
    print(f"[HOST END] load={os.getloadavg()}")
    print("[DONE] WAV temporanei rimossi. Impostazioni Voice invariate.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n[STOP] Test annullato; nessuna modifica alla configurazione.", file=sys.stderr)
        raise SystemExit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, wave.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1)
