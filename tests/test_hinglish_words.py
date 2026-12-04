"""Real Hinglish dictations: English words and names are spelled as English, and taken-back words are dropped."""

import unittest

from onlyflow import config, selfcorrect
from onlyflow.cleanup import prepare
from onlyflow.hinglish import to_roman


class EnglishWordsTest(unittest.TestCase):
    def test_loanwords_and_names(self):
        self.assertEqual(to_roman("राहूल एक बॉल और बैट"), "Rahul ek ball aur bat")
        self.assertEqual(to_roman("है राहूल तुम"), "Hey Rahul tum")
        self.assertEqual(to_roman("एक हेटफॉन, बैडमिंटन, किर्केट"), "ek headphone, badminton, cricket")
        self.assertEqual(to_roman("मैं क्या बोर रहा हूँ"), "main kya bol raha hoon")

    def test_hai_stays_hai(self):
        self.assertEqual(to_roman("ये अच्छा है"), "ye accha hai")


class TakenBackTest(unittest.TestCase):
    def check(self, said, want):
        self.assertEqual(prepare(said, config.DEFAULTS), want)

    def test_object_swaps(self):
        self.check("I want to purchase ball. Sorry, I don't need ball, I need bat.", "I want to purchase bat.")
        self.check("Buy a ball, no not the ball, a bat.", "Buy a bat.")
        self.check("Mujhe ek ball chahiye, nahi ball nahi, bat chahiye.", "Mujhe ek bat chahiye.")
        self.check("तुम मेरे लिए एक बॉल खरीद के लाओ ना नहीं बॉल नहीं चाहिए मुझे एक बैट चाहिए",
                   "tum mere liye ek bat khareed ke laao na")
        self.check("है आयूस तुम मेरे लिए एक बैडमिंटन लेके आओ नहीं सॉरी सॉरी तुम मेरे लिए एक बॉल लेके आओ",
                   "Hey Ayush tum mere liye ek ball leke aao")

    def test_ordinary_sentences_are_kept(self):
        for text in ("Is it a ball? No, it is a bat.", "Sorry, I don't need the ball anymore.",
                     "Main kal nahi jaunga, ghar pe rahunga.", "Wo ladka nahi, ladki thi.",
                     "I have no idea where the ball is."):
            self.assertEqual(selfcorrect.resolve(text), text)


if __name__ == "__main__":
    unittest.main()
