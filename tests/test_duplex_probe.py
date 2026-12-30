"""Offline guards and custody regressions; no real audio or module load."""
from __future__ import annotations

from array import array
from pathlib import Path
import math
import signal
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from rgd_voice_lab import duplex_probe as lab


class FakePulse:
    """Small control-plane double, never a physical acceptance result."""
    def __init__(self):
        self.base_source = {"name": "mic", "index": 1, "mute": False,
                            "volume": {"mono": {"value": 50000}}}
        self.base_sink = {"name": "speaker", "index": 2, "mute": False,
                          "monitor_source": "reference",
                          "volume": {"mono": {"value": 45000}}}
        self.base_monitor = {"name": "reference", "index": 3}
        self.args = None
        self.module_id = 17
        self.commands = []
        self.default_pair = ("mic", "speaker")
        self.foreign = [{"index": 9, "name": "module-echo-cancel",
                         "argument": "source_name=other sink_name=other2"}]
        self.outputs = []
        self.inputs = []

    def listing(self, kind):
        if kind == "sources":
            return [self.base_source, self.base_monitor] + (
                [{"name": self.args["source_name"], "index": 4},
                 {"name": "filter-monitor", "index": 6}] if self.args else [])
        if kind == "sinks":
            return [self.base_sink] + (
                [{"name": self.args["sink_name"], "index": 5,
                  "monitor_source": "filter-monitor"}] if self.args else [])
        if kind == "source-outputs":
            return self.inputs
        if kind == "sink-inputs":
            return self.outputs
        if kind == "modules":
            return self.foreign + (
                [{"name": "module-echo-cancel", "index": self.module_id,
                  "argument": " ".join(f"{k}={v}" for k, v in self.args.items())}]
                if self.args else [])
        raise AssertionError(kind)

    def defaults(self):
        return self.default_pair

    def command(self, *args, timeout=3):
        self.commands.append(args)
        if args[:2] == ("load-module", "module-echo-cancel"):
            self.args = dict(x.split("=", 1) for x in args[2:])
            return str(self.module_id)
        if args == ("unload-module", str(self.module_id)):
            self.args = None
            return ""
        if args == ("info",):
            return "Server Name: Pulse-compatible test\nServer Version: test"
        raise AssertionError(args)


