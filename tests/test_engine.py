"""Engine client tests with a fake engine process (no models, no GPU): start on demand, idle stop,
crash recovery, error replies and clean shutdown."""

import os
import time
import unittest

import numpy as np

from onlyflow.engine import Engine, EngineError


def fake_engine(conn, cfg):
    """Stands in for engine_main: answers requests instantly."""
    conn.send({"event": "ready", "device": "cpu", "error": None})
    conn.send({"event": "ai", "available": True})
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        op = msg["op"]
        if op == "shutdown":
            break
        if op == "die":                      # simulate a crash
            os._exit(3)
        if op == "boom":
            conn.send({"id": msg["id"], "ok": False, "error": "ValueError: bad audio"})
        elif op == "transcribe":
            conn.send({"id": msg["id"], "ok": True, "value": (f"heard {msg['audio'].size} samples", "en", "fake")})
        elif op == "correct":
            conn.send({"id": msg["id"], "ok": True, "value": msg["text"].upper()})
        else:
            conn.send({"id": msg["id"], "ok": True, "value": None})
    os._exit(0)


def make(idle_minutes=0, states=None):
    config = {"idle_unload_minutes": idle_minutes, "engine": {}}
    return Engine(lambda: config, (lambda s, t: states.append(s)) if states is not None else (lambda s, t: None),
                  target=fake_engine, idle_check_seconds=0.2), config


class EngineClientTest(unittest.TestCase):
    def test_is_not_running_until_first_use_and_starts_on_demand(self):
        engine, _ = make()
        try:
            self.assertFalse(engine.running)
            result = engine.transcribe(np.zeros(1600, np.float32), ["en"], "")
            self.assertEqual((result.text, result.language, result.model), ("heard 1600 samples", "en", "fake"))
            self.assertTrue(engine.running)
            self.assertEqual(engine.starts, 1)
        finally:
            engine.stop()

    def test_stop_ends_the_process_and_the_next_request_starts_a_new_one(self):
        states = []
        engine, _ = make(states=states)
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            pid = engine._proc.pid
            engine.stop("test")
            self.assertFalse(engine.running)
            self.assertEqual(states[-1], "asleep")
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            self.assertEqual(engine.starts, 2)
            self.assertNotEqual(engine._proc.pid, pid)
        finally:
            engine.stop()

    def test_it_stops_itself_after_the_idle_period(self):
        engine, _ = make(idle_minutes=0.03)     # 1.8 s
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            deadline = time.time() + 8
            while engine.running and time.time() < deadline:
                time.sleep(0.2)
            self.assertFalse(engine.running)
        finally:
            engine.stop()

    def test_activity_keeps_it_awake_and_zero_means_never_stop(self):
        engine, config = make(idle_minutes=0)
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            time.sleep(1.5)
            self.assertTrue(engine.running)     # 0 = never stop
            config["idle_unload_minutes"] = 0.03
            for _ in range(8):                  # touching it resets the idle clock
                engine.touch()
                time.sleep(0.4)
            self.assertTrue(engine.running)
        finally:
            engine.stop()

    def test_it_never_stops_while_the_user_is_still_recording(self):
        engine, _ = make(idle_minutes=0.03)     # would normally stop after 1.8 s
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            engine.keep_awake = True            # the user is holding the key / talking
            time.sleep(4)
            self.assertTrue(engine.running)
            engine.keep_awake = False
            engine.touch()
            deadline = time.time() + 8
            while engine.running and time.time() < deadline:
                time.sleep(0.2)
            self.assertFalse(engine.running)    # and it does stop once the recording is over and idle
        finally:
            engine.stop()

    def test_a_crashed_engine_is_restarted_for_the_next_dictation(self):
        engine, _ = make()
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            os.kill(engine._proc.pid, 9)   # simulate the engine being killed from outside
            deadline = time.time() + 5
            while engine.running and time.time() < deadline:
                time.sleep(0.1)
            result = engine.transcribe(np.zeros(20, np.float32), ["en"], "")
            self.assertEqual(result.text, "heard 20 samples")
            self.assertEqual(engine.starts, 2)
        finally:
            engine.stop()

    def test_an_error_reply_raises_without_killing_the_engine(self):
        engine, _ = make()
        try:
            engine.transcribe(np.zeros(10, np.float32), ["en"], "")
            with self.assertRaises(EngineError) as ctx:
                engine._request("boom")
            self.assertIn("bad audio", str(ctx.exception))
            self.assertTrue(engine.running)
            self.assertEqual(engine.correct("hello", "en"), "HELLO")
        finally:
            engine.stop()

    def test_stopping_twice_is_harmless(self):
        engine, _ = make()
        engine.stop()
        engine.transcribe(np.zeros(10, np.float32), ["en"], "")
        engine.stop()
        engine.stop()
        self.assertFalse(engine.running)


if __name__ == "__main__":
    unittest.main()
