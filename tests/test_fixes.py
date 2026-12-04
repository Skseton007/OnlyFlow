"""30 keys, self-learning dictionary, command switches, no extra words, self-correction."""
import copy
import unittest

from onlyflow import cleanup, compose, config, guard, learn, llm, selfcorrect
from onlyflow.learnwatch import Watcher


def settings(**extra):
    s = copy.deepcopy(config.DEFAULTS)
    s.update(extra)
    return s


class Keys(unittest.TestCase):
    def test_thirty_slots(self):
        self.assertEqual(llm.MAX_KEYS, 30)


class Learning(unittest.TestCase):
    def test_most_chosen_wins_and_ties_go_to_the_latest(self):
        rows = []
        for new in ("hi", "hey", "hello", "hello"):
            learn.learn(rows, "say है to him", f"say {new} to him")
        self.assertEqual(rows[0]["written"], "hello")
        self.assertEqual(rows[0]["counts"], {"hi": 1, "hey": 1, "hello": 2})
        learn.learn(rows, "say है to him", "say hey to him")       # hey 2, hello 2: the newest choice wins
        self.assertEqual(rows[0]["written"], "hey")
        learn.learn(rows, "say है to him", "say hello to him")     # hello 3
        self.assertEqual(rows[0]["written"], "hello")

    def test_whole_words_case_insensitive_exact_replacement(self):
        rows = []
        learn.learn(rows, "ask open ai now", "ask OpenAI now")
        self.assertEqual(learn.apply("Open AI is here, open ai!", rows), "OpenAI is here, OpenAI!")
        self.assertEqual(learn.apply("an open airline", rows), "an open airline")

    def test_capital_only_change_is_learned(self):
        rows = []
        learn.learn(rows, "tell ibrahim", "tell Ibrahim")
        self.assertEqual(learn.apply("ibrahim is here", rows), "Ibrahim is here")

    def test_longest_phrase_wins(self):
        rows = []
        learn.record(rows, "new york", "NYC")
        learn.record(rows, "new york city", "New York City")
        self.assertEqual(learn.apply("I love new york city", rows), "I love New York City")

    def test_chains_are_followed_to_the_end(self):
        rows = []
        learn.record(rows, "taste", "teste")
        learn.record(rows, "teste", "test")
        rows.append({"heard": "Filleting", "written": "Flting"})          # typed rules chain with learned ones
        learn.record(rows, "Flting", "Floating")
        s = settings(replacements=rows)
        self.assertEqual(cleanup.clean("the taste of filleting window", s), "The test of Floating window.")

    def test_a_reversed_rule_cancels_the_older_one(self):
        rows = []
        learn.record(rows, "can", "cama")
        learn.record(rows, "cama", "can")                                 # the user undid it
        learn.record(rows, "is", "fixed")
        learn.record(rows, "Fixed", "ya")
        learn.record(rows, "ya", "is")
        self.assertEqual(learn.apply("this is it, I can go, cama", rows), "this is it, I can go, can")
        self.assertEqual(learn.apply("fixed ya", rows), "is is")

    def test_rules_apply_once_and_typed_beats_learned(self):
        rows = []
        learn.record(rows, "ya", "IS")
        rows.append({"heard": "ya", "written": "is"})
        rows.append({"heard": "here", "written": "here now"})
        s = settings(replacements=rows)
        self.assertEqual(cleanup.clean("this ya here", s), "This is here now.")
        self.assertEqual(learn.apply("this ya here", rows), "this is here now")

    def test_small_letter_rule_keeps_the_sentence_capital(self):
        rows = []
        learn.record(rows, "The", "the")
        self.assertEqual(learn.apply("The plan. Use The app", rows), "The plan. Use the app")

    def test_brackets_and_glued_sentences_are_not_learned(self):
        self.assertEqual(learn.diff_pairs("use all the data", "use (all the data"), [])
        self.assertEqual(learn.diff_pairs("I am here what now", "I am here.What now"), [])

    def test_rewrites_and_punctuation_are_not_learned(self):
        self.assertEqual(learn.diff_pairs("I went home.", "I went home!"), [])
        self.assertEqual(learn.diff_pairs("one two three four five six seven", "1 2 3 4 5 6 7"), [])
        self.assertEqual(learn.diff_pairs("a b c", "a b c d"), [])        # an addition is not a corrected word

    def test_cleanup_uses_the_learned_word_even_after_grammar(self):
        s = settings()
        learn.record(s["replacements"], "gonna", "going to")
        self.assertIn("going to", cleanup.clean("I am gonna leave", s))

    def test_manual_choice_beats_the_automatic_fix(self):
        # the grammar step rewrites "i dont" -> "I don't"; a user who keeps changing it back wins
        s = settings()
        learn.record(s["replacements"], "I don't", "I dont")
        learn.record(s["replacements"], "I don't", "I dont")
        self.assertIn("I dont", cleanup.clean("i dont know", s))

    def test_watcher_learns_after_the_user_stops_editing(self):
        s = {"replacements": [], "save": lambda: None}

        class Cfg(dict):
            def save(self): pass
        cfg = Cfg(replacements=[])
        pasted = "Say hi to my friend Ibrahim"
        frames = iter([pasted] * 2 + ["Say hey to my friend Ibrahim"] * 40)
        last = [pasted]

        def reader():
            last[0] = next(frames, last[0])
            return "Notes: " + last[0]
        w = Watcher(pasted, cfg, reader=reader, poll=0.01, settle=0.1, seconds=3)
        w.run()
        self.assertEqual(w.learned, [("hi", "hey")])
        self.assertEqual(cfg["replacements"][0]["written"], "hey")


