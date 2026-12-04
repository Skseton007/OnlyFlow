import unittest

from onlyflow.hotkey import (ARM_HOLD, ARM_TAP, CANCEL, DISCARD, INJECT, NEUTRALIZE, PREPARE, REPLAY_KEY, START,
                             STOP, ACTION, ShortcutMachine, check_action, check_hands_free, check_push_to_talk, label)

TAB, ALT, RALT, LCTRL, LWIN, SPACE, A, ESC, F9 = 0x09, 0xA4, 0xA5, 0xA2, 0x5B, 0x20, 0x41, 0x1B, 0x78


class TabPushToTalkTest(unittest.TestCase):
    def setUp(self):
        self.m = ShortcutMachine(["tab"])

    def test_quick_tap_types_a_tab(self):
        self.assertEqual(self.m.key_down(TAB, 0), (True, [(ARM_HOLD, 1), (PREPARE,)]))
        self.assertEqual(self.m.key_up(TAB, 100), (True, [(INJECT, TAB), (DISCARD,)]))
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [])  # stale timer does nothing

    def test_hold_starts_and_release_stops(self):
        self.m.key_down(TAB, 0)
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [(START,)])
        self.assertEqual(self.m.key_down(TAB, 400), (True, []))  # auto-repeat swallowed
        self.assertEqual(self.m.key_up(TAB, 900), (True, [(STOP,)]))

    def test_alt_tab_and_shift_tab_pass_through(self):
        self.m.key_down(ALT, 0)
        self.assertEqual(self.m.key_down(TAB, 10), (False, []))
        self.assertEqual(self.m.key_up(TAB, 20), (False, []))

    def test_fast_typing_flushes_tab_before_next_key(self):
        self.m.key_down(TAB, 0)
        self.assertEqual(self.m.key_down(A, 50, 30, False),
                         (True, [(INJECT, TAB), (REPLAY_KEY, A, 30, False), (DISCARD,)]))
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [])
        self.assertEqual(self.m.key_up(TAB, 80), (True, []))

    def test_escape_cancels_recording(self):
        self.m.key_down(TAB, 0)
        self.m.timer(ARM_HOLD, 1)
        self.assertEqual(self.m.key_down(ESC, 500), (True, [(CANCEL,)]))
        self.assertEqual(self.m.key_up(TAB, 600), (True, []))

    def test_escape_ignored_when_not_recording(self):
        self.assertEqual(self.m.key_down(ESC, 0), (False, []))


class DoubleTapTabTest(unittest.TestCase):
    def setUp(self):
        self.m = ShortcutMachine(["tab"], double_tap=True)

    def test_single_tap_types_tab_after_the_window(self):
        self.m.key_down(TAB, 0)
        self.assertEqual(self.m.key_up(TAB, 80), (True, [(ARM_TAP, 2), (DISCARD,)]))
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [])  # the hold timer from the press is stale now
        self.assertEqual(self.m.timer(ARM_TAP, 2), [(INJECT, TAB)])

    def test_double_tap_starts_hands_free_and_tap_stops(self):
        self.m.key_down(TAB, 0)
        self.m.key_up(TAB, 80)
        self.assertEqual(self.m.key_down(TAB, 200), (True, [(PREPARE,), (START,)]))
        self.assertEqual(self.m.key_up(TAB, 260), (True, []))
        self.assertEqual(self.m.key_down(A, 900), (False, []))  # typing while dictating hands-free
        self.m.key_up(A, 950)
        self.assertEqual(self.m.key_down(TAB, 3000), (True, [(STOP,)]))
        self.assertEqual(self.m.key_up(TAB, 3050), (True, []))
        self.assertEqual(self.m.state, ShortcutMachine.IDLE)


