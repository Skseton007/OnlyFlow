"""Speech-to-text through Groq in Silent mode, and the power-mode rule for GPU/CPU."""

import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from onlyflow import cloudstt, controller as ctl, llm, netstate, power


class FakeSettings(dict):
    pass


def groq_chain():
    key = {"provider": "groq", "model": "", "key": llm.protect_key("gsk_test_123456"), "enabled": True, "base_url": ""}
    chain = llm.Chain(FakeSettings(api_keys=[key], ai_source="auto"))
    with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: True):
        chain.net.check()
    return chain


def controller(device, cloud="cpu", ready=True):
    c = ctl.Controller.__new__(ctl.Controller)
    c.settings = {"cloud_stt": cloud, "follow_power_mode": True, "device_ac": "cuda", "device_battery": "cpu"}
    c.chain = groq_chain()
    c.engine = SimpleNamespace(device=device, ready=ready)
    c._override = None
    return c


class CloudSttTest(unittest.TestCase):
    def test_used_on_the_cpu_only_by_default(self):
        self.assertIsNotNone(controller("cpu").cloud_stt_entry())
        self.assertIsNone(controller("cuda").cloud_stt_entry())
        self.assertIsNotNone(controller("cuda", cloud="always").cloud_stt_entry())
        self.assertIsNone(controller("cpu", cloud="off").cloud_stt_entry())

    def test_api_mode_sends_the_voice_online_on_any_processor(self):
        self.assertIsNotNone(controller("cuda", cloud="api").cloud_stt_entry())
        self.assertIsNotNone(controller(None, cloud="api", ready=False).cloud_stt_entry())

    def test_local_switch_keeps_the_voice_on_this_pc(self):
        c = controller("cpu", cloud="api")
        c.text_local = True
        self.assertIsNone(c.cloud_stt_entry())

    def _snap(self):
        return {"languages": ["en", "hi"], "cleanup": {"hinglish": True}, "output_language": "hinglish",
                "hinglish_words": [], "dictionary": [], "cloud_stt": "api"}

    def test_urdu_script_is_asked_again_as_hindi_not_sent_to_the_local_model(self):
        c = controller("cuda", cloud="api")
        answers = [("حانزين نيو", "arabic"), ("Haan bhai naya music", "hindi")]
        asked = []

        def fake(chain, audio, prompt="", language=""):
            asked.append(language)
            text, lang = answers.pop(0)
            return text, cloudstt._LANG.get(lang, lang)
        with mock.patch.object(cloudstt, "transcribe_any", fake):
            result = c._cloud_transcribe(np.ones(16000, np.float32) * 0.1, self._snap(), "")
        self.assertEqual(asked, ["", "hi"])
        self.assertEqual((result.text, result.language), ("Haan bhai naya music", "hi"))

    def test_roman_text_with_a_wrong_label_is_kept(self):
        c = controller("cuda", cloud="api")
        with mock.patch.object(cloudstt, "transcribe_any", lambda *a, **k: ("Haneasing new music", "arabic")):
            result = c._cloud_transcribe(np.ones(16000, np.float32) * 0.1, self._snap(), "")
        self.assertEqual((result.text, result.language), ("Haneasing new music", "hi"))

    def test_not_used_offline_or_in_local_mode(self):
        c = controller("cpu")
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: False):
            c.chain.net.check()
        self.assertIsNone(c.cloud_stt_entry())
        c = controller("cpu")
        c.chain._settings["ai_source"] = "local"
        self.assertIsNone(c.cloud_stt_entry())

    def test_engine_not_loaded_yet_follows_the_power_mode(self):
        c = controller(None, ready=False)
        with mock.patch.object(ctl, "mode_device", lambda: "cpu"):
            self.assertIsNotNone(c.cloud_stt_entry())
        with mock.patch.object(ctl, "mode_device", lambda: "cuda"):
            self.assertIsNone(c.cloud_stt_entry())

    def test_upload_is_a_wav_file(self):
        body, ctype = cloudstt._multipart({"model": "whisper-large-v3-turbo"},
                                          cloudstt._wav_bytes(np.zeros(1600, np.float32)))
        self.assertIn(b"RIFF", body)
        self.assertIn(b'name="model"', body)
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="))


class PowerModeTest(unittest.TestCase):
    def test_asus_modes(self):
        for name, device in (("Silent", "cpu"), ("Performance", "cuda"), ("Turbo", "cuda"), ("Balanced", None)):
            with mock.patch.object(power, "active_plan_name", lambda name=name: name):
                self.assertEqual(power.mode_device(), device, name)

    def test_the_mode_beats_the_charger_setting(self):
        c = controller("cpu")
        with mock.patch.object(ctl, "mode_device", lambda: "cuda"), mock.patch.object(ctl, "on_ac_power", lambda: False):
            self.assertEqual(c.wanted_device(), "cuda")
        with mock.patch.object(ctl, "mode_device", lambda: None), mock.patch.object(ctl, "on_ac_power", lambda: False):
            self.assertEqual(c.wanted_device(), "cpu")


if __name__ == "__main__":
    unittest.main()
