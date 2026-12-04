import unittest
from unittest import mock

from onlyflow import compose
from onlyflow.config import DEFAULTS


def run(text, writer=None, **cleanup):
    settings = {**DEFAULTS, "cleanup": {**DEFAULTS["cleanup"], "compose": True, **cleanup}}
    return compose.run(text, settings, writer)


class TriggerTest(unittest.TestCase):
    def check(self, said, mode, body_start):
        cmd = compose.detect(said)
        self.assertIsNotNone(cmd, said)
        self.assertEqual(cmd.mode, mode)
        self.assertTrue(cmd.body.lower().startswith(body_start.lower()), cmd.body)

    def test_prompt_at_the_start(self):
        self.check("Create a detailed prompt. I want a telegram bot for payments.", "prompt", "I want a telegram bot")
        self.check("create prompt for a video editing reel with fast animation", "prompt", "a video editing reel")
        self.check("Write me a full detailed prompt for my app that sends daily reminders", "prompt", "my app")
        self.check("Make a very detailed and professional prompt about a gym website with pricing", "prompt", "a gym website")
        self.check("Okay, so please create a full detailed prompt: build a quiz app for students", "prompt", "build a quiz app")

    def test_email_and_cta_at_the_start(self):
        self.check("Write an email to Priya about the pending invoice from last week", "email", "to Priya about")
        self.check("draft an email: tell the team the office is closed on Monday", "email", "tell the team")
        self.check("call to action: join my free live class on video editing this Sunday", "cta", "join my free")
        self.check("Create a call to action for my channel, subscribe for daily AI tips", "cta", "my channel")
        self.check("email format: ask the client for the final logo files", "email", "ask the client")

    def test_command_at_the_end(self):
        self.check("Tell Rahul that the meeting is moved to Friday at 4 PM, in email format.", "email", "Tell Rahul")
        self.check("I need a website for my gym with pricing and a contact form, make it a detailed prompt", "prompt",
                   "I need a website")
        self.check("follow my page for daily instagram reel editing tips, in call to action format", "cta", "follow my page")

    def test_hinglish_commands(self):
        self.check("prompt banao ek website jo mere business ke liye ho aur customers ko message bheje", "prompt", "ek website")
        self.check("email likho client ko ki kal ka meeting cancel ho gaya hai", "email", "client ko")

    def test_ordinary_dictation_is_left_alone(self):
        for text in (
            "I will send it in an email tomorrow morning to the whole team",
            "Please give a prompt reply to the customer about the payment",
            "The email format is not correct in this form",
            "Create prompt",                                   # nothing to compose
            "write an email",                                  # nothing to compose
            "First, create a full detailed prompt, whatever I say.",   # too short once the command is removed
            "Hello, how are you today?",
            "I think this call to action is too weak for the page",
        ):
            self.assertIsNone(compose.detect(text), text)

    def test_can_be_turned_off(self):
        self.assertIsNone(run("Create a detailed prompt. I want a telegram bot for payments.", compose=False))


