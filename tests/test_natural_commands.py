"""Commands said naturally at the end of a dictation are carried out, not typed (the user's own wordings)."""

import unittest

from onlyflow.compose import detect

BODY = ("Tomorrow we have a meeting with the design team at ten. We need to finish the landing page, fix the login bug "
        "and send the invoice to the client before Friday.")


class NaturalTailTest(unittest.TestCase):
    def check(self, ending, mode):
        cmd = detect(f"{BODY} {ending}")
        self.assertIsNotNone(cmd, ending)
        self.assertEqual(cmd.mode, mode, ending)
        self.assertTrue(cmd.body.startswith("Tomorrow we have"), cmd.body[:40])
        self.assertNotIn(ending.split()[0].lower(), cmd.body.lower()[-40:].split(), ending)

    def test_summary(self):
        for ending in ("Create this text as a summarize format.", "Summarize this.", "Lastly, summarize this.",
                       "Create this voice text as a summarize.", "Make a summary of it.",
                       "Convert all of this into a short summary.", "Give me summary."):
            self.check(ending, "summary")

    def test_bullets(self):
        for ending in ("Create in bullet point.", "Bullet point this.", "Make it in bullet points.",
                       "Convert this into bullet points please.", "Write it point wise."):
            self.check(ending, "bullets")

    def test_prompt(self):
        for ending in ("Create full detail prompt.", "Create a full detailed prompt for this.",
                       "Convert this into a prompt.", "Make it a proper prompt."):
            self.check(ending, "prompt")

    def test_talking_about_commands_is_not_a_command(self):
        for text in (
            "Why you change my previous main concept? I previously also say you. Now once again I told you, if inside "
            "my voice text I tell you like create this voice text as a summarize, then summarize this. And if I say "
            "create in bullet point also say this.",
            "So do this, not as a text format. If I say summarize then summarize this. If I say bullet point this. If "
            "I say create prompt. So create full detail prompt also. Fix this.",
            f"{BODY} I don't want a summary.",
            f"{BODY} The summary of the meeting was good and everyone agreed with the plan we made last week.",
        ):
            self.assertIsNone(detect(text), text[-60:])

    def test_too_little_to_summarize(self):
        self.assertIsNone(detect("Create this text as a summarize format."))


if __name__ == "__main__":
    unittest.main()
