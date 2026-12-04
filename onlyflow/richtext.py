"""Rich-text pasting: dictated text carries light markup that becomes real formatting where the target
app supports it, and disappears everywhere else.

Markup in the text OnlyFlow builds:
  **bold**            -> <b>bold</b>
  lines "- item"      -> a bulleted list (<ul>)
  lines "1. item"     -> a numbered list (<ol>)
  blank-line breaks   -> separate paragraphs

The clipboard gets BOTH versions: plain text without any markers (Notepad, terminals, code editors,
chat boxes paste this) and "HTML Format" (Word, Google Docs, Gmail, Outlook, Notion, Slack, Teams paste
this, with real bold and lists). HTML is only attached when the text actually has markup, so ordinary
sentences paste exactly as before and never change the destination's font.
"""

import html
import re

_BOLD = re.compile(r"\*\*(.+?)\*\*", re.S)
_BULLET = re.compile(r"^- (.*)$")
_NUMBERED = re.compile(r"^\d+\. (.*)$")


def to_plain(text: str) -> str:
    """The text without bold markers: lists keep their "- " and "1." prefixes, which read fine anywhere."""
    return text.replace("**", "")


def has_markup(text: str) -> bool:
    return "**" in text or bool(re.search(r"(?m)^(?:- |\d+\. )", text))


def _inline(line: str) -> str:
    return _BOLD.sub(lambda m: f"<b>{m.group(1)}</b>", html.escape(line, quote=False))


def to_html(text: str) -> str:
    """An HTML fragment for `text` (no <html>/<body> wrapper)."""
    out: list[str] = []
    mode = None            # "ul" | "ol" | "p" | None
    paragraph: list[str] = []

    def close() -> None:
        nonlocal mode, paragraph
        if mode == "p" and paragraph:
            out.append("<p>" + "<br>".join(paragraph) + "</p>")
        elif mode in ("ul", "ol"):
            out.append(f"</{mode}>")
        mode, paragraph = None, []

    for line in text.split("\n"):
        bullet, numbered = _BULLET.match(line), _NUMBERED.match(line)
        if bullet or numbered:
            want = "ul" if bullet else "ol"
            if mode != want:
                close()
                out.append(f"<{want}>")
                mode = want
            out.append(f"<li>{_inline((bullet or numbered).group(1))}</li>")
        elif not line.strip():
            close()
        else:
            if mode != "p":
                close()
                mode = "p"
            paragraph.append(_inline(line))
    close()
    return "".join(out)


def cf_html(fragment: str) -> bytes:
    """Wrap an HTML fragment in the Windows "HTML Format" clipboard envelope (UTF-8, byte offsets)."""
    head = "Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    prefix = "<html><body>\r\n<!--StartFragment-->"
    suffix = "<!--EndFragment-->\r\n</body></html>"
    header_len = len(head.format(0, 0, 0, 0).encode("ascii"))
    start_html = header_len
    start_fragment = start_html + len(prefix.encode("utf-8"))
    end_fragment = start_fragment + len(fragment.encode("utf-8"))
    end_html = end_fragment + len(suffix.encode("utf-8"))
    return (head.format(start_html, end_html, start_fragment, end_fragment) + prefix + fragment + suffix).encode("utf-8")