class PromptTest(unittest.TestCase):
    SAID = ("Create a detailed prompt. I want a telegram bot where users share payment screenshots and admins accept or "
            "reject them. If the owner accepts or rejects, remove the post for all other admins. Don't show the payment "
            "details to any other admin. What happens when two admins click together? Add a how to use button.")

    def test_sections_are_filled_from_the_dictation(self):
        mode, text = run(self.SAID)
        self.assertEqual(mode, "prompt")
        for heading in ("Role:", "Objective:", "Requirements:", "Constraints:", "Questions to answer:", "Output format:",
                        "Quality checks:"):
            self.assertIn(f"**{heading}**", text)
        self.assertIn("You are a senior software engineer.", text)
        self.assertIn("Create a telegram bot where users share payment screenshots and admins accept or reject them.", text)
        self.assertIn("1. If the owner accepts or rejects, remove the post for all other admins.", text)
        self.assertIn("2. Add a how to use button.", text)
        self.assertIn("- Don't show the payment details to any other admin.", text)
        self.assertIn("- What happens when two admins click together?", text)

    def test_nothing_is_invented(self):
        _, text = run(self.SAID)
        self.assertNotIn("password", text.lower())
        self.assertNotIn("database", text.lower())

    def test_domain_picks_the_role(self):
        self.assertIn("video editor", run("create prompt for a video editing reel with fast animation and captions")[1])
        self.assertIn("expert assistant", run("create prompt for planning my weekend trip with family and friends")[1])

    def test_want_to_becomes_an_instruction(self):
        _, text = run("create prompt: I want to change something like the owner id accept or reject for every post")
        self.assertIn("Change something like the owner id accept or reject for every post.", text)

    def test_plain_text_drops_only_the_bold_markers(self):
        _, text = run(self.SAID)
        plain = text.replace("**", "")
        self.assertTrue(plain.startswith("Role:\nYou are"))


class EmailTest(unittest.TestCase):
    def test_tell_someone(self):
        mode, text = run("Tell Rahul that the meeting is moved to Friday at 4 PM, in email format.")
        self.assertEqual(mode, "email")
        self.assertIn("**Subject:** Meeting moved to Friday at 4 PM", text)
        self.assertIn("Dear Rahul,", text)
        self.assertIn("I am writing to let you know that the meeting is moved to Friday at 4 PM.", text)
        self.assertTrue(text.rstrip().endswith("Best regards,"))

    def test_ask_for_something_without_a_name(self):
        _, text = run("I want to ask the client for the final logo files and brand colors. Make it a professional email.")
        self.assertIn("Hello,", text)
        self.assertIn("I am writing to ask you for the final logo files and brand colors.", text)
        self.assertIn("**Subject:** Request for final logo files and brand colors", text)

    def test_regarding_a_topic(self):
        _, text = run("Write an email to Priya about the pending invoice which was due last week")
        self.assertIn("Dear Priya,", text)
        self.assertIn("**Subject:** Pending invoice due last week", text)

    def test_casual_tone(self):
        settings = {**DEFAULTS, "cleanup": {**DEFAULTS["cleanup"], "compose": True},
                    "styles": {**DEFAULTS["styles"], "email": "casual"}}
        _, text = compose.run("Tell Sam that lunch is at one, in email format.", settings)
        self.assertIn("Hi Sam,", text)
        self.assertNotIn("I hope you are doing well", text)
        self.assertTrue(text.rstrip().endswith("Thanks,"))

    def test_a_role_is_not_a_name(self):
        _, text = run("Write an email to my manager about the delay in the project delivery")
        self.assertIn("Hello,", text)


class CallToActionTest(unittest.TestCase):
    def test_button_and_alternatives(self):
        mode, text = run("call to action: join my free live class on video editing this Sunday")
        self.assertEqual(mode, "cta")
        self.assertIn("**Headline:**\nJoin my free live class on video editing this Sunday", text)
        self.assertIn("**Button:**\nJoin My Free Live Class", text)
        self.assertIn("- Don't wait. Join my free live class now.", text)

    def test_no_action_word_falls_back(self):
        _, text = run("call to action: the new reel course for beginners is open this month")
        self.assertIn("**Button:**\nGet Started", text)


