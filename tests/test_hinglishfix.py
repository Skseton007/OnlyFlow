import unittest

from onlyflow import hinglishfix as hf


class HinglishFixTest(unittest.TestCase):
    def test_spellings_and_names(self):
        self.assertEqual(hf.fix("Mujhe ye nahin chahie, kese karu?"), "Mujhe ye nahi chahiye, kaise karu?")
        self.assertEqual(hf.fix("cloud code me api key daal do"), "Claude Code me API key daal do")
        self.assertEqual(hf.fix("only flow ka short cut kya hai"), "OnlyFlow ka shortcut kya hai")
        self.assertEqual(hf.fix("Nahin yaar"), "Nahi yaar")                  # the capital at the start stays

    def test_words_with_another_meaning_are_left_alone(self):
        for said in ("Main kal aaunga", "Ghar mein hai", "Nai car li hai", "Maine kia tha", "He is here or there"):
            self.assertEqual(hf.fix(said), said)

    def test_whole_words_only(self):
        self.assertEqual(hf.fix("rapid apiary"), "rapid apiary")

    def test_user_list_is_used(self):
        words = [{"heard": "jarvis", "written": "Jarvis AI"}]
        self.assertEqual(hf.fix("jarvis open karo", words), "Jarvis AI open karo")
        self.assertEqual(hf.fix("nahin", words), "nahin")                      # only the user's list

    def test_prompt_has_style_and_names_and_fits(self):
        p = hf.prompt_for(None, ["Ibrahim"])
        self.assertIn("mujhe", p)
        self.assertIn("Ibrahim", p)
        self.assertIn("Claude Code", p)
        self.assertLessEqual(len(p), 400)

    def test_prompt_echo_is_detected(self):
        p = hf.prompt_for(None)
        self.assertTrue(hf.echoes_prompt("Theek hai, main abhi bhejta hoon.", p))
        self.assertFalse(hf.echoes_prompt("Mujhe kal Delhi jana hai", p))
        self.assertFalse(hf.echoes_prompt("Theek hai", p))                  # too short to tell


if __name__ == "__main__":
    unittest.main()
