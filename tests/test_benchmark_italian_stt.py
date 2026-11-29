"""VOICE-0.5A.2 offline tests; no actual microphone, Whisper or network."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from rgd_voice_lab import benchmark_italian_stt as bench


def fixture(path, samples=(0, 16384, -32768, 32767), *, rate=16000, channels=1):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(struct.pack("<" + "h" * len(samples), *samples))


class MetricsTests(unittest.TestCase):
    def test_lexical_normalization_and_accents(self):
        self.assertEqual(bench.words("L’ITALIANO, e\u0300 chiaro!"), ["l", "italiano", "è", "chiaro"])
        self.assertEqual(bench.word_errors("L'italiano è chiaro.", "L’ITALIANO, è chiaro!"), (0, 4))
        self.assertEqual(bench.word_errors("È chiaro.", "E chiaro."), (1, 2))

    def test_insert_delete_substitute_and_empty(self):
        self.assertEqual(bench.word_errors("uno due tre", "uno quattro tre cinque"), (2, 3))
        self.assertEqual(bench.word_errors("uno due tre", ""), (3, 3))
        self.assertEqual(bench.word_errors("uno due tre", "uno tre"), (1, 3))
        self.assertEqual(bench.word_errors("uno", "uno due tre"), (2, 1))
        with self.assertRaises(ValueError):
            bench.word_errors("...", "testo")

    def test_signal_stats_pcm16(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "audio.wav"
            fixture(p)
            s = bench.wav_stats(p)
            self.assertAlmostEqual(s["seconds"], 4 / 16000)
            self.assertEqual(s["peak_pct"], 100.0)
            self.assertEqual(s["near_clip_pct"], 50.0)
            self.assertGreater(s["rms_pct"], 0)

    def test_wrong_format_empty_and_truncated_wav_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "audio.wav"
            fixture(p, rate=22050)
            with self.assertRaises(ValueError):
                bench.wav_stats(p)
            fixture(p, samples=())
            with self.assertRaises(ValueError):
                bench.wav_stats(p)
            fixture(p)
            p.write_bytes(p.read_bytes()[:-2])
            with self.assertRaises(ValueError):
                bench.wav_stats(p)

    def test_model_preflight_requires_local_tokenizer(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name in ("model.bin", "config.json"):
                (p / name).write_bytes(b"x")
            with patch.object(bench.core, "whisper_path", return_value=p):
                self.assertEqual(bench.resolve_models(["base"]), ({}, ["base"]))
                (p / "tokenizer.json").write_text("{}")
                self.assertEqual(bench.resolve_models(["base"]), ({"base": p}, []))


class CaptureTests(unittest.TestCase):
    def test_source_selection_never_falls_back_to_unrelated_device(self):
        match = bench.core.BIND_SOURCE_MATCH + "example"
        with patch.object(bench.core, "endpoints", return_value=["other", match]):
            self.assertEqual(bench.selected_source(None), match)
            self.assertEqual(bench.selected_source("other"), "other")
            with self.assertRaises(ValueError):
                bench.selected_source("missing")
        with patch.object(bench.core, "endpoints", return_value=["other"]):
            with self.assertRaises(ValueError):
                bench.selected_source(None)

    def test_active_capture_blocks_benchmark(self):
        with patch.object(bench.subprocess, "run", return_value=SimpleNamespace(stdout="1 2 3\n")):
            with self.assertRaisesRegex(RuntimeError, "Acquisizione"):
                bench.ensure_no_capture()
        with patch.object(bench.subprocess, "run", return_value=SimpleNamespace(stdout="")):
            bench.ensure_no_capture()

    def test_capture_reuses_legacy_options_and_only_accepted_samples(self):
        with tempfile.TemporaryDirectory() as d:
            legacy = Mock()
            guard = Mock()
            calls = []
            def capture(mic, path, **kwargs):
                calls.append((mic, path, kwargs))
                fixture(path, samples=(1234,) * 160)
                return {"duration": 0.01}
            legacy.capture_phrase.side_effect = capture
            # Retry the first recording, then accept the second.
            with patch.object(bench, "PROMPTS", (("01", "Prova italiana."),)):
                with redirect_stdout(io.StringIO()):
                    cases = bench.capture_cases(legacy, "mic", Path(d),
                        ask=Mock(side_effect=["", "r", "", ""]), guard=guard)
            self.assertEqual(len(cases), 1)
            self.assertEqual(cases[0].reference, "Prova italiana.")
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][2], bench.CAPTURE_OPTIONS)
            self.assertEqual(calls[0][1], calls[1][1])
            self.assertEqual(guard.call_count, 2)

    def test_operator_abort_before_capture(self):
        with tempfile.TemporaryDirectory() as d:
            legacy = Mock()
            guard = Mock()
            with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
                bench.capture_cases(legacy, "mic", Path(d), ask=lambda _: "q", guard=guard)
            legacy.capture_phrase.assert_not_called()
            guard.assert_not_called()


class BenchmarkTests(unittest.TestCase):
    def test_decode_consumes_lazy_segments(self):
        model = Mock()
        seen = []
        def segments():
            seen.append("consumed")
            yield SimpleNamespace(text=" Buongiorno ")
            yield SimpleNamespace(text=" mondo ")
        model.transcribe.return_value = (segments(), None)
        text, elapsed = bench.decode(model, Path("fixture.wav"), bench.PROFILES[0])
        self.assertEqual(text, "Buongiorno mondo")
        self.assertEqual(seen, ["consumed"])
        self.assertGreaterEqual(elapsed, 0)
        self.assertIsNone(model.transcribe.call_args.kwargs["language"])
        self.assertFalse(model.transcribe.call_args.kwargs["vad_filter"])
        self.assertFalse(model.transcribe.call_args.kwargs["condition_on_previous_text"])

    def test_all_profiles_same_cases_corpus_wer_and_no_transcripts_by_default(self):
        paths = {"base": Path("base"), "small": Path("small")}
        cases = [
            bench.Case("01", "uno", Path("01.wav"), {"seconds": 2.0}),
            bench.Case("02", "uno due tre", Path("02.wav"), {"seconds": 2.0}),
        ]
        calls = []
        def factory(path, **kwargs):
            self.assertEqual(kwargs, {"device": "cpu", "compute_type": "int8", "local_files_only": True})
            model = Mock()
            def transcribe(wav, **opts):
                calls.append((path, wav, opts["language"], opts["beam_size"]))
                text = "quattro" if wav == "01.wav" else "uno due tre"
                return (iter([SimpleNamespace(text=text)]), None)
            model.transcribe.side_effect = transcribe
            return model
        loader = Mock(side_effect=factory)
        reports = bench.benchmark(cases, paths, loader)
        self.assertEqual(loader.call_count, 2)
        self.assertEqual(len(reports), 5)
        self.assertEqual(len(calls), 15)  # one warmup + two timed cases per profile
        for r in reports:
            self.assertEqual(r["errors"], 1)
            self.assertEqual(r["words"], 4)
            self.assertEqual(r["wer_pct"], 25.0)  # not mean per-utterance WER (50%)
            self.assertEqual([c["case"] for c in r["cases"]], ["01", "02"])
            self.assertTrue(all("hypothesis" not in c for c in r["cases"]))
        self.assertIn(("base", "02.wav", None, 5), calls)
        self.assertIn(("small", "02.wav", "it", 5), calls)
        self.assertIn(("small", "02.wav", "it", 1), calls)

    def test_default_check_never_touches_audio_or_constructs_model(self):
        factory = Mock()
        module = SimpleNamespace(WhisperModel=factory)
        with patch.dict(sys.modules, {"faster_whisper": module}), \
             patch.object(bench.importlib.metadata, "version", return_value="test"), \
             patch.object(bench, "resolve_models", return_value=({"base": Path("base"), "small": Path("small")}, [])), \
             patch.object(bench, "selected_source") as source, \
             patch.object(bench, "capture_cases") as capture, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main([]), 0)
        factory.assert_not_called()
        source.assert_not_called()
        capture.assert_not_called()

    def test_missing_model_stops_before_audio(self):
        module = SimpleNamespace(WhisperModel=Mock())
        with patch.dict(sys.modules, {"faster_whisper": module}), \
             patch.object(bench.importlib.metadata, "version", return_value="test"), \
             patch.object(bench, "resolve_models", return_value=({}, ["base", "small"])), \
             patch.object(bench, "selected_source") as source, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(["--record"]), 2)
        source.assert_not_called()
        module.WhisperModel.assert_not_called()


if __name__ == "__main__":
    unittest.main()
