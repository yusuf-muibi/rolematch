"""Cleaning helpers. Everything a site sends is treated as untrusted text."""
import html
import re
import unicodedata
from html.parser import HTMLParser

BLOCKS = {"p", "div", "br", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
SKIP = {"script", "style"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skipping = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skipping += 1
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skipping = max(0, self.skipping - 1)
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def plain(value):
    """HTML or text in, readable plain text out."""
    parser = _Text()
    parser.feed(str(value or ""))
    parser.close()
    text = "".join(parser.parts).replace("\x00", "").replace("\xa0", " ")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def one_line(value, limit):
    text = html.unescape(str(value or "")).replace("\x00", "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def key(value):
    """Lower case letters and digits only, for comparing names."""
    text = unicodedata.normalize("NFKD", str(value or "")).lower().replace("&", " and ")
    text = "".join(c for c in text if not unicodedata.combining(c))
    # Keep + and # so that C, C++ and C# stay different jobs.
    return " ".join(re.findall(r"[^\W_]+[+#]*", text))
