"""Offline matched digital gain tests; no real audio/model/provider calls."""
from array import array
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from rgd_voice_lab import benchmark_audio_gain as lab


class GainTests(unittest.TestCase):
    def test_identity_and_no_mutation(self):
        raw = array("h", [-32768, -1, 0, 1, 32767])
        got, count = lab.apply_gain(raw, 1)
        self.assertEqual(got, raw)
        self.assertIsNot(got, raw)
        self.assertEqual(count, 0)
        self.assertEqual(lab.signal_stats(got)["near_clip_pct"], 40)

    def test_signed_saturation(self):
        raw = array("h", [-20000, -10923, -100, 0, 100, 10923, 20000])
        got, count = lab.apply_gain(raw, 3)
        self.assertEqual(list(got), [-32768, -32768, -300, 0, 300, 32767, 32767])
        self.assertEqual(count, 4)
        self.assertAlmostEqual(lab.signal_stats(got, count)["clip_pct"], 400 / 7)
        self.assertEqual(raw[0], -20000)

    def test_reject_invalid_gain(self):
        for gain in (0, -1, 2, 6.0, True, 25):
            with self.subTest(gain=gain), self.assertRaises(ValueError):
                lab.apply_gain(array("h", [1]), gain)

    def test_rms_peak_and_ratio(self):
        raw = array("h", [100, -100, 100, -100])
        noise = array("h", [10, -10])
        for gain in lab.GAINS:
            s, c = lab.apply_gain(raw, gain)
            n, nc = lab.apply_gain(noise, gain)
            stats = lab.signal_stats(s, c)
            ns = lab.signal_stats(n, nc)
            self.assertAlmostEqual(stats["rms_pct"], 100 * gain * 100 / 32768)
            self.assertEqual(stats["peak_pct"], stats["rms_pct"])
            self.assertAlmostEqual(lab.level_ratio_db(stats["rms_pct"], ns["rms_pct"]), 20)
        self.assertIsNone(lab.level_ratio_db(1, 0))
        self.assertIsNone(lab.level_ratio_db(0, 1))

    def test_lexical_cer(self):
        self.assertEqual(lab.character_errors("Ciao, MÒNDO!", "ciao mòndo"), (0, 9))
        self.assertEqual(lab.character_errors("ciao", ""), (4, 4))
        self.assertEqual(lab.character_errors("è", "e"), (1, 1))

    def test_empty_signal(self):
        with self.assertRaises(ValueError):
            lab.signal_stats(array("h"))

    def test_roundtrip_and_bad_wave(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.wav"
            source = array("h", [-32768, -1, 0, 1, 32767])
            lab.write_pcm(path, source)
            self.assertEqual(lab.read_pcm(path), source)
            path.write_bytes(path.read_bytes()[:-2])
            with self.assertRaises(ValueError):
                lab.read_pcm(path)
            with wave.open(str(path), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\0" * 8)
            with self.assertRaises(ValueError):
                lab.read_pcm(path)

    def test_explicit_capture_reuses_owner_guard(self):
        seen = []
        def guard():
            seen.append("guard")
        def capture(source, seconds, path):
            seen.append((source, seconds))
            lab.write_pcm(path, array("h", [100]) * (lab.RATE * seconds))
        with tempfile.TemporaryDirectory() as d:
            got = lab.capture_one("explicit-source", 2, Path(d) / "x.wav",
                                  guard=guard, capture=capture)
        self.assertEqual(seen, ["guard", ("explicit-source", 2)])
        self.assertEqual(len(got), lab.RATE * 2)

    def test_occupied_guard_blocks_capture(self):
        with tempfile.TemporaryDirectory() as d:
            def guard():
                raise RuntimeError("occupied")
            with self.assertRaises(RuntimeError):
                lab.capture_one("explicit", 2, Path(d) / "x.wav", guard=guard,
                                capture=lambda *args: self.fail("opened capture"))

    def test_decode_lazy_iterator_and_missing_diagnostics(self):
        class Model:
            def transcribe(self, path, **kwargs):
                self.kwargs = kwargs
                return iter([SimpleNamespace(text=" Ciao ", avg_logprob=-0.4,
                                             no_speech_prob=0.1, compression_ratio=1.1),
                             SimpleNamespace(text=" mondo ", avg_logprob=float("nan"))]), None
        m = Model()
        text, elapsed, diag = lab.decode(m, Path("unused"))
        self.assertEqual(text, "Ciao mondo")
        self.assertEqual(m.kwargs, dict(task="transcribe", language="it", beam_size=5,
                                        vad_filter=False, condition_on_previous_text=False))
        self.assertGreaterEqual(elapsed, 0)
        self.assertEqual(diag["mean_segment_logprob"], -0.4)
        self.assertEqual(diag["max_no_speech_prob"], 0.1)
        self.assertEqual(diag["segments"], 2)

    def test_matched_matrix_rotation_and_privacy(self):
        seen = []
        class Model:
            def transcribe(self, path, **kwargs):
                seen.append(list(lab.read_pcm(Path(path))))
                return iter([SimpleNamespace(text="ciao")]), None
        def factory(path, **kwargs):
            self.assertEqual(kwargs, dict(device="cpu", compute_type="int8", local_files_only=True))
            return Model()
        a, b = array("h", [10, -10]), array("h", [20, -20])
        noise = (array("h", [1, -1]), array("h", [2, -2]))
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            rows, floors, load, warm = lab.experiment(
                [("a", "ciao", a), ("b", "ciao", b)], noise, folder, Path("model"), factory)
            self.assertFalse((folder / "derived.wav").exists())
            self.assertEqual(seen[0], [60, -60])
            self.assertEqual(seen[1:8], [[10*g, -10*g] for g in lab.GAINS])
            rotated = lab.GAINS[1:] + lab.GAINS[:1]
            self.assertEqual(seen[8:], [[20*g, -20*g] for g in rotated])
            for gain in lab.GAINS:
                self.assertEqual(len(rows[gain]), 2)
                self.assertNotIn("hypothesis", rows[gain][0])
                s = lab.summarize(rows[gain], floors[gain])
                self.assertEqual(s["errors"], 0)
                self.assertEqual(s["cer_pct"], 0)
                self.assertEqual(s["clip_cases"], 0)
                self.assertTrue(math.isfinite(s["ratio_db"]))
        self.assertEqual(list(a), [10, -10])

    def test_show_text_opt_in_and_cleanup_on_error(self):
        class Model:
            def transcribe(self, path, **kwargs):
                return iter([SimpleNamespace(text="ciao")]), None
        cases = [("a", "ciao", array("h", [100, -100]))]
        noise = (array("h", [1]), array("h", [1]))
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            rows, _, _, _ = lab.experiment(cases, noise, folder, Path("model"),
                                           lambda *args, **kwargs: Model(), show_text=True)
            self.assertEqual(rows[1][0]["hypothesis"], "ciao")
            with patch.object(lab, "decode", side_effect=RuntimeError("test")):
                with self.assertRaises(RuntimeError):
                    lab.experiment(cases, noise, folder, Path("model"),
                                   lambda *args, **kwargs: Model())
            self.assertFalse((folder / "derived.wav").exists())

    def test_record_requires_explicit_source(self):
        with self.assertRaises(SystemExit) as exc:
            lab.main(["--record"])
        self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
