import unittest

from onlyflow.selfcorrect import resolve


class SelfCorrectionTest(unittest.TestCase):
    def check(self, spoken, written):
        self.assertEqual(resolve(spoken), written)

    def test_restatement(self):
        self.check("i am saying one to three no no no i am saying two to three", "i am saying two to three")
        self.check("send it on monday actually no send it on tuesday", "send it on tuesday")
        self.check("Send it on Monday. Actually, send it on Tuesday.", "send it on Tuesday.")
        self.check("I go to school no no to college", "I go to college")

    def test_number_swap(self):
        self.check("the price is like five hundred no no six hundred rupees", "the price is like six hundred rupees")
        self.check("I'll call you at five actually make it six", "I'll call you at six")
        self.check("Make the video ten minutes long. No, make it five minutes.", "Make the video five minutes long.")
        self.check("the meeting is at three o'clock sorry four o'clock in the main hall",
                   "the meeting is at four o'clock in the main hall")

    def test_day_swap(self):
        self.check("the meeting is on monday sorry tuesday at ten", "the meeting is on tuesday at ten")
        self.check("Main kal office jaunga nahi nahi parso jaunga", "Main parso office jaunga")
        self.check("আমি কাল অফিসে যাব না না পরশু যাব", "আমি পরশু অফিসে যাব")
        self.check("मैं कल ऑफिस जाऊंगा नहीं नहीं परसों जाऊंगा", "मैं परसों ऑफिस जाऊंगा")

    def test_leaves_ordinary_negation_and_no_alone(self):
        for text in ("I have no idea what happened", "No, don't delete the file.", "main kal nahi jaunga",
                     "আমি কাল যাব না", "there is no problem with the code", "I wait for you, wait for me",
                     "मैं कल नहीं जाऊंगा", "I said no to him", "Hi, how are you?"):
            self.assertEqual(resolve(text), text, text)


if __name__ == "__main__":
    unittest.main()