class DuplexTests(unittest.TestCase):
    def test_module_inventory_uses_numeric_short_text_without_json_index(self):
        client = lab.Pulse.__new__(lab.Pulse)
        raw = ("536870916\tmodule-echo-cancel\tsource_master=mic sink_master=speaker "
               "source_name=rgd_test_source sink_name=rgd_test_sink aec_method=webrtc\t\n"
               "9\tmodule-native-protocol-unix\t\n")
        with patch.object(client, "command", return_value=raw) as cmd:
            rows = client.listing("modules")
        cmd.assert_called_once_with("list", "short", "modules")
        self.assertEqual(rows[0]["index"], 536870916)
        self.assertEqual(rows[1], {"index": 9, "name": "module-native-protocol-unix",
                                   "argument": ""})
        self.assertEqual(rows[0]["argument"].split()[-1], "aec_method=webrtc")
        self.assertEqual(lab.parse_modules(""), [])
        for bad in ("not-an-id module-test", "1", "1 module-a\n1 module-b",
                    "4294967295 module-invalid", "-1 module-invalid"):
            with self.assertRaises(RuntimeError):
                lab.parse_modules(bad)

    def test_module_inventory_real_multiline_native_shape(self):
        # Sanitized structure from the observed PipeWire short-list output.
        raw = (
            "1\tlibpipewire-module-rt\t{\n"
            "            nice.level = -11\n"
            "            rt.prio = 60\n"
            "            #rt.time.soft = -1\n"
            "        }\t\n"
            "2\tlibpipewire-module-protocol-native\t{\n"
            "            #sockets = [ { name = \"pipewire-0\" } ]\n"
            "\n"
            "\t}\t\n"
            "6\tlibpipewire-module-metadata\t\t\n"
            "20\tlibpipewire-module-link-factory\t{\n"
            "            #allow.link.passive = false\n"
            "\t}\t\n"
            "536870912\tmodule-always-sink\t\t\n"
            "536870916\tmodule-echo-cancel\tsource_master=mic sink_master=speaker "
            "source_name=rgd_test_source sink_name=rgd_test_sink aec_method=webrtc\t3\n"
        )
        rows = lab.parse_modules(raw.strip())
        self.assertEqual([x["index"] for x in rows], [1, 2, 6, 20, 536870912, 536870916])
        self.assertTrue(rows[0]["argument"].endswith("}"))
        self.assertIn("nice.level = -11", rows[0]["argument"])
        self.assertEqual(rows[2]["argument"], "")
        self.assertTrue(lab.module_match(rows[-1], {
            "source_master": "mic", "sink_master": "speaker",
            "source_name": "rgd_test_source", "sink_name": "rgd_test_sink",
            "aec_method": "webrtc",
        }))
        with self.assertRaises(RuntimeError):
            lab.parse_modules("1\tlibpipewire-module-rt\t{\n  nice.level = -11\n"
                              "2\tmodule-echo-cancel\t\t")
        with self.assertRaises(RuntimeError):
            lab.parse_modules("1\tmodule-a\t\t\n1\tmodule-b\t\t")

    def test_stream_owner_module_decimal_string_is_normalized_at_boundary(self):
        client = lab.Pulse.__new__(lab.Pulse)
        raw = '[{"index": 41, "source": 1, "owner_module": "536870916", "corked": false}]'
        with patch.object(client, "command", return_value=raw):
            rows = client.listing("source-outputs")
        self.assertTrue(lab.module_route(rows, "source", 536870916, 1))
        self.assertEqual(lab.check_routes(rows, "source", {}, 536870916, 1), set())
        for invalid in (None, True, "-1", "4294967295", "1.0", "abc", 0xFFFFFFFF):
            self.assertIsNone(lab.pulse_index(invalid))

    def test_module_short_inventory_supports_exact_lookup_and_cleanup(self):
        p = FakePulse()
        p.module_id = 536870916
        original = p.listing
        def listing(kind):
            rows = original(kind)
            if kind == "modules":
                return lab.parse_modules("\n".join(
                    f"{r['index']}\t{r['name']}\t{r.get('argument', '')}" for r in rows))
            return rows
        with patch.object(p, "listing", side_effect=listing):
            with lab.temporary_aec(p, "mic", "speaker") as (_, _, mid):
                self.assertEqual(mid, 536870916)
        self.assertIsNone(p.args)
        self.assertEqual(p.commands[-1], ("unload-module", "536870916"))

    def test_explicit_pair_uses_server_monitor_relation(self):
        p = FakePulse()
        source, sink, monitor = lab.pair(p, "mic", "speaker")
        self.assertEqual((source["index"], sink["index"], monitor["index"]), (1, 2, 3))
        p.base_sink["monitor_source"] = 3
        self.assertEqual(lab.pair(p, "mic", "speaker")[2]["name"], "reference")
        with self.assertRaises(ValueError):
            lab.pair(p, "reference", "speaker")
        for value in ("@DEFAULT_SOURCE@", "a b", "../foo/bar", ""):
            with self.assertRaises(ValueError):
                lab.endpoint_name(value)
        with self.assertRaises(RuntimeError):
            lab.pair(p, "missing", "speaker")

    def test_occupied_host_prevents_filter_creation(self):
        p = FakePulse()
        p.inputs = [{"index": 1}]
        with self.assertRaisesRegex(RuntimeError, "stream audio"):
            with lab.temporary_aec(p, "mic", "speaker"):
                self.fail("loaded")
        self.assertEqual(p.commands, [])

    def test_diagnostics_distinguish_selected_monitor_and_other_route(self):
        p = FakePulse()
        original = p.listing
        def listing(kind):
            rows = original(kind)
            if kind == "sources":
                return rows + [{"name": "unrelated-virtual-monitor", "index": 30}]
            return rows
        p.inputs = [
            {"index": 100, "source": 1, "corked": False, "properties": {"application.name": "Recorder"}},
            {"index": 101, "source": 3, "corked": True},
            {"index": 102, "source": 30, "owner_module": 9, "corked": True},
            {"index": 103, "source": 999},
        ]
        p.outputs = [{"index": 200, "sink": 2, "corked": False}]
        with patch.object(p, "listing", side_effect=listing):
            rows = lab.stream_diagnostics(p, "mic", "speaker")
        self.assertEqual([x["relation"] for x in rows], [
            "selected_route", "selected_route", "other_route_unverified",
            "route_unclassified", "selected_route"])
        self.assertEqual(rows[2]["module"], "module-echo-cancel")
        self.assertEqual(rows[2]["endpoint"], "unrelated-virtual-monitor")
        self.assertTrue(rows[2]["corked"])
        self.assertEqual(rows[0]["application"], "Recorder")

    def test_unrelated_stream_is_reported_not_implicitly_admitted(self):
        p = FakePulse()
        p.inputs = [{"index": 42, "source": 999, "corked": True}]
        with patch.object(lab, "print_stream_diagnostics") as show:
            with self.assertRaisesRegex(RuntimeError, "benchmark richiede isolamento"):
                lab.quiet(p, "mic", "speaker")
        self.assertEqual(show.call_args.args[0][0]["stream"], 42)
        self.assertEqual(show.call_args.args[0][0]["relation"], "route_unclassified")
        self.assertEqual(p.commands, [])

    def test_temporary_filter_exact_cleanup_preserves_foreign(self):
        p = FakePulse()
        with lab.temporary_aec(p, "mic", "speaker") as (source, sink, mid):
            self.assertEqual(mid, 17)
            self.assertEqual(p.args["source_master"], "mic")
            self.assertEqual(p.args["sink_master"], "speaker")
            self.assertEqual(p.args["aec_method"], "webrtc")
            self.assertEqual(lab.pair(p, source, sink)[2]["name"], "filter-monitor")
        self.assertIsNone(p.args)
        self.assertEqual(p.commands[-1], ("unload-module", "17"))
        self.assertEqual(p.listing("modules"), p.foreign)

    def test_cleanup_on_trial_error(self):
        p = FakePulse()
        with self.assertRaisesRegex(ValueError, "experiment interrupted"):
            with lab.temporary_aec(p, "mic", "speaker"):
                raise ValueError("experiment interrupted")
        self.assertIsNone(p.args)

    def test_timeout_after_creation_recovers_only_exact_filter(self):
        p = FakePulse()
        real = p.command
        def command(*args, **kwargs):
            result = real(*args, **kwargs)
            if args[0] == "load-module":
                raise subprocess.TimeoutExpired("pactl", 10)
            return result
        with patch.object(p, "command", side_effect=command):
            with self.assertRaises(subprocess.TimeoutExpired):
                with lab.temporary_aec(p, "mic", "speaker"):
                    self.fail("entered")
        self.assertIsNone(p.args)
        self.assertEqual(p.commands[-1], ("unload-module", "17"))

    def test_matching_module_requires_exact_masters_and_names(self):
        args = lab.module_args("mic", "speaker", "abc")
        row = {"name": "module-echo-cancel",
               "argument": " ".join(f"{k}={v}" for k, v in args.items())}
        self.assertTrue(lab.module_match(row, args))
        self.assertFalse(lab.module_match({**row, "argument": row["argument"].replace(
            "source_master=mic", "source_master=other")}, args))

    def test_routes_identity_target_corked_and_foreign(self):
        expected = {"probe": (SimpleNamespace(pid=42), 4)}
        stream = {"source": 4, "corked": False, "properties": {
            "application.name": "probe", "application.process.id": "42"}}
        self.assertEqual(lab.check_routes([stream], "source", expected), {"probe"})
        self.assertEqual(lab.check_routes([{**stream, "corked": True}], "source", expected), set())
        for rows in ([{**stream, "source": 1}], [stream, stream],
                     [{**stream, "properties": {"application.name": "probe",
                                                "application.process.id": "99"}}],
                     [{"source": 3, "properties": {}}]):
            with self.assertRaises(RuntimeError):
                lab.check_routes(rows, "source", expected)
        master = {"owner_module": 17, "source": 1, "corked": False}
        self.assertEqual(lab.check_routes([stream, master], "source", expected, 17, 1), {"probe"})
        self.assertTrue(lab.module_route([master], "source", 17, 1))
        self.assertFalse(lab.module_route([master], "source", 18, 1))

    def test_stop_all_attempts_every_owned_process_on_failure(self):
        one, two = object(), object()
        with patch.object(lab, "stop_process", side_effect=[RuntimeError("test"), None]) as stop:
            with self.assertRaisesRegex(RuntimeError, "Pulizia audio"):
                lab.stop_all([(one, True), (two, False)])
        self.assertEqual([x.args for x in stop.call_args_list], [(two, False), (one, True)])

    def test_pcm_metrics_and_truncated_wav(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "signal.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(lab.RATE)
                w.writeframes(b"\x00\x20" * lab.RATE)
            result = lab.pcm_stats(path)
            self.assertEqual(result["seconds"], 1)
            self.assertEqual(result["rms_pct"], 25)
            self.assertEqual(result["initial_halfsecond_rms_pct"], 25)
            self.assertEqual(result["near_clip_pct"], 0)
            path.write_bytes(path.read_bytes()[:-2])
            with self.assertRaises(RuntimeError):
                lab.pcm_stats(path)

    def test_startup_saturation_is_localized_without_hiding_full_window(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "startup.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(lab.RATE)
                w.writeframes(b"\x00\x80" * (lab.RATE // 2) +
                              b"\x00\x00" * (lab.RATE * 3 // 2))
            stats = lab.pcm_stats(path)
        self.assertEqual(stats["near_clip_pct"], 25)
        self.assertEqual(stats["halfsecond_windows"][0]["near_clip_pct"], 100)
        self.assertEqual(stats["halfsecond_windows"][0]["mean_pct_fs"], -100)
        self.assertEqual(stats["halfsecond_windows"][1]["near_clip_pct"], 0)
        self.assertEqual(stats["seconds"], 2)

    def test_startup_ready_boundary_requires_stable_preplayback_samples(self):
        half = lab.STARTUP_WINDOW_FRAMES
        clipped = array("h", [-32768]) * half
        dc = array("h", [-10000]) * half
        quiet = array("h", [100, -100]) * (half // 2)
        self.assertIsNone(lab.ready_prefix(clipped + dc + quiet))
        self.assertIsNone(lab.ready_prefix(clipped + dc + dc + quiet))
        self.assertEqual(lab.ready_prefix(clipped + dc + quiet + quiet), 4 * half)
        self.assertIsNone(lab.ready_prefix(quiet * 4, reference=True))
        silence = array("h", [0]) * half
        self.assertEqual(lab.ready_prefix(silence * 4, reference=True), 4 * half)
        self.assertIsNone(lab.ready_prefix(silence * 3, reference=True))
        # A partial subsequent window is not silently discarded.
        self.assertEqual(lab.ready_prefix(quiet * 4 + clipped[:100]), 4 * half)

    def test_startup_live_raw_preserves_complete_final_capture(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            paths = {"mic": folder / "mic.pcm", "reference": folder / "ref.pcm"}
            self.assertEqual(len(lab.read_raw_capture(paths["mic"], live=True)), 0)
            paths["mic"].write_bytes(b"\x00\x80" * (lab.RATE // 2)
                                      + b"\x00\x00" * (lab.RATE * 3 // 2) + b"\x00")
            paths["reference"].write_bytes(b"\x00\x00" * (lab.RATE * 2))
            captures, offsets = lab.startup_snapshot(paths)
            self.assertEqual(offsets, {"mic": lab.RATE * 2, "reference": lab.RATE * 2})
            self.assertEqual(lab.summarize_pcm(captures["mic"])["near_clip_pct"], 25)
            with self.assertRaises(RuntimeError):
                lab.read_raw_capture(paths["mic"])
            with paths["mic"].open("ab") as out:
                out.write(b"\x80")
            full = lab.read_raw_capture(paths["mic"])
            self.assertEqual(lab.summarize_pcm(full[offsets["mic"]:])["near_clip_pct"], 100)

    def test_playback_sample_has_headroom_without_resampling_or_boost(self):
        with tempfile.TemporaryDirectory() as d:
            raw, output = Path(d) / "raw.wav", Path(d) / "play.wav"
            rate = 22050
            for value, expected_peak in ((b"\x00\x80", 50.0), (b"\x00\x20", 25.0)):
                with wave.open(str(raw), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(value * rate * 4)
                original = raw.read_bytes()
                report = lab.prepare_playback_sample(raw, output)
                self.assertEqual(raw.read_bytes(), original)
                self.assertEqual(report["frames"], rate * 4)
                self.assertEqual(report["sample_rate"], rate)
                self.assertEqual(report["playback_peak_pct"], expected_peak)
                self.assertLessEqual(report["attenuation_db"], 0)
                self.assertEqual(report["sha256"], lab.hashlib.sha256(output.read_bytes()).hexdigest())
                with wave.open(str(output), "rb") as w:
                    self.assertEqual(w.getframerate(), rate)
                    self.assertEqual(w.getnframes(), rate * 4)
            self.assertEqual(report["attenuation_db"], 0)

    def test_reference_gate_distinguishes_absence_and_clipping(self):
        mic = {"seconds": 10}
        ref = {"seconds": 10, "rms_pct": 15, "near_clip_pct": 0}
        self.assertEqual(lab.reference_issues(mic, ref), [])
        self.assertEqual(lab.reference_issues(mic, {**ref, "rms_pct": 0}),
                         ["reference_below_rms_threshold"])
        self.assertEqual(lab.reference_issues(mic, {**ref, "near_clip_pct": .001}),
                         ["reference_near_clip"])
        self.assertEqual(lab.reference_issues(mic, {**ref, "seconds": 1}),
                         ["capture_windows_not_comparable"])

    def test_comparison_requires_route_levels_and_no_clipping(self):
        mixer = {"input": {"mute": False, "volume_values": {"mono": 1}},
                 "output": {"mute": False, "volume_values": {"mono": 2}}}
        raw = {"window_mic_to_reference_db": -10,
               "microphone": {"seconds": 10, "near_clip_pct": 0},
               "speaker_monitor": {"rms_pct": 5, "seconds": 10},
               "master_mixer_before": mixer, "master_mixer_stable": True, "startup_ready": True}
        filtered = {**raw, "window_mic_to_reference_db": -25,
                    "aec_master_route_observed": True}
        good = lab.compare(raw, filtered)
        self.assertTrue(good["comparable_windows"])
        self.assertEqual(good["relative_residual_reduction_db"], 15)
        self.assertFalse(good["aec_quality_verified"])
        self.assertFalse(good["double_talk_tested"])
        for bad in ({**filtered, "aec_master_route_observed": False},
                    {**filtered, "startup_ready": False},
                    {**filtered, "master_mixer_stable": False},
                    {**filtered, "microphone": {"seconds": 10, "near_clip_pct": .1}},
                    {**filtered, "speaker_monitor": {"rms_pct": 20, "seconds": 10}}):
            self.assertIsNone(lab.compare(raw, bad)["relative_residual_reduction_db"])

    def test_default_check_no_capture_or_module_mutation(self):
        p = FakePulse()
        with patch.object(lab, "Pulse", return_value=p), \
                patch.object(lab, "trial") as trial, \
                patch.object(lab.piper_engine.ENGINE, "synthesize_wav") as synth:
            self.assertEqual(lab.main(["--check", "--source", "mic", "--sink", "speaker"]), 0)
        self.assertEqual(p.commands, [("info",)])
        trial.assert_not_called()
        synth.assert_not_called()

    def test_inventory_preserves_explicit_pair_and_unselected_mode(self):
        p = FakePulse()
        p.inputs = [{"index": 41, "source": 1, "corked": False}]
        p.outputs = [{"index": 42, "sink": 2, "corked": False}]
        with patch.object(lab, "print_stream_diagnostics") as show:
            lab.inventory(p, "mic", "speaker")
            selected = show.call_args.args[0]
            self.assertEqual([x["endpoint"] for x in selected], ["mic", "speaker"])
            self.assertEqual([x["relation"] for x in selected],
                             ["selected_route", "selected_route"])
            lab.inventory(p)
            unselected = show.call_args.args[0]
            self.assertEqual([x["endpoint"] for x in unselected], ["mic", "speaker"])
            self.assertEqual([x["relation"] for x in unselected],
                             ["route_unclassified", "route_unclassified"])
        self.assertEqual(p.commands, [("info",), ("info",)])

    def test_declined_consent_no_capture_synthesis_or_filter(self):
        p = FakePulse()
        with patch.object(lab, "Pulse", return_value=p), \
                patch.object(lab.sys.stdin, "isatty", return_value=True), \
                patch.object(lab.core, "availability", return_value="ready"), \
                patch("builtins.input", return_value="NO"), \
                patch.object(lab, "trial") as trial, \
                patch.object(lab.piper_engine.ENGINE, "synthesize_wav") as synth:
            self.assertEqual(lab.main(["--run", "--source", "mic", "--sink", "speaker",
                                       "--compare-aec"]), 0)
        self.assertEqual(p.commands, [])
        trial.assert_not_called()
        synth.assert_not_called()


if __name__ == "__main__":
    unittest.main()
