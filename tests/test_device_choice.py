import unittest
from unittest import mock

from onlyflow import controller as ctl
from onlyflow.controller import Controller


class FakeEngine:
    def __init__(self, device):
        self.running = self.ready = True
        self.device = device
        self.restarts = []

    def restart(self, reason=""):
        self.restarts.append(reason)


def make(device, ac, settings=None):
    c = Controller.__new__(Controller)
    # these tests are about the charger rule, so the ASUS power-mode rule is off (see test_cloud_stt for that one)
    c.settings = {"device_ac": "cuda", "device_battery": "cpu", "follow_power_mode": False, **(settings or {})}
    c.engine = FakeEngine(device)
    c._override, c._gpu_retry_after = None, 0.0
    return c


class DeviceChoiceTest(unittest.TestCase):
    def test_power_source_picks_the_processor(self):
        c = make("cuda", True)
        with mock.patch.object(ctl, "on_ac_power", return_value=False):
            self.assertEqual(c.wanted_device(), "cpu")
        with mock.patch.object(ctl, "on_ac_power", return_value=True):
            self.assertEqual(c.wanted_device(), "cuda")

    def test_unplugging_moves_a_gpu_engine_to_the_cpu(self):
        c = make("cuda", False)
        with mock.patch.object(ctl, "on_ac_power", return_value=False):
            self.assertTrue(c._sync_device())
        self.assertEqual(len(c.engine.restarts), 1)

    def test_plugging_in_moves_a_cpu_engine_to_the_gpu_only_if_it_is_available(self):
        c = make("cpu", True)
        with mock.patch.object(ctl, "on_ac_power", return_value=True):
            with mock.patch.object(ctl, "gpu_available", return_value=False):
                self.assertFalse(c._sync_device())
            with mock.patch.object(ctl, "gpu_available", return_value=True):
                self.assertTrue(c._sync_device())

    def test_a_manual_choice_beats_the_power_source(self):
        c = make("cpu", False)
        c._override = "cuda"
        with mock.patch.object(ctl, "on_ac_power", return_value=False):
            self.assertEqual(c.wanted_device(), "cuda")

    def test_nothing_to_do_when_already_on_the_wanted_processor(self):
        c = make("cpu", False)
        with mock.patch.object(ctl, "on_ac_power", return_value=False):
            self.assertFalse(c._sync_device())


if __name__ == "__main__":
    unittest.main()