class ModelLineTest(unittest.TestCase):
    """The 0.6B model may only add a short line, and only with words you said."""

    SAID = "Tell Rahul that tomorrow's shoot is cancelled because of rain, in email format."

    def test_grounded_line_is_used(self):
        _, text = run(self.SAID, writer=lambda s, e, t: "Shoot cancelled because of rain")
        self.assertIn("**Subject:** Shoot cancelled because of rain", text)

    def test_invented_word_is_rejected(self):
        _, text = run(self.SAID, writer=lambda s, e, t: "Meeting cancelled due to rain")
        self.assertNotIn("Meeting cancelled", text)
        self.assertIn("**Subject:**", text)

    def test_request_is_only_allowed_when_something_was_asked(self):
        asked = "I want to ask the client for the final logo files. Make it a professional email."
        _, ok = run(asked, writer=lambda s, e, t: "Request for final logo files")
        self.assertIn("**Subject:** Request for final logo files", ok)
        _, text = run("Write an email to Priya about the pending invoice due last week",
                      writer=lambda s, e, t: "Request for pending invoice due last week")
        self.assertIn("**Subject:** Pending invoice due last week", text)

    def test_too_long_or_broken_writer_is_ignored(self):
        _, long = run(self.SAID, writer=lambda s, e, t: "Shoot cancelled because of rain " * 5)
        self.assertNotIn("rain Shoot", long)

        def boom(*_):
            raise RuntimeError("engine stopped")
        _, text = run(self.SAID, writer=boom)
        self.assertIn("Dear Rahul,", text)


class SwitchTest(unittest.TestCase):
    def test_nothing_is_composed_when_the_user_turns_it_off(self):
        said = "Create a detailed prompt I want a telegram bot for payments"
        self.assertTrue(DEFAULTS["cleanup"]["compose"])
        self.assertIsNotNone(compose.run(said, DEFAULTS))
        self.assertIsNone(compose.run(said, {**DEFAULTS, "cleanup": {**DEFAULTS["cleanup"], "compose": False}}))
        self.assertIsNone(compose.run(said, {**DEFAULTS, "cleanup": {"fillers": True}}))

    def test_ordinary_sentences_are_not_commands(self):
        for said in ("I need a prompt to download and paste my clipboard", "Help me with this prompt I can download",
                     "I like bullet points in my notes because they are clear",
                     "Please summarize the bullet points we wrote yesterday"):
            self.assertIsNone(compose.detect(said), said)

    def test_format_commands(self):
        self.assertEqual(compose.detect("We met the team and decided to launch on Friday. Summarize this.").mode, "summary")
        self.assertEqual(compose.detect("We need milk, eggs and bread today, give it with bullet points").mode, "bullets")
        cmd = compose.detect("I want a bot where users share screenshots, write a full detailed prompt for this")
        self.assertEqual((cmd.mode, cmd.body), ("prompt", "I want a bot where users share screenshots"))
        mode, text = compose.run("We need milk from the shop. We also need eggs and bread. Give it with bullet points.", DEFAULTS)
        self.assertEqual(mode, "bullets")
        self.assertEqual(text.count("- "), 2)
        mode, text = compose.run("The server went down at nine because the disk was full. We fixed it by ten. "
                                 "Summarize this.", DEFAULTS)
        self.assertEqual(mode, "summary")
        self.assertIn("**Main points**", text)


class MasterSwitchAndApiTest(unittest.TestCase):
    SAID = "Tell Rahul that the meeting moved to Friday at four, in email format."

    def test_off_means_plain_dictation(self):
        import copy
        s = copy.deepcopy(DEFAULTS)
        s["cleanup"]["compose"] = False
        self.assertIsNone(compose.run("I want a bot where users share screenshots, write a full detailed prompt for this", s))

    def test_email_goes_to_the_api_like_on_mobile_and_never_wakes_the_local_model(self):
        asked = []
        chain = mock.MagicMock(available=True)
        chain.ask = lambda system, body, **kw: asked.append((system, body)) or "Subject: Meeting moved"
        writer = mock.MagicMock(side_effect=AssertionError("the local model must not be used"))
        mode, text = compose.run(self.SAID, DEFAULTS, writer, chain)
        self.assertEqual((mode, text), ("email", "Subject: Meeting moved"))
        self.assertIn("email", asked[0][0])
        self.assertIn("Tone: formal", asked[0][0])


if __name__ == "__main__":
    unittest.main()
