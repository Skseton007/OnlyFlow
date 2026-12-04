import unittest

from onlyflow.cleanup import clean
from onlyflow.config import DEFAULTS
from onlyflow.hinglish import has_devanagari, to_roman


class HinglishTest(unittest.TestCase):
    def test_everyday_sentences(self):
        for hindi, roman in (
            ("मैं कल ऑफिस जाऊँगा", "main kal office jaunga"),
            ("मुझे एक वेबसाइट बनानी है।", "mujhe ek website banani hai."),
            ("आप कैसे हैं", "aap kaise hain"),
            ("क्या आप मेरी मदद कर सकते हैं", "kya aap meri madad kar sakte hain"),
            ("मुझे यह वीडियो बहुत पसंद आया", "mujhe yeh video bahut pasand aaya"),
            ("नहीं नहीं मुझे परसों जाना है", "nahi nahi mujhe parso jaana hai"),
            ("हम दोस्तों के साथ घूमने जा रहे हैं", "hum doston ke saath ghoomne ja rahe hain"),
            ("सब कुछ ठीक है लेकिन मैं कुछ बदलना चाहता हूँ", "sab kuch theek hai lekin main kuch badalna chahta hoon"),
            ("मैंने यह वीडियो एआई से बनाया है 2 मिनट का है", "maine yeh video AI se banaya hai 2 minute ka hai"),
        ):
            self.assertEqual(to_roman(hindi), roman)

    def test_schwa_deletion_for_unknown_words(self):
        for hindi, roman in (("कमल", "kamal"), ("कमरा", "kamra"), ("धर्म", "dharm"), ("प्रेम", "prem"),
                             ("संभव", "sambhav"), ("हिंदी", "Hindi"), ("इंसान", "insaan"), ("मौसम", "mausam")):
            self.assertEqual(to_roman(hindi), roman)

    def test_english_words_and_punctuation_are_kept(self):
        self.assertEqual(to_roman("मुझे एक website बनानी है, ok?"), "mujhe ek website banani hai, ok?")
        self.assertEqual(to_roman("Hello, how are you?"), "Hello, how are you?")

    def test_danda_becomes_full_stop_and_digits_are_ascii(self):
        self.assertEqual(to_roman("यह ठीक है। १२३"), "yeh theek hai. 123")

    def test_loanwords_go_back_to_english(self):
        self.assertEqual(to_roman("प्रॉम्प्ट ईमेल वीडियो चैनल"), "prompt email video channel")

    def test_has_devanagari(self):
        self.assertTrue(has_devanagari("मैं hoon"))
        self.assertFalse(has_devanagari("main hoon"))
        self.assertFalse(has_devanagari("আমি"))
        self.assertFalse(has_devanagari("यह।".replace("यह", "")))   # a danda alone is punctuation

    def test_bengali_is_not_touched(self):
        self.assertEqual(to_roman("আমি কাল যাব"), "আমি কাল যাব")


class HinglishInPipelineTest(unittest.TestCase):
    def test_devanagari_dictation_comes_out_in_roman_letters(self):
        self.assertEqual(clean("मुझे एक वेबसाइट बनानी है।", DEFAULTS), "Mujhe ek website banani hai.")

    def test_self_correction_still_works_before_transliteration(self):
        self.assertEqual(clean("मुझे एक app बनाना है नहीं मतलब एक website बनानी है", DEFAULTS),
                         "Mujhe ek website banani hai.")

    def test_can_be_turned_off(self):
        settings = {**DEFAULTS, "cleanup": {**DEFAULTS["cleanup"], "hinglish": False}}
        self.assertIn("मुझे", clean("मुझे एक वेबसाइट बनानी है।", settings))


if __name__ == "__main__":
    unittest.main()
