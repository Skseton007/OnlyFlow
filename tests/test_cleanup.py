import unittest

from onlyflow.cleanup import clean
from onlyflow.config import DEFAULTS


def settings(**overrides):
    s = {**DEFAULTS, **overrides}
    s["styles"] = {**DEFAULTS["styles"], **overrides.get("styles", {})}
    return s


class CleanupTest(unittest.TestCase):
    def test_removes_fillers(self):
        self.assertEqual(clean("Um, so I think, uh, we should go.", settings()), "So I think we should go.")
        self.assertEqual(clean("Um, mujhe, uh, ek website banani hai.", settings()), "Mujhe ek website banani hai.")

    def test_restarted_sentence_keeps_completed_version(self):
        self.assertEqual(clean("I need a new website. I need a new website for my business.", settings()),
                         "I need a new website for my business.")

    def test_intentional_repetition_kept(self):
        self.assertEqual(clean("No, no, don't delete the file.", settings()), "No, no, don't delete the file.")
        self.assertEqual(clean("I said yes. I said yes. I mean it.", settings()), "I said yes. I mean it.")

    def test_backtrack_drops_previous_sentence(self):
        self.assertEqual(
            clean("Let's meet at five. Scratch that. Let's meet at six.", settings()), "Let's meet at six.")

    def test_spoken_new_line(self):
        self.assertEqual(clean("Hi Sam, new line thanks for the update.", settings()), "Hi Sam\nThanks for the update.")

    def test_stutter_collapsed_but_intentional_repeats_kept(self):
        self.assertEqual(clean("I I think the the plan is very very good.", settings()),
                         "I think the plan is very very good.")

    def test_dictionary_and_replacements(self):
        s = settings(dictionary=["OnlyFlow", "Ibrahim"], replacements=[{"heard": "only flow", "written": "OnlyFlow"}])
        self.assertEqual(clean("ibrahim built only flow.", s), "Ibrahim built OnlyFlow.")

    def test_snippet_expansion(self):
        s = settings(snippets=[{"trigger": "my email", "text": "me@example.com"}])
        self.assertEqual(clean("Send it to my email.", s), "Send it to me@example.com.")

    def test_tones(self):
        raw = "hey, are you free later. let's chat."
        self.assertEqual(clean(raw, settings(styles={"other": "formal"})), "Hey, are you free later. Let's chat.")
        self.assertEqual(clean(raw, settings(styles={"other": "casual"})), "Hey, are you free later. Let's chat")
        self.assertEqual(clean("Hey, I'm free.", settings(styles={"other": "very_casual"})), "hey, i'm free")
        self.assertEqual(clean("that is great.", settings(styles={"other": "excited"})), "That is great!")

    def test_formal_adds_final_period(self):
        self.assertEqual(clean("sounds good", settings()), "Sounds good.")

    def test_whisper_hallucination_on_silence(self):
        self.assertEqual(clean("Thank you.", settings()), "")

    def test_strips_broken_characters(self):
        self.assertEqual(clean("� I want to say hello.", settings()), "I want to say hello.")

    def test_repeated_phrases_and_restarts_keep_one(self):
        self.assertEqual(
            clean("All things are right, but I'm not doing anything wrong. I'm not doing anything wrong, so I'm going to "
                  "fix it. I'm going to fix my chain TV.", settings()),
            "All things are right, but I'm not doing anything wrong, so I'm going to fix my chain TV.")
        self.assertEqual(clean("I'm going to tell you, I'm going to tell you, I'm going to tell you.", settings()),
                         "I'm going to tell you.")
        self.assertEqual(clean("the hair the hair is so unrealistic", settings()), "The hair is so unrealistic.")
        self.assertEqual(clean("Open the file. Open the file in Notepad.", settings()), "Open the file in Notepad.")

    def test_similar_but_different_sentences_are_kept(self):
        for text in ("I need the file. I need the report.", "Send it to John. Send it to Sarah.",
                     "I don't need this type of. This type of is not going to go viral.", "No, no, no, no."):
            self.assertEqual(clean(text, settings()), text)

    def test_spoken_fillers_between_commas_at_the_start_and_end(self):
        self.assertEqual(clean("I want, like, a website for my business, you know.", settings()),
                         "I want a website for my business.")
        self.assertEqual(clean("Many mistakes, like, yeah, it's Bengali.", settings()), "Many mistakes it's Bengali.")
        self.assertEqual(clean("Okay so I'm going to fix it now.", settings()), "I'm going to fix it now.")
        self.assertEqual(clean("Yeah, so we should go. Actually, I will stay.", settings()), "We should go. I will stay.")
        self.assertEqual(clean("So I think we should go.", settings()), "So I think we should go.")   # a bare "so" stays

    def test_words_that_look_like_fillers_but_are_not(self):
        for text in ("Do you know the answer?", "Like this video if you like it.", "Well done.", "Right now I am busy.",
                     "I actually did it.", "Is this right?"):
            self.assertEqual(clean(text, settings()), text)

    def test_filler_and_repeat_rules_can_be_turned_off(self):
        s = settings(cleanup={**DEFAULTS["cleanup"], "fillers": False, "stutters": False})
        self.assertEqual(clean("I want, like, a website. I want, like, a website.", s),
                         "I want, like, a website. I want, like, a website.")

    def test_non_latin_text_untouched(self):
        self.assertEqual(clean("আমি তোমাকে বলছি।", settings()), "আমি তোমাকে বলছি।")

    def test_bengali_gets_danda_and_loses_orphan_sign(self):
        self.assertEqual(clean("্য হ্যালো কেমন আছ", settings()), "হ্যালো কেমন আছ।")

    def test_bengali_and_hindi_repeats_collapsed(self):
        self.assertEqual(clean("আমি আমি কাল অফিসে যাব", settings()), "আমি কাল অফিসে যাব।")
        devanagari = settings(cleanup={**DEFAULTS["cleanup"], "hinglish": False})   # Hindi is Roman by default now
        self.assertEqual(clean("मुझे मुझे एक website बनानी है", devanagari), "मुझे एक website बनानी है।")
        self.assertEqual(clean("मुझे मुझे एक website बनानी है", settings()), "Mujhe ek website banani hai.")
        self.assertEqual(clean("তুমি বাংলায় টাইপ করো টাইপ", settings()), "তুমি বাংলায় টাইপ করো টাইপ।")

    def test_self_corrections_resolved_before_stutters_and_fillers_removed(self):
        self.assertEqual(clean("um so the price is like five hundred no no six hundred rupees", settings()),
                         "So the price is like six hundred rupees.")
        self.assertEqual(clean("আমি কাল অফিসে যাব না না পরশু যাব", settings()), "আমি পরশু অফিসে যাব।")
        self.assertEqual(clean("I'll call you at five uh actually make it six", settings()), "I'll call you at six.")

    def test_forget_everything_keeps_only_what_follows(self):
        self.assertEqual(clean("But make sure you don't change any other thing. Like, no. Forget everything. "
                               "But make sure don't change my original whatever I say", settings()),
                         "But make sure don't change my original whatever I say.")
        self.assertEqual(clean("send it to john okay start over send it to sarah", settings()), "Send it to sarah.")
        self.assertEqual(clean("আমি কাল যাব সব বাদ দাও আমি আজ যাব", settings()), "আমি আজ যাব।")
        self.assertEqual(clean("main kal aaunga sab bhool jao main aaj aaunga", settings()), "Main aaj aaunga.")
        self.assertEqual(clean("I'll go. Forget that. I'll stay home.", settings()), "I'll stay home.")

    def test_indic_words_never_lose_letters_to_the_english_repeat_rule(self):
        keep_script = settings(styles={"other": "formal"}, cleanup={**DEFAULTS["cleanup"], "hinglish": False})
        for text in ("আমি বাদ দাও বলেছি।", "দাদা দাও", "मैं दादा दो बार बोला।"):
            self.assertEqual(clean(text, keep_script).rstrip("।"), text.rstrip("।"))

    def test_forget_everything_followed_by_a_comma(self):
        self.assertEqual(clean("so many things. Forget everything, I told you the example in this time.", settings()),
                         "The example in this time.")

    def test_forget_everything_without_any_punctuation(self):
        # Whisper often returns long dictations with no punctuation at all
        self.assertEqual(clean("so many things forget everything I told you the example in this time yeah I know",
                               settings()), "The example in this time yeah I know.")
        self.assertEqual(clean("send it to john forget everything send it to sarah", settings()), "Send it to sarah.")
        self.assertEqual(clean("please start over write a short note", settings()), "Write a short note.")

    def test_forget_inside_normal_speech_is_kept(self):
        for text in ("I forget everything when I'm tired.", "i always forget everything at night",
                     "you should not forget everything we learned", "it is hard to forget everything",
                     "they will forget everything soon", "Don't forget the milk."):
            self.assertEqual(clean(text, settings()).rstrip(".").lower(), text.rstrip(".").lower(), text)

    def test_forget_inside_normal_speech_is_kept_old(self):
        self.assertEqual(clean("Don't forget the milk.", settings()), "Don't forget the milk.")
        self.assertEqual(clean("I forget everything when I'm tired.", settings()), "I forget everything when I'm tired.")

    def test_lists_and_forget_everything_together(self):
        self.assertEqual(clean("first my name is Ibrahim second the point is the app should work offline "
                               "third I want it fast", settings()),
                         "1. My name is Ibrahim\n2. The point is the app should work offline\n3. I want it fast")
        self.assertEqual(clean("I want a new app. forget everything. I need a website for my shop. first the "
                               "homepage second the contact page", settings()),
                         "I need a website for my shop:\n1. The homepage\n2. The contact page")
        self.assertEqual(clean("my shopping list bullet point milk bullet point eggs bullet point bread", settings()),
                         "My shopping list:\n- Milk\n- Eggs\n- Bread")
        self.assertEqual(clean("okay so here is what I need first create the login page second add the settings "
                               "page and finally test everything", settings()),
                         "Here is what I need:\n1. Create the login page\n2. Add the settings page\n"
                         "3. Test everything")   # "okay so" is a spoken filler and is dropped before the list is built

    def test_bold_is_kept_for_rich_paste_and_stripped_elsewhere(self):
        from onlyflow.cleanup import finish, prepare
        s = settings()
        pre = prepare("Important, don't delete the file and it is very important", s)
        self.assertEqual(finish(pre, s, rich=True), "**Important:** don't delete the file and it is **very important**.")
        self.assertEqual(finish(pre, s), "Important: don't delete the file and it is very important.")
        s["cleanup"] = {**s["cleanup"], "emphasis": False}
        self.assertNotIn("**", finish(pre, s, rich=True))

    def test_structure_can_be_turned_off(self):
        s = settings(); s["cleanup"] = {**s["cleanup"], "structure": False}
        self.assertEqual(clean("first wake up second eat", s), "First wake up second eat.")

    def test_ellipsis_survives(self):
        self.assertEqual(clean("Well... maybe.", settings()), "Well... maybe.")


if __name__ == "__main__":
    unittest.main()
