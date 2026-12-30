"""Quick audible preview: real loopback handler and offline provider/player doubles."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from rgd_voice_lab import core, quick_preview as preview, server


LOCAL = {"model_id": "piper:it_IT-serena-medium",
         "voice_id": "it_IT-serena-medium", "text": "Ciao. Come stai?"}
CLOUD = {"model_id": "el:eleven_flash_v2_5",
         "voice_id": "test_voice_123", "text": "Ciao."}


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home = patch.object(core, "APP_HOME", Path(self.home.name))
        home.start()
        self.addCleanup(home.stop)

    def test_piper_reuses_stream_and_records_once_without_wav(self):
        metrics = {"mode": "progressive_pcm", "synthesis_seconds": .2,
                   "first_write_seconds": .15, "audio_seconds": 2.0,
                   "chunk_trace": [{"produced_seconds": .12}]}
        with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                patch.object(core, "require_ready"), \
                patch.object(preview.progressive_audio, "speak", return_value=metrics) as stream, \
                patch.object(core, "synthesize") as synth, \
                patch.object(core, "playback") as play, \
                patch.object(preview.pricing, "record", return_value={}) as ledger:
            result = preview.listen(LOCAL, "speaker-a")
        self.assertEqual(result["mode"], "progressive_pcm")
        self.assertEqual(result["sink"], "speaker-a")
        self.assertGreaterEqual(result["first_pcm_seconds"], .12)
        self.assertGreaterEqual(result["first_write_seconds"], .15)
        self.assertIsNone(result["playback_request_seconds"])
        self.assertFalse(result["physical_audio_observed"])
        self.assertEqual(stream.call_args.args[1:3], (LOCAL["text"], "speaker-a"))
        synth.assert_not_called()
        play.assert_not_called()
        ledger.assert_called_once()

    def test_cloud_requires_consent_before_any_provider_or_device_call(self):
        with patch.object(core, "endpoints") as devices, \
                patch.object(core, "require_ready") as ready, \
                patch.object(core, "synthesize") as synth:
            with self.assertRaisesRegex(ValueError, "conferma"):
                preview.listen(CLOUD, "speaker-a")
        devices.assert_not_called()
        ready.assert_not_called()
        synth.assert_not_called()

    def test_cloud_confirmed_full_wav_uses_existing_provider_and_removes_temp(self):
        paths = []
        def generate(model, text, voice, path, *, controls):
            paths.append(path)
            path.write_bytes(b"synthetic wav")
            return {"seconds": .1, "duration": .5, "cost_estimate": {"estimated_usd": .01}}
        def play(path, sink):
            self.assertTrue(path.is_file())
            self.assertEqual(sink, "speaker-a")
        with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                patch.object(core, "require_ready"), \
                patch.object(core, "synthesize", side_effect=generate) as synth, \
                patch.object(core, "playback", side_effect=play) as output, \
                patch.object(preview.progressive_audio, "speak") as stream, \
                patch.object(preview.pricing, "record") as ledger:
            result = preview.listen({**CLOUD, "confirm_cloud": True}, "speaker-a")
        self.assertEqual(result["mode"], "full_wav")
        self.assertIsNone(result["first_write_seconds"])
        self.assertIsNotNone(result["playback_request_seconds"])
        self.assertEqual(result["cost_estimate"]["estimated_usd"], .01)
        self.assertFalse(paths[0].exists())
        self.assertFalse(paths[0].parent.exists())
        self.assertFalse((core.APP_HOME / "clips").exists())
        self.assertIsNone(synth.call_args.kwargs["controls"])
        synth.assert_called_once()
        output.assert_called_once()
        stream.assert_not_called()
        ledger.assert_not_called()

    def test_piper_fallback_preserves_controls_and_does_not_double_count(self):
        controls = {"speed": 1.1}
        def fallback(profile, text, sink, *, fallback):
            self.assertEqual(profile["controls"]["speed"], 1.1)
            synth, played, elapsed = fallback()
            return {"mode": "full_wav_fallback", "fallback_reason": "speed_pitch_require_full_wav",
                    "synthesis_seconds": synth, "playback_seconds": played, "total_seconds": elapsed}
        with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                patch.object(core, "require_ready"), \
                patch.object(preview.progressive_audio, "speak", side_effect=fallback), \
                patch.object(core, "synthesize", return_value={"seconds": .1, "duration": 1.0}) as synth, \
                patch.object(core, "playback") as play, \
                patch.object(preview.pricing, "record") as ledger, \
                patch("rgd_voice_lab.voice_controls.shutil.which", return_value="/test/ffmpeg"):
            result = preview.listen({**LOCAL, "controls": controls}, "speaker-a")
        self.assertEqual(result["mode"], "full_wav_fallback")
        self.assertEqual(synth.call_args.kwargs["controls"], controls)
        synth.assert_called_once()
        play.assert_called_once()
        ledger.assert_not_called()

    def test_stream_error_is_not_replayed_and_slot_released(self):
        with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                patch.object(core, "require_ready"), \
                patch.object(preview.progressive_audio, "speak", side_effect=RuntimeError("partial audio failure")), \
                patch.object(core, "synthesize") as synth, \
                patch.object(core, "playback") as play:
            with self.assertRaisesRegex(RuntimeError, "partial audio failure"):
                preview.listen(LOCAL, "speaker-a")
        synth.assert_not_called()
        play.assert_not_called()
        with preview.audio_slot():
            pass

    def test_busy_rejects_without_queuing_and_missing_sink_never_generates(self):
        with preview.audio_slot(), patch.object(core, "endpoints") as devices:
            with self.assertRaises(preview.AudioBusy):
                preview.listen(LOCAL, "speaker-a")
            devices.assert_not_called()
        with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                patch.object(core, "require_ready") as ready, \
                patch.object(core, "synthesize") as synth:
            for sink in ("", "disconnected"):
                with self.assertRaises(RuntimeError):
                    preview.listen(LOCAL, sink)
        ready.assert_not_called()
        synth.assert_not_called()

    def test_rejects_stt_unknown_voice_and_sink_override(self):
        with patch.object(core, "endpoints") as devices:
            for data in ({**LOCAL, "model_id": "fw:base:5"},
                         {**LOCAL, "voice_id": "wrong"},
                         {**LOCAL, "sink": "override"},
                         {**LOCAL, "text": "x"*651}):
                with self.assertRaises(ValueError):
                    preview.listen(data, "speaker-a")
        devices.assert_not_called()


class PreviewHttpTests(unittest.TestCase):
    def test_actual_route_requires_local_header_and_cloud_consent(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(core, "APP_HOME", Path(folder)):
            server.ensure_dirs()
            httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{httpd.server_port}"
            def post(payload, *, setup=True, origin=None):
                headers = {"Content-Type": "application/json"}
                if setup:
                    headers["X-Voice-Lab-Setup"] = "local"
                if origin:
                    headers["Origin"] = origin
                req = Request(base + "/api/preview", data=json.dumps(payload).encode(),
                              headers=headers, method="POST")
                with urlopen(req, timeout=5) as response:
                    return json.load(response)
            try:
                with patch.object(core, "endpoints", return_value=["speaker-a"]), \
                        patch.object(core, "require_ready"), \
                        patch.object(core, "synthesize", return_value={"seconds": .1, "duration": .2}) as synth, \
                        patch.object(core, "playback") as play, \
                        patch.object(server, "get_settings", return_value={"sink": "speaker-a"}):
                    for payload, setup, origin, code in (
                        (LOCAL, False, None, 403),
                        (LOCAL, True, "https://foreign.example", 403),
                        (CLOUD, True, None, 400),
                    ):
                        with self.assertRaises(HTTPError) as error:
                            post(payload, setup=setup, origin=origin)
                        self.assertEqual(error.exception.code, code)
                    synth.assert_not_called()
                    play.assert_not_called()
                    with preview.audio_slot():
                        with self.assertRaises(HTTPError) as error:
                            post(LOCAL)
                        self.assertEqual(error.exception.code, 409)
                    result = post({**CLOUD, "confirm_cloud": True})
                    self.assertEqual(result["mode"], "full_wav")
                    self.assertNotIn("clip_id", result)
                    synth.assert_called_once()
                    play.assert_called_once()
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(3)


if __name__ == "__main__":
    unittest.main()