class AltPushToTalkTest(unittest.TestCase):
    def setUp(self):
        self.m = ShortcutMachine(["alt"], double_tap=True)

    def test_hold_alt_dictates_without_suppressing_alt(self):
        self.assertEqual(self.m.key_down(ALT, 0), (False, [(NEUTRALIZE,), (ARM_HOLD, 1), (PREPARE,)]))
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [(START,)])
        self.assertEqual(self.m.key_up(ALT, 900), (False, [(STOP,)]))

    def test_alt_tab_is_a_shortcut_not_dictation(self):
        self.m.key_down(ALT, 0)
        self.assertEqual(self.m.key_down(TAB, 50), (False, [(DISCARD,)]))
        self.assertEqual(self.m.timer(ARM_HOLD, 1), [])
        self.m.key_up(TAB, 80)
        self.m.key_up(ALT, 100)
        self.assertEqual(self.m.state, ShortcutMachine.IDLE)

    def test_right_alt_counts_as_alt(self):
        self.assertEqual(self.m.key_down(RALT, 0)[1][1:], [(ARM_HOLD, 1), (PREPARE,)])

    def test_double_tap_alt_hands_free(self):
        self.m.key_down(ALT, 0)
        self.m.key_up(ALT, 90)
        self.assertEqual(self.m.key_down(ALT, 250), (False, [(NEUTRALIZE,), (PREPARE,), (START,)]))
        self.m.key_up(ALT, 300)
        self.assertEqual(self.m.key_down(ALT, 5000), (False, [(STOP,)]))

    def test_slow_second_tap_is_just_a_hold(self):
        self.m.key_down(ALT, 0)
        self.m.key_up(ALT, 90)
        self.assertEqual(self.m.key_down(ALT, 2000)[1][1:], [(ARM_HOLD, 2), (PREPARE,)])


class ComboTest(unittest.TestCase):
    def test_ctrl_win_push_to_talk(self):
        m = ShortcutMachine(["ctrl", "win"])
        self.assertEqual(m.key_down(LCTRL, 0), (False, []))
        self.assertEqual(m.key_down(LWIN, 20), (False, [(NEUTRALIZE,), (ARM_HOLD, 1), (PREPARE,)]))
        self.assertEqual(m.timer(ARM_HOLD, 1), [(START,)])
        self.assertEqual(m.key_up(LWIN, 800), (False, [(STOP,)]))

    def test_hands_free_shortcut_swallows_its_key(self):
        m = ShortcutMachine(["tab"], hands_free=["ctrl", "win", "space"])
        m.key_down(LCTRL, 0)
        m.key_down(LWIN, 10)
        self.assertEqual(m.key_down(SPACE, 20), (True, [(PREPARE,), (START,)]))
        self.assertEqual(m.key_up(SPACE, 60), (True, []))
        m.key_up(LWIN, 70)
        m.key_up(LCTRL, 80)
        self.assertEqual(m.state, ShortcutMachine.HANDS_FREE)
        m.key_down(LCTRL, 4000)
        m.key_down(LWIN, 4010)
        self.assertEqual(m.key_down(SPACE, 4020), (True, [(STOP,)]))
        self.assertEqual(m.key_up(SPACE, 4060), (True, []))

    def test_escape_cancels_hands_free(self):
        m = ShortcutMachine(["alt"], hands_free=["f9"])
        self.assertEqual(m.key_down(F9, 0), (True, [(PREPARE,), (START,)]))
        m.key_up(F9, 40)
        self.assertEqual(m.key_down(ESC, 900), (True, [(CANCEL,)]))


class ValidationTest(unittest.TestCase):
    def test_push_to_talk_rules(self):
        self.assertIsNone(check_push_to_talk(["tab"]))
        self.assertIsNone(check_push_to_talk(["alt"]))
        self.assertIsNone(check_push_to_talk(["win", "ctrl"]))
        self.assertIsNotNone(check_push_to_talk(["a"]))
        self.assertIsNotNone(check_push_to_talk(["space"]))
        self.assertIsNotNone(check_push_to_talk(["ctrl", "space"]))

    def test_hands_free_rules(self):
        self.assertIsNone(check_hands_free(["ctrl", "win", "space"], ["tab"]))
        self.assertIsNone(check_hands_free(["f9"], ["tab"]))
        self.assertIsNotNone(check_hands_free(["tab"], ["tab"]))
        self.assertIsNotNone(check_hands_free(["alt"], ["tab"]))

    def test_label(self):
        self.assertEqual(label(["win", "ctrl"]), "Ctrl + Win")
        self.assertEqual(label(["caps lock"]), "Caps Lock")
        self.assertEqual(label(["tab"]), "Tab")
        self.assertEqual(label(["f8"]), "F8")
        self.assertEqual(label(["right alt"]), "Right Alt")


