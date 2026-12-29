"""Host-neutral product regression: no implicit device or robot binding."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rgd_voice_lab import core, voice_profile, visual_feedback
from rgd_voice_lab import legacy_vad_studio


class UniversalHostTests(unittest.TestCase):
    def test_device_selection_is_exact_and_order_independent(self):
        for choices in (["mic-a", "mic-b"], ["mic-b", "mic-a"], ["mic-b"]):
            with patch.object(core, "endpoints", return_value=choices):
                self.assertEqual(core.select_endpoint("sources", "mic-b"), "mic-b")
                with self.assertRaises(RuntimeError):
                    core.select_endpoint("sources")
                with self.assertRaises(RuntimeError):
                    core.select_endpoint("sources", "missing-mic")
        with patch.object(core, "endpoints", return_value=["speaker-b"]):
            with self.assertRaises(RuntimeError):
                core.select_endpoint("sinks", "speaker-a")

    def test_discovery_does_not_bind_first_device(self):
        with patch.object(core, "endpoints", side_effect=[["mic-a", "mic-b"], ["speaker-a"]]):
            state = core.get_audio_state()
        self.assertTrue(state["available"])
        self.assertEqual(state["sources"], ["mic-a", "mic-b"])
        self.assertEqual(state["sinks"], ["speaker-a"])
        self.assertEqual(state["input_suggested"], "")
        self.assertEqual(state["output_suggested"], "")

    def test_explicit_scopes_are_separate_and_reject_cross_scope(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(core, "APP_HOME", Path(folder)), \
                patch.object(core, "availability", return_value="ready"):
            record = {"model_id": "piper:it_IT-serena-medium", "voice_id": "it_IT-serena-medium"}
            with patch.dict(os.environ, {"RGD_VOICE_INSTANCE_ID": "robot-alpha"}):
                self.assertIsNone(voice_profile.read())
                saved = voice_profile.save({**record, "robot_instance_id": "robot-alpha"})
                alpha = voice_profile.path()
                self.assertEqual(saved["robot_instance_id"], "robot-alpha")
            with patch.dict(os.environ, {"RGD_VOICE_INSTANCE_ID": "robot-beta"}):
                self.assertIsNone(voice_profile.read())
                with self.assertRaises(ValueError):
                    voice_profile.save({**record, "robot_instance_id": "robot-alpha"})
                voice_profile.save(record)
                self.assertNotEqual(alpha, voice_profile.path())
            with patch.dict(os.environ, {"RGD_VOICE_INSTANCE_ID": "robot-alpha"}):
                self.assertEqual(voice_profile.read(), saved)

    def test_default_and_invalid_scope(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(voice_profile.profile_id(), "local-host")
        for value in ("", "../outside", "robot/name", "Robot-Upper", "x"*65"):
            with patch.dict(os.environ, {"RGD_VOICE_INSTANCE_ID": value}):
                with self.assertRaises(ValueError):
                    voice_profile.path()

    def test_visual_socket_is_explicit_and_local(self):
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1000",
                                    "RGD_VOICE_VISUAL_FEEDBACK": "1"}, clear=True):
            with self.assertRaises(ValueError):
                visual_feedback.socket_path()
            with patch.object(visual_feedback._RELAY, "submit") as submit:
                self.assertFalse(visual_feedback.emit("playback_started"))
                submit.assert_not_called()
            for value in ("relative.sock", "/tmp/foreign.sock", "/run/user/1000/../bad.sock"):
                with patch.dict(os.environ, {"RGD_VOICE_VISUAL_SOCKET": value}):
                    with self.assertRaises(ValueError):
                        visual_feedback.socket_path()
            with patch.dict(os.environ, {"RGD_VOICE_VISUAL_SOCKET": "/run/user/1000/custom.sock"}):
                self.assertEqual(visual_feedback.socket_path(), Path("/run/user/1000/custom.sock"))

    def test_legacy_import_requires_explicit_file(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "RGD_VOICE_LEGACY_VAD_FILE"):
                legacy_vad_studio.load_legacy_vad()

    def test_active_package_has_no_pilot_specific_literals(self):
        package = Path(core.__file__).parent
        banned = ("paky-01", "paky01", "paky zero uno", "bc_master", "bc-master",
                  "bose", "csctek", "c920", "berkeley_humanoid", "60_ab_d2_0d_e2_01")
        for file in package.rglob("*"):
            if file.suffix not in (".py", ".js", ".html", ".css"):
                continue
            content = file.read_text(encoding="utf-8").casefold()
            for value in banned:
                self.assertNotIn(value, content, f"{file.name}: {value}")


if __name__ == "__main__":
    unittest.main()
