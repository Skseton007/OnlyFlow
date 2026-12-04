import unittest

from onlyflow.stt import Result, Transcriber
from onlyflow.translit import english_share, skeleton, sounds_alike

# A stand-in for "is a single token in Whisper's vocabulary".
COMMON = {"this", "error", "came", "game", "fix", "is", "our", "today", "the", "summer", "very", "good", "let's",
          "go", "outside", "it's", "okay", "gone", "send", "file", "hindi", "hai", "main", "office", "ja"}


def is_word(w: str) -> bool:
    return w in COMMON


class SkeletonTest(unittest.TestCase):
    def test_english_spelled_in_devanagari_and_bengali_has_the_same_skeleton(self):
        for english, spelled in (("This error game fix this", "इस इरार गेम फिक्स दिस"),
                                 ("This error game fix this", "দিস ইরার গেম ফিক্সড দিস"),
                                 ("This error came", "इस इरर केम"),
                                 ("This is our game. Fix this.", "इस इरार केम, फिक्स इस")):
            self.assertGreaterEqual(sounds_alike(english, spelled), 0.8, spelled)

    def test_real_hindi_does_not_sound_like_its_english_translation(self):
        self.assertLess(sounds_alike("Today the summer is very good. Let's go outside.", "आज मौसम बहुत अच्छा है चलो बाहर घूमने चलते हैं"), 0.6)
        self.assertLess(sounds_alike("This error is gone, it's okay.", "यह एरर आ गया है इसे ठीक करो"), 0.6)

    def test_skeleton_ignores_vowels_and_h_w_y(self):
        self.assertEqual(skeleton("this error game"), skeleton("tis eror gem"))

    def test_empty_and_unknown_text(self):
        self.assertEqual(sounds_alike("", "abc"), 0.0)
        self.assertEqual(skeleton("123 !!"), "")


class EnglishShareTest(unittest.TestCase):
    def test_real_english_is_all_english(self):
        self.assertEqual(english_share("This error came.", lambda w: w in COMMON | {"came"}), 1.0)

    def test_romanized_hindi_and_native_script_are_not_english(self):
        self.assertLess(english_share("Mujhe Hindi aati hai. Kya aapko Hindi aati hai?", is_word), 0.5)
        self.assertEqual(english_share("मैं अभी ओफिस जा रहा हूँ", is_word), 0.0)

    def test_numbers_and_punctuation_are_ignored(self):
        self.assertEqual(english_share("Fix this, 2 times.", lambda w: w in {"fix", "this", "times"}), 1.0)
        self.assertEqual(english_share("", is_word), 0.0)


class EnglishCheckDecisionTest(unittest.TestCase):
    """_english_if_transliteration with fake decoders: English only when BOTH checks agree."""

    def transcriber(self, english_text: str):
        t = Transcriber("unused", "cpu", {}, None)
        t._decode_language = lambda audio, lang, prompt, force_general=False: Result(english_text, "en", "general")
        t._is_english_word = is_word
        return t

    def test_accented_english_spelled_by_the_hindi_model_is_returned_as_english(self):
        t = self.transcriber("This error game fix this")
        result = t._english_if_transliteration(None, "", Result("इस इरार गेम फिक्स दिस", "hi", "hindi"))
        self.assertIsNotNone(result)
        self.assertEqual(result.text, "This error game fix this")

    def test_real_hindi_whose_english_reading_is_a_translation_stays_hindi(self):
        t = self.transcriber("Today the summer is very good. Let's go outside.")
        self.assertIsNone(t._english_if_transliteration(None, "", Result("आज मौसम बहुत अच्छा है चलो बाहर घूमने चलते हैं", "hi", "hindi")))

    def test_real_hindi_read_as_romanized_hindi_stays_hindi(self):
        t = self.transcriber("Mujhe Hindi aati hai. Kya aapko Hindi aati hai?")
        self.assertIsNone(t._english_if_transliteration(None, "", Result("मुझे हिंदी आती है क्या आपको हिंदी आती है", "hi", "hindi")))

    def test_nothing_to_compare_means_no_change(self):
        t = self.transcriber("This error")
        self.assertIsNone(t._english_if_transliteration(None, "", Result("  ", "hi", "hindi")))


if __name__ == "__main__":
    unittest.main()