Q, CAPS = 0x51, 0x14


class ActionShortcutTest(unittest.TestCase):
    def setUp(self):
        self.m = ShortcutMachine(["tab"], actions={"copy_last": ["tab", "q"], "open_app": ["tab", "caps lock", "q"]})

    def test_tab_then_q_runs_the_action_and_types_nothing(self):
        self.m.key_down(TAB, 0)
        self.assertEqual(self.m.key_down(Q, 50), (True, [(DISCARD,), (ACTION, "copy_last")]))
        self.assertEqual(self.m.key_up(Q, 80), (True, []))
        self.assertEqual(self.m.key_up(TAB, 90), (True, []))
        self.assertEqual(self.m.key_down(Q, 500), (False, []))  # back to normal typing

    def test_q_held_down_does_not_repeat_into_the_app(self):
        self.m.key_down(TAB, 0)
        self.m.key_down(Q, 50)
        self.assertEqual(self.m.key_down(Q, 90), (True, []))

    def test_three_key_shortcut_waits_for_the_last_key(self):
        self.m.key_down(TAB, 0)
        self.assertEqual(self.m.key_down(CAPS, 40, 58, False), (True, []))  # swallowed: Q may follow
        self.assertEqual(self.m.key_down(Q, 80), (True, [(DISCARD,), (ACTION, "open_app")]))

    def test_unfinished_three_key_shortcut_types_what_was_pressed(self):
        self.m.key_down(TAB, 0)
        self.m.key_down(CAPS, 40, 58, False)
        self.assertEqual(self.m.key_up(TAB, 90), (True, [(INJECT, TAB), (REPLAY_KEY, CAPS, 58, False), (DISCARD,)]))

    def test_action_during_a_recording_cancels_it(self):
        self.m.key_down(TAB, 0)
        self.m.timer(ARM_HOLD, 1)
        self.assertEqual(self.m.key_down(Q, 900), (True, [(CANCEL,), (ACTION, "copy_last")]))

    def test_an_empty_shortcut_is_off(self):
        m = ShortcutMachine(["tab"], actions={"copy_last": []})
        m.key_down(TAB, 0)
        self.assertEqual(m.key_down(Q, 50, 16, False)[1][0], (INJECT, TAB))

    def test_validation(self):
        self.assertIsNotNone(check_action(["q"], {}, ["tab"]))
        self.assertIsNotNone(check_action(["a", "s"], {}, ["tab"]))
        self.assertIsNone(check_action(["tab", "w"], {}, ["tab"]))
        self.assertIsNone(check_action(["ctrl", "alt", "o"], {}, ["tab"]))
        self.assertIsNotNone(check_action(["tab", "w"], {"Open OnlyFlow": ["tab", "w"]}, ["tab"]))


class SeveralHandsFreeTest(unittest.TestCase):
    def test_each_shortcut_starts_and_stops(self):
        m = ShortcutMachine(["tab"], hands_free=[["f9"], ["ctrl", "win", "space"]])
        self.assertEqual(m.key_down(F9, 0)[1], [(PREPARE,), (START,)])
        m.key_up(F9, 10)
        self.assertEqual(m.key_down(F9, 500)[1], [(STOP,)])
        m.key_up(F9, 510)
        m.key_down(LCTRL, 900)
        m.key_down(LWIN, 910)
        self.assertEqual(m.key_down(SPACE, 920)[1], [(PREPARE,), (START,)])

    def test_old_single_list_still_works(self):
        m = ShortcutMachine(["tab"], hands_free=["f9"])
        self.assertEqual(m.key_down(F9, 0)[1], [(PREPARE,), (START,)])


if __name__ == "__main__":
    unittest.main()
