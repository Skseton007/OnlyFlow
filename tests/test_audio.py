import unittest
from unittest import mock

import numpy as np

from onlyflow import audio


class FakeStream:
    started = 0

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def start(self):
        FakeStream.started += 1

    def stop(self):
        pass

    def close(self):
        pass


class RecorderRecoveryTest(unittest.TestCase):
    def setUp(self):
        FakeStream.started = 0

    def test_a_stale_device_list_is_refreshed_and_the_microphone_opened_again(self):
        attempts = []

        def flaky_stream(**kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise audio.sd.PortAudioError("Invalid device")
            return FakeStream(**kwargs)

        info = {"default_samplerate": 48000.0, "max_input_channels": 2}
        with mock.patch.object(audio, "resolve_device", return_value=(3, "Realtek")), \
                mock.patch.object(audio.sd, "query_devices", return_value=info), \
                mock.patch.object(audio.sd, "InputStream", side_effect=flaky_stream), \
                mock.patch.object(audio, "refresh_devices") as refresh:
            recorder = audio.Recorder()
            recorder.start(None)
            self.assertEqual(len(attempts), 2)
            refresh.assert_called_once()
            self.assertTrue(recorder.active)
            self.assertEqual(recorder.device_name, "Realtek")

    def test_a_second_failure_is_reported(self):
        info = {"default_samplerate": 48000.0, "max_input_channels": 1}
        with mock.patch.object(audio, "resolve_device", return_value=(3, "Realtek")), \
                mock.patch.object(audio.sd, "query_devices", return_value=info), \
                mock.patch.object(audio.sd, "InputStream", side_effect=audio.sd.PortAudioError("gone")), \
                mock.patch.object(audio, "refresh_devices"):
            with self.assertRaises(audio.sd.PortAudioError):
                audio.Recorder().start(None)

    def test_audio_levels_and_resampling(self):
        chunk = (np.ones(960, np.float32) * 0.1).reshape(-1, 1)
        recorder = audio.Recorder()
        recorder._chunks, recorder._rate = [], 48000
        recorder._callback(chunk, 960, None, None)
        self.assertGreater(recorder.level, 0.5)
        out = audio.resample(np.ones(48000, np.float32) * 0.2, 48000)
        self.assertEqual(out.size, 16000)


if __name__ == "__main__":
    unittest.main()
