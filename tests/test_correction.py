"""Deterministic tests for the AI cleanup layer: validation, fallback and script preservation.

The real model's behaviour is measured separately (scripts/eval_correction.py); these tests use
fake providers so they never depend on model output.
"""

import unittest

from onlyflow.correction import Corrector, dominant_script, validate


class FakeTokenizer:
    def encode(self, text, add_special_tokens=False):
        class E:
            ids = text.split()
        return E()


class FakeProvider:
    name = "fake"

    def __init__(self, reply=None, error=None):
        self.reply, self.error = reply, error
        self.tokenizer = FakeTokenizer()

    def complete(self, system, examples, text, max_new_tokens):
        if self.error:
            raise self.error
        return self.reply


def corrector_with(provider) -> Corrector:
    c = Corrector(None)
    c.provider = provider
    return c


class ValidateTest(unittest.TestCase):
    def test_accepts_grammar_fix(self):
        self.assertEqual(validate("She don't know how to make this video.", "She doesn't know how to make this video.")[0],
                         "She doesn't know how to make this video.")

    def test_accepts_shorter_output_from_self_correction(self):
        out, _ = validate("Schedule the call for Friday. Actually, schedule it for Saturday.",
                          "Schedule the call for Saturday.")
        self.assertEqual(out, "Schedule the call for Saturday.")

    def test_strips_labels_quotes_and_fences(self):
        self.assertEqual(validate("i want an app", 'Corrected text: "I want an app."')[0], "I want an app.")
        self.assertEqual(validate("i want an app", "```\nI want an app.\n```")[0], "I want an app.")

    def test_rejects_empty(self):
        self.assertIsNone(validate("hello there", "   ")[0])

    def test_rejects_translation_roman_hinglish_to_devanagari(self):
        out, reason = validate("Yaar mujhe ek website banana hai jo mera kaam easy kar de.",
                               "यार, मुझे एक वेबसाइट बनानी है जो मेरा काम आसान कर दे।")
        self.assertIsNone(out)
        self.assertIn("script", reason)

    def test_rejects_translation_to_english(self):
        out, _ = validate("मुझे एक वेबसाइट बनानी है जो मेरा काम आसान कर दे।",
                          "I want to build a website that makes my work easier.")
        self.assertIsNone(out)

    def test_keeps_mixed_hindi_english(self):
        raw = "इस app में speech recognition का नया feature add करना है"
        self.assertEqual(validate(raw, raw + "।")[0], raw + "।")

    def test_rejects_invented_content(self):
        out, reason = validate("Tell him to bring the", "Tell him to bring the documents and the laptop tomorrow morning.")
        self.assertIsNone(out)

    def test_rejects_rewrite_with_new_words(self):
        out, _ = validate("send me the report today", "Kindly forward the quarterly summary immediately.")
        self.assertIsNone(out)

    def test_allows_removing_repeats_and_tics(self):
        out, _ = validate("hi how are you how can i help you tell me yeah how can i help you",
                          "Hi, how are you? How can I help you? Tell me.")
        self.assertEqual(out, "Hi, how are you? How can I help you? Tell me.")
        self.assertIsNotNone(validate("i am saying one to three no no no i am saying two to three",
                                      "I am saying two to three.")[0])

    def test_rejects_keeping_the_wrong_half_of_a_correction(self):
        out, reason = validate("the price is five hundred no no six hundred rupees", "The price is five hundred rupees.")
        self.assertIsNone(out)
        self.assertIn("corrected-away", reason)
        self.assertIsNotNone(validate("the price is five hundred no no six hundred rupees",
                                      "The price is six hundred rupees.")[0])

    def test_rejects_an_invented_acronym(self):
        out, reason = validate("yeah i know everything right you know that", "AI knows everything, right? You know that.")
        self.assertIsNone(out)
        self.assertIn("acronym", reason)
        self.assertIsNotNone(validate("send it to the usa office", "Send it to the USA office.")[0])

    def test_strips_written_label(self):
        self.assertEqual(validate("send it", "Written: Send it.")[0], "Send it.")

    def test_rejects_answering_instead_of_transcribing(self):
        out, _ = validate("write me a full detailed prompt for my app",
                          "Sure! Here is a detailed prompt: You are an expert assistant who helps users design apps.")
        self.assertIsNone(out)

    def test_allows_dropping_repeated_or_corrected_content(self):
        self.assertIsNotNone(validate("Make the video ten minutes long. No, make it five minutes.",
                                      "Make the video five minutes long.")[0])
        self.assertIsNotNone(validate("Main kal office jaunga, nahi actually parso jaunga.", "Main parso office jaunga.")[0])
        self.assertIsNotNone(validate("I want to create an app. I want to create an app that edits videos.",
                                      "I want to create an app that edits videos.")[0])

    def test_drops_commentary_on_new_lines(self):
        self.assertEqual(validate("hello how are you", "Hello, how are you?\n(I added punctuation.)")[0],
                         "Hello, how are you?")

    def test_dominant_script(self):
        self.assertEqual(dominant_script("मुझे app चाहिए"), "devanagari")
        self.assertEqual(dominant_script("আমি বাংলায় বলছি"), "bengali")
        self.assertEqual(dominant_script("Main parso jaunga"), "latin")


