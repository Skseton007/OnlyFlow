import re
import unittest

from onlyflow.structure import structure


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", text.lower())


class StructureTest(unittest.TestCase):
    def test_numbered_list_with_intro(self):
        out = structure("Here is the plan. First my name is Ibrahim, second the point is the new app, "
                        "third send me the draft")
        self.assertEqual(out, "**Here is the plan:**\n1. My name is Ibrahim\n2. The point is the new app\n"
                              "3. Send me the draft")

    def test_numbered_list_without_intro(self):
        self.assertEqual(structure("First wake up. Second drink water. Third go for a walk."),
                         "1. Wake up\n2. Drink water\n3. Go for a walk")

    def test_number_words_and_finally(self):
        out = structure("Number one buy milk, number two buy eggs and finally buy bread")
        self.assertEqual(out, "1. Buy milk\n2. Buy eggs\n3. Buy bread")

    def test_closing_remark_stays_outside_the_list(self):
        out = structure("First open the app, second press record. Then it just works for everyone.")
        self.assertEqual(out, "1. Open the app\n2. Press record\n\nThen it just works for everyone.")

    def test_bullet_points(self):
        out = structure("My shopping list, bullet point milk, bullet point eggs, bullet point bread")
        self.assertEqual(out, "**My shopping list:**\n- Milk\n- Eggs\n- Bread")

    def test_talking_about_bullets_is_not_a_list(self):
        for text in ("They create automatic bullet points and whatever the structure they follow.",
                     "If needed bullet point, use bullet points. If needed, add this.",
                     "I want it to bullet point things when I list them.",
                     "A bullet hit the wall."):
            self.assertEqual(structure(text), text, text)

    def test_bullets_without_commas_need_three_markers(self):
        self.assertEqual(structure("my shopping list bullet point milk bullet point eggs bullet point bread"),
                         "**My shopping list:**\n- Milk\n- Eggs\n- Bread")
        self.assertEqual(structure("my shopping list bullet point milk bullet point eggs"),
                         "my shopping list bullet point milk bullet point eggs")

    def test_hindi_and_bengali_ordinals(self):
        self.assertEqual(structure("पहला मेरा नाम दूसरा मेरा काम"), "1. मेरा नाम\n2. मेरा काम")
        self.assertEqual(structure("প্রথম আমার নাম দ্বিতীয় আমার কাজ"), "1. আমার নাম\n2. আমার কাজ")

    def test_ordinary_speech_is_left_alone(self):
        for text in ("This is the first time I tried it.", "I came first and she came second.",
                     "The first and second time were hard.", "Send it to the second floor.", "Hello, how are you?"):
            self.assertEqual(structure(text), text, text)

    def test_one_item_is_not_a_list(self):
        self.assertEqual(structure("First of all thank you."), "First of all thank you.")

    def test_long_dictation_becomes_paragraphs_without_changing_words(self):
        text = ("I want to build an app for my business. It should record my voice. It should clean the text. "
                "It should paste it anywhere. Also I want it to work offline. But it must be fast. "
                "Now let me explain the design. It has a small pill at the bottom. It shows waves while I talk. "
                "Finally I want a settings page. It should be simple. " * 2).strip()
        out = structure(text)
        self.assertIn("\n\n", out)
        self.assertEqual(words(out), words(text))
        for paragraph in out.split("\n\n"):
            self.assertLessEqual(len(re.split(r"(?<=[.!?])\s+", paragraph)), 5)

    def test_your_ai_studio_dictation_becomes_a_structured_outline(self):
        spoken = ("Create an AI studio and inside this AI studio I need something like first I need voice access "
                  "I need message access I need AI video generation audio generation I need also one more thing like "
                  "prompt generation create a full detail prompt and also create every bullet point")
        self.assertEqual(structure(spoken),
                         "**Create an AI studio and inside this AI studio I need:**\n- Voice access\n- Message access\n"
                         "- AI video generation\n- Audio generation\n- Prompt generation\n\n"
                         "Create a full detail prompt and also create every bullet point")

    def test_the_same_dictation_with_punctuation(self):
        spoken = ("Create an AI studio, and inside this AI studio, I need something like first I need voice access. "
                  "I need message access. I need AI video generation, audio generation. I need also one more thing, "
                  "like prompt generation. Create a full detailed prompt. And also create every bullet point.")
        self.assertEqual(structure(spoken),
                         "**Create an AI studio, and inside this AI studio I need:**\n- Voice access\n- Message access\n"
                         "- AI video generation\n- Audio generation\n- Prompt generation\n\n"
                         "Create a full detailed prompt. And also create every bullet point.")

    def test_earlier_sentences_stay_outside_the_heading(self):
        self.assertEqual(structure("I want an app. It should be fast. It should be simple. It should work."),
                         "I want an app.\n\n**It should:**\n- Be fast\n- Be simple\n- Work")

    def test_it_should_starts_a_new_sentence_even_without_punctuation(self):
        self.assertEqual(structure("i want to build a website for my shop it should be fast it should be simple "
                                   "it should work on mobile"),
                         "I want to build a website for my shop\n\n**It should:**\n- Be fast\n- Be simple\n- Work on mobile")

    def test_a_list_of_commands(self):
        self.assertEqual(structure("add a login page add a settings page add a profile page and add a billing page"),
                         "- Add a login page\n- Add a settings page\n- Add a profile page\n- Add a billing page")

    def test_only_two_repeats_or_long_sentences_are_not_lists(self):
        for text in ("I want a coffee and I want a sandwich.",
                     "I need to finish the quarterly financial report for the whole company before the end of the "
                     "week. I need to review every single department budget with the managers on Friday morning. "
                     "I need to send all the final numbers to the board of directors by Monday."):
            self.assertEqual(structure(text), text)

    def test_the_words_of_an_implicit_list_are_never_changed(self):
        spoken = "I need voice access I need message access I need video generation I need audio generation"
        out = structure(spoken)
        self.assertEqual([w for w in words(out) if w != "i" and w != "need"],
                         [w for w in words(spoken) if w != "i" and w != "need"])

    def test_important_labels_and_stressed_phrases_become_bold(self):
        from onlyflow.structure import emphasize
        self.assertEqual(emphasize("Important, don't delete the file."), "**Important:** don't delete the file.")
        self.assertEqual(emphasize("Send it today. Warning: this cannot be undone."),
                         "Send it today. **Warning:** this cannot be undone.")
        self.assertEqual(emphasize("This is very important and I mean it."), "This is **very important** and I mean it.")
        self.assertEqual(emphasize("Don't forget the milk."), "**Don't forget** the milk.")

    def test_spoken_bold_command(self):
        from onlyflow.structure import emphasize
        self.assertEqual(emphasize("Please start bold deploy on Friday stop bold and tell the team."),
                         "Please **deploy on Friday** and tell the team.")
        self.assertEqual(emphasize("bold on the final price end bold is 500"), "**the final price** is 500")

    def test_bold_never_nests_and_ordinary_speech_is_untouched(self):
        from onlyflow.structure import emphasize
        self.assertEqual(emphasize("start bold this is very important stop bold"), "**this is very important**")
        for text in ("I note that it is important to rest.", "Hello, how are you?", "It is important."):
            self.assertEqual(emphasize(text), text)

    def test_bold_changes_no_words(self):
        from onlyflow.structure import emphasize
        text = "Important, this is very important so don't forget it"
        self.assertEqual(words(emphasize(text)), words(text))

    def test_short_text_is_never_split(self):
        text = "I want an app. Speed matters a lot. Simplicity matters too. Everything runs locally. Done."
        self.assertEqual(structure(text), text)

    def test_words_are_never_changed_by_lists(self):
        text = "First my name is Ibrahim second the point is the new app third send me the draft"
        listed = [w for w in words(structure(text)) if w not in ("1", "2", "3")]  # the numbers are the only addition
        self.assertEqual(listed, [w for w in words(text) if w not in ("first", "second", "third")])

    def test_already_formatted_text_is_untouched(self):
        text = "Plan:\n1. One\n2. Two"
        self.assertEqual(structure(text), text)


if __name__ == "__main__":
    unittest.main()