class Commands(unittest.TestCase):
    TEXT = "Summarize this. We met on Monday and moved the launch to Friday because the design was late."

    def test_switch_off_means_normal_text(self):
        s = settings()
        self.assertIsNotNone(compose.run(self.TEXT, s))
        s["commands"]["summary"] = False
        self.assertIsNone(compose.run(self.TEXT, s))

    def test_custom_command_from_own_words(self):
        s = settings(custom_commands=[{"phrase": "make my to do list", "describe": "a list of tasks", "enabled": True}])
        mode, out = compose.run("make my to do list buy milk. call the bank. send the report. book tickets.", s)
        self.assertEqual(mode, "bullets")
        self.assertIn("- Call the bank.", out)
        s["custom_commands"][0]["enabled"] = False
        self.assertIsNone(compose.run("make my to do list buy milk. call the bank. send the report. book tickets.", s))
        self.assertEqual(compose.kind_from("write a mail to my boss"), "email")


class NoExtraWords(unittest.TestCase):
    def test_added_lead_in_is_cut(self):
        self.assertEqual(guard.only_spoken("hello guys", "Sure, here is the cleaned text:\nHello guys"), "Hello guys")
        self.assertEqual(guard.only_spoken("hello guys", "Greetings and welcome! Hello guys"), "Hello guys")
        self.assertEqual(guard.only_spoken("hello guys", "Hello guys, hope you are well"), "Hello guys")

    def test_grammar_fixes_are_kept(self):
        self.assertEqual(guard.only_spoken("i dont know", "I don't know"), "I don't know")

    def test_silence_and_noise_give_nothing(self):
        for t in ("", "   ", "...", "Thank you.", "[Music]", "Subtitles by the Amara.org community"):
            self.assertEqual(cleanup.prepare(t, settings()), "", t)
        self.assertEqual(guard.only_spoken("", "Hello"), "")


class SelfCorrection(unittest.TestCase):
    def check(self, said, want):
        self.assertEqual(cleanup.clean(said, settings()), want)

    def test_english(self):
        self.check("I want apple, no no no, I want banana", "I want banana.")
        self.check("My name is Rahul, no, my name is Ibrahim", "My name is Ibrahim.")
        self.check("I want apple sorry I mean banana", "I want banana.")

    def test_hindi_and_hinglish(self):
        self.check("मेरा नाम राहुल है नहीं नहीं मेरा नाम इब्राहिम है", "Mera naam Ibrahim hai.")
        self.check("मेरा नाम राहुल है सॉरी मेरा मतलब इब्राहिम", "Mera naam Ibrahim hai.")
        self.check("mujhe apple chahiye, nahi nahi, mujhe banana chahiye", "Mujhe banana chahiye.")

    def test_a_real_answer_stays(self):
        self.check("Will you come? No, I will not come.", "Will you come? No, I will not come.")
        self.check("Do you like tea? No I do not like tea", "Do you like tea? No I do not like tea.")
        self.check("I think so, wait for me", "I think so, wait for me.")
        self.check("I am so sorry about that", "I am so sorry about that.")


if __name__ == "__main__":
    unittest.main()
