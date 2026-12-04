"""Several push-to-talk shortcuts that do the same thing."""

import unittest

from onlyflow.hotkey import ARM_HOLD, START, STOP, ShortcutMachine

ALT, RCTRL, F8, TAB, X = 0xA4, 0xA3, 0x77, 0x09, 0x58


def hold(m, vk, t=0):
    suppress, actions = m.key_down(vk, t)
    token = next(a[1] for a in actions if a[0] == ARM_HOLD)
    return m.timer(ARM_HOLD, token)


class MorePushToTalkTest(unittest.TestCase):
    def machine(self, **kw):
        return ShortcutMachine(push_to_talk=["alt"], push_to_talk_more=[["f8"], ["right ctrl"]], **kw)

    def test_each_shortcut_dictates(self):
        m = self.machine()
        for vk in (ALT, F8, RCTRL, ALT):
            self.assertEqual(hold(m, vk), [(START,)], hex(vk))
            self.assertIn((STOP,), m.key_up(vk, 1000)[1])
            self.assertEqual(m.state, m.IDLE)

    def test_the_extra_typing_key_still_types_on_a_tap(self):
        m = self.machine()
        suppress, actions = m.key_down(F8, 0)
        self.assertTrue(suppress)
        suppress, actions = m.key_up(F8, 50)
        self.assertIn(("inject", F8), actions)

    def test_alt_shortcuts_still_pass_through(self):
        m = self.machine()
        m.key_down(ALT, 0)
        m.key_down(TAB, 10)
        self.assertEqual(m.state, m.PASSTHROUGH)

    def test_any_shortcut_stops_hands_free(self):
        m = self.machine(double_tap=True)
        m.key_down(ALT, 0); m.key_up(ALT, 50)
        self.assertIn((START,), m.key_down(ALT, 100)[1])
        m.key_up(ALT, 150)
        self.assertEqual(m.state, m.HANDS_FREE)
        self.assertIn((STOP,), m.key_down(F8, 2000)[1])

    def test_only_the_main_one_when_none_added(self):
        m = ShortcutMachine(push_to_talk=["alt"])
        self.assertEqual(m.ptts, [["alt"]])
        m.key_down(X, 0)
        self.assertEqual(m.ptt, ["alt"])


if __name__ == "__main__":
    unittest.main()