class DroppedContentTest(unittest.TestCase):
    SOURCE = ("in this video i told you how you can create content as like me it's very easy like you want some "
              "like chair table camera and wi-fi and your laptop you don't need to be as a studio so many things")

    def test_rejects_an_answer_that_deletes_a_whole_list_of_things(self):
        out, reason = validate(self.SOURCE, "In this video, I told you how to create content like me, and it's "
                                            "very easy. You don't need to be as a studio. So many things.")
        self.assertIsNone(out)
        self.assertIn("dropped real content", reason)

    def test_keeps_an_answer_that_only_removes_fillers_and_repeats(self):
        out, _ = validate(self.SOURCE, "In this video I told you how you can create content as like me. It's very "
                                       "easy. You want some chair, table, camera and Wi-Fi and your laptop. You don't "
                                       "need to be as a studio. So many things.")
        self.assertIsNotNone(out)
        self.assertIsNotNone(validate("um so basically i i want to uh build a website like you know for my business",
                                      "I want to build a website for my business.")[0])


class SplitForModelTest(unittest.TestCase):
    def test_short_text_stays_whole(self):
        from onlyflow.correction import split_for_model
        self.assertEqual(split_for_model("Send it to Sarah. Thanks."), ["Send it to Sarah. Thanks."])

    def test_long_text_is_cut_at_sentence_ends_without_losing_words(self):
        from onlyflow.correction import split_for_model
        text = " ".join(f"This is sentence number {i} and it has a few words in it." for i in range(14))
        chunks = split_for_model(text)
        self.assertGreater(len(chunks), 3)
        self.assertEqual(" ".join(chunks).split(), text.split())
        self.assertTrue(all(len(c.split()) <= 40 for c in chunks))
        self.assertTrue(all(c.rstrip().endswith(".") for c in chunks))

    def test_a_sentence_is_never_cut_even_when_very_long(self):
        from onlyflow.correction import MAX_MODEL_WORDS, split_for_model
        text = " ".join(f"word{i}" for i in range(130))
        self.assertEqual(split_for_model(text), [text])
        self.assertGreater(len(text.split()), MAX_MODEL_WORDS)

    def test_long_unpunctuated_stretch_is_not_sent_to_the_model(self):
        text = " ".join(f"word{i}" for i in range(100))
        r = corrector_with(FakeProvider("SHOULD NOT BE USED")).correct(text, "en")
        self.assertFalse(r.accepted)
        self.assertEqual(r.text, text)

    def test_reworded_or_reordered_answers_are_rejected(self):
        src = "i want to build a website for my small business next month and add a contact page"
        out, reason = validate(src, "I plan to create a web page for my startup soon, including a contact form.")
        self.assertIsNone(out)
        self.assertRegex(reason, "new words|reworded")
        # same words in a different order: only the order check can catch this
        out, reason = validate("first send the report then call the client and book the meeting room for tomorrow",
                               "Book the meeting room for tomorrow, call the client, then send the report first.")
        self.assertIsNone(out)
        self.assertIn("reworded", reason)
        # but small grammar fixes stay allowed
        self.assertIsNotNone(validate("she don't know how to make this video yet", "She doesn't know how to make this video yet.")[0])


