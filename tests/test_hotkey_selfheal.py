"""Push-to-talk must never stay dead: a key-up Windows never delivered may not block the next press."""

import unittest

from onlyflow.hotkey import ACTION, ARM_HOLD, START, ShortcutMachine

ALT, C, TAB = 0xA4, 0x43, 0x09


def machine():
    return ShortcutMachine(push_to_talk=["alt"], push_to_talk_more=[["tab"]], double_tap=True,
                           actions={"copy_last": ["alt", "c"], "open_app": ["alt", "v"]})


def press_alt(m, t):
    suppress, actions = m.key_down(ALT, t)
    tokens = [a[1] for a in actions if a[0] == ARM_HOLD]
    return m.timer(ARM_HOLD, tokens[0]) if tokens else actions


class SelfHealTest(unittest.TestCase):
    def test_lost_key_up_after_alt_c_does_not_kill_push_to_talk(self):
        m = machine()
        m.key_down(ALT, 0)
        suppress, actions = m.key_down(C, 50)
        self.assertIn((ACTION, "copy_last"), actions)
        m.key_up(ALT, 120)                  # the C key-up never arrives (focus change, paste, lock screen...)
        m.fresh_press(ALT, 5000, held_modifiers=set())   # a new press seconds later
        self.assertEqual(press_alt(m, 5000), [(START,)])

    def test_stale_typing_key_is_forgotten(self):
        m = machine()
        m.key_down(TAB, 0)                   # Tab down, its key-up lost
        m.fresh_press(ALT, 9000, held_modifiers=set())
        self.assertEqual(press_alt(m, 9000), [(START,)])

    def test_quick_presses_are_left_alone(self):
        m = machine()
        m.key_down(ALT, 0)
        m.key_down(C, 50)
        m.fresh_press(0x56, 300, held_modifiers={ALT})   # still inside the same combination
        self.assertEqual(m.state, m.RELEASE)

    def test_recording_is_never_reset(self):
        m = machine()
        self.assertEqual(press_alt(m, 0), [(START,)])
        m.fresh_press(0x41, 60_000, held_modifiers={ALT})
        self.assertEqual(m.state, m.HOLDING)


    def test_lost_alt_release_while_recording_stops_it(self):
        from onlyflow.hotkey import STOP
        m = machine()
        self.assertEqual(press_alt(m, 0), [(START,)])
        self.assertIn((STOP,), m.released_unseen(set(), 4000))   # Windows says Alt is up, key-up never came
        self.assertEqual(m.state, m.IDLE)
        self.assertEqual(press_alt(m, 9000), [(START,)])         # and the next press works

    def test_held_alt_keeps_recording(self):
        m = machine()
        press_alt(m, 0)
        self.assertEqual(m.released_unseen({ALT}, 4000), [])
        self.assertEqual(m.state, m.HOLDING)


if __name__ == "__main__":
    unittest.main()
