import unittest

from onlyflow.richtext import cf_html, has_markup, to_html, to_plain


class RichTextTest(unittest.TestCase):
    TEXT = "**Inside this AI studio I need:**\n- Voice access\n- Message access\n\nCreate a full detailed prompt."

    def test_plain_text_has_no_bold_markers_but_keeps_lists(self):
        self.assertEqual(to_plain(self.TEXT),
                         "Inside this AI studio I need:\n- Voice access\n- Message access\n\nCreate a full detailed prompt.")

    def test_html_has_bold_a_list_and_a_paragraph(self):
        self.assertEqual(to_html(self.TEXT),
                         "<p><b>Inside this AI studio I need:</b></p><ul><li>Voice access</li><li>Message access</li></ul>"
                         "<p>Create a full detailed prompt.</p>")

    def test_numbered_lists_and_escaping(self):
        self.assertEqual(to_html("1. Tom & Jerry <3\n2. Done"), "<ol><li>Tom &amp; Jerry &lt;3</li><li>Done</li></ol>")

    def test_markup_detection(self):
        self.assertTrue(has_markup(self.TEXT))
        self.assertTrue(has_markup("1. One\n2. Two"))
        self.assertFalse(has_markup("Just a normal sentence - with a dash. And 2. things."))

    def test_unicode_survives(self):
        self.assertIn("<li>আমার নাম</li>", to_html("1. আমার নাম\n2. আমার কাজ"))

    def test_cf_html_offsets_point_at_the_fragment(self):
        fragment = "<p><b>বাংলা & हिन्दी</b></p>"
        data = cf_html(fragment)
        fields = {}
        for line in data.split(b"\r\n")[:5]:
            key, _, value = line.partition(b":")
            fields[key.decode()] = int(value) if value.isdigit() else value
        self.assertEqual(data[fields["StartFragment"]:fields["EndFragment"]].decode("utf-8"), fragment)
        self.assertEqual(fields["EndHTML"], len(data))
        self.assertTrue(data[fields["StartHTML"]:].startswith(b"<html>"))


if __name__ == "__main__":
    unittest.main()
