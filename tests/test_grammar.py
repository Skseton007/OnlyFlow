import unittest

from onlyflow.grammar import fix


class GrammarFixTest(unittest.TestCase):
    def check(self, before, after):
        self.assertEqual(fix(before), after)
        self.assertEqual(fix(after), after, "fix() must be idempotent")

    # -- subject / verb ------------------------------------------------------------------
    def test_third_person_dont(self):
        self.check("She don't know how to make this video.", "She doesn't know how to make this video.")
        self.check("it don't work", "it doesn't work")
        self.check("this video don't have sound", "this video doesn't have sound")

    def test_third_person_verb_s(self):
        self.check("he go to office every day", "he goes to office every day")
        self.check("She want a new phone.", "She wants a new phone.")
        self.check("he try again", "he tries again")
        self.check("he have a car", "he has a car")

    def test_object_pronoun_is_left_alone(self):
        for ok in ("make it work", "let her go", "I want her to go", "help him do it", "if she go there", "tell him do it"):
            self.assertEqual(fix(ok), ok)
        self.assertEqual(fix("make her go home"), "make her go home")

    def test_be_agreement(self):
        self.check("my friend are coming tomorrow", "my friend is coming tomorrow")
        self.check("the colors is too dark", "the colors are too dark")
        self.check("I is ready", "I am ready")
        self.check("they is late", "they are late")

    # -- plurals ---------------------------------------------------------------------------
    def test_plural_after_quantifier(self):
        self.check("so many time I try", "so many times I try")
        self.check("send message to all user", "send message to all users")
        self.check("I need two button", "I need two buttons")
        self.check("these file are old", "these files are old")
        self.check("many person know it", "many people know it")
        self.check("add more button", "add more buttons")
        self.check("all other admin can see it", "all other admins can see it")

    def test_plural_leaves_uncountables_and_correct_text(self):
        for ok in ("give me more time", "all the time", "a two second delay", "I have many times", "other things",
                   "more videos", "all users", "one more button", "any more option", "the other button",
                   "no more file", "not any more"):
            self.assertEqual(fix(ok), ok)

    # -- verb forms --------------------------------------------------------------------------
    def test_more_better(self):
        self.check("make this video more better", "make this video better")

    def test_did_not_past(self):
        self.check("I didn't went there", "I didn't go there")
        self.check("she did not understood", "she did not understand")
        self.check("it doesn't worked", "it doesn't work")

    def test_stative_progressive(self):
        self.check("I am having a doubt", "I have a doubt")
        self.check("I am knowing this", "I know this")
        self.check("I am agree with you", "I agree with you")

    def test_missing_to(self):
        self.check("I want create a bot", "I want to create a bot")
        self.check("we need add one more button", "we need to add one more button")
        self.assertEqual(fix("I want you to create a bot"), "I want you to create a bot")
        self.assertEqual(fix("I want to create a bot"), "I want to create a bot")

    # -- phrases ------------------------------------------------------------------------------
    def test_phrases(self):
        self.check("same like the search button", "same as the search button")
        self.check("let's discuss about it", "let's discuss it")
        self.check("please revert back soon", "please revert soon")
        self.check("explain me this part", "explain to me this part")
        self.check("I have a doubt in this part", "I have a doubt about this part")
        self.check("he came by walk", "he came on foot")

    def test_so_look(self):
        self.check("so look more professional", "so it looks more professional")
        self.check("so that look more aesthetic", "so that it looks more aesthetic")
        self.assertEqual(fix("so look at this"), "so look at this")

    def test_relative_pronoun(self):
        self.check("where is the file what I sent you", "where is the file that I sent you?")
        self.check("a bot who can send messages", "a bot that can send messages")
        self.assertEqual(fix("the person who called"), "the person who called")

    # -- questions -------------------------------------------------------------------------------
    def test_question_marks(self):
        self.check("What is the capital of France.", "What is the capital of France?")
        self.check("Can you send me the file.", "Can you send me the file?")
        self.check("how many users joined", "how many users joined?")
        self.assertEqual(fix("What I want is a bot."), "What I want is a bot.")
        self.assertEqual(fix("How to use"), "How to use")

    def test_trailing_request_gets_its_own_sentence(self):
        self.check("what is the problem in this video tell me", "what is the problem in this video? Tell me.")
        self.check("I have a doubt about this part explain me", "I have a doubt about this part. Explain to me.")

    # -- scripts that must never be touched -----------------------------------------------------------
    def test_other_languages_untouched(self):
        for text in ("main kal office jaunga", "मुझे एक website बनानी है।", "আমি কাল যাব", "yaar mujhe ek website banani hai"):
            self.assertEqual(fix(text), text)

    def test_real_dictation_false_positives_stay_fixed(self):
        """Each of these was wrongly changed by an earlier version, found by running the rules on the real history."""
        for ok in (
            "Do it on yourself.", "Do it everything after the template.", "Do the work first.", "Do this now.",
            "Also create two button mode.",                                  # compound: "two-button mode"
            "I have so many admin ID and my default owner ID.",               # compound: "admin ID"
            "all the payment details in rejection and approval",             # compound: "payment details"
            "I need more video whatever the size.",                           # "video" can be uncountable
            "Is I have mic\n2.",                                               # a list item, not a question
            "What is this if I reduce time, then it's good; if I upgrade more time, then it's good.",   # run-on
            "What is the good time I set all the time like if I use plug in or plug off right now today.",
        ):
            self.assertEqual(fix(ok), ok)

    def test_empty(self):
        self.assertEqual(fix(""), "")
        self.assertEqual(fix("12:30"), "12:30")


if __name__ == "__main__":
    unittest.main()