class ChunkFallbackTest(unittest.TestCase):
    def test_one_bad_chunk_keeps_its_own_text_while_good_chunks_are_cleaned(self):
        good = "Please send the file today. "
        bad = "Then call me about the budget meeting tomorrow morning please. "
        text = (good * 7 + bad * 6).strip()  # the first ~40 words are all "good", the rest all "bad"

        class Flaky(FakeProvider):
            def complete(self, system, examples, chunk, max_new_tokens):
                return "Sure! Here is what I think about that whole situation and plan." if "budget" in chunk else \
                    chunk.replace("Please", "PLEASE")

        r = corrector_with(Flaky("")).correct(text, "en")
        self.assertTrue(r.accepted)
        self.assertIn("PLEASE send the file today.", r.text)
        self.assertIn("Then call me about the budget meeting tomorrow morning please.", r.text)
        self.assertNotIn("Sure!", r.text)


class NeedsCleanupTest(unittest.TestCase):
    def test_clean_sentences_skip_the_model(self):
        from onlyflow.correction import needs_cleanup
        self.assertFalse(needs_cleanup("Can you send me the report before the meeting tomorrow?"))
        self.assertFalse(needs_cleanup("The cat sat on the mat. Fix the bug in the settings page."))

    def test_messy_sentences_go_to_the_model(self):
        from onlyflow.correction import needs_cleanup
        self.assertTrue(needs_cleanup("I'll call you at five uh actually make it six"))
        self.assertTrue(needs_cleanup("can you can you send me the file"))
        self.assertTrue(needs_cleanup("how can I help you tell me how can I help you"))
        self.assertTrue(needs_cleanup("still same problem the filler word also right now capture and edit it"))


class PromptFileTest(unittest.TestCase):
    def test_prompt_and_examples_load_from_doc(self):
        from onlyflow.correction import load_prompt
        system, examples = load_prompt()
        self.assertIn("SELF-CORRECTIONS", system)
        self.assertIn(("i am saying one to three no no no i am saying two to three", "I am saying two to three."),
                      examples)
        self.assertGreaterEqual(len(examples), 10)


class CorrectorTest(unittest.TestCase):
    def test_uses_valid_model_output(self):
        r = corrector_with(FakeProvider("I want to create an app.")).correct("I want want to create an app.", "en")
        self.assertTrue(r.accepted)
        self.assertTrue(r.was_modified)
        self.assertEqual(r.text, "I want to create an app.")
        self.assertEqual(r.original, "I want want to create an app.")

    def test_falls_back_when_provider_unavailable(self):
        r = Corrector(None).correct("Valid raw transcript.", "en")
        self.assertFalse(r.accepted)
        self.assertEqual(r.text, "Valid raw transcript.")

    def test_falls_back_when_provider_errors(self):
        r = corrector_with(FakeProvider(error=RuntimeError("CUDA out of memory"))).correct("Keep me.", "en")
        self.assertFalse(r.accepted)
        self.assertEqual(r.text, "Keep me.")
        self.assertIn("provider error", r.reason)

    def test_falls_back_on_unsafe_output(self):
        r = corrector_with(FakeProvider("मुझे पता नहीं")).correct("I don't know.", "en")
        self.assertFalse(r.accepted)
        self.assertEqual(r.text, "I don't know.")

    def test_language_comes_from_speech_engine_not_model(self):
        r = corrector_with(FakeProvider("আমি পরশু অফিসে যাব।")).correct("আমি আমি পরশু অফিসে যাব", "bn")
        self.assertEqual((r.language, r.script), ("bn", "bengali"))


if __name__ == "__main__":
    unittest.main()
