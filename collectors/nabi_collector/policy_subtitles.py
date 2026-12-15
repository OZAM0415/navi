"""Project the three optional policy-news XML slots to plain text."""
import re
from collections.abc import Iterator
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


SLOTS = ("SubTitle1", "SubTitle2", "SubTitle3")
BLOCKS = frozenset(
    "address article aside blockquote br dd div dl dt fieldset figcaption figure footer form "
    "h1 h2 h3 h4 h5 h6 header hr li main nav ol p pre section table td th tr ul".split()
)
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
OMIT = frozenset(
    "script style head title template noscript iframe object svg canvas datacontents "
    "image editor modifyid modifydate contentsstatus".split()
)
HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I)
MARKUP = re.compile(r"<(?:/?[A-Za-z]|[!?])")
RESIDUAL_TAG = re.compile(r"<(?:/?[A-Za-z][^<>]*[=>]|[!?])")


def _hidden(tag: str, attrs: dict[str, str | None]) -> bool:
    return (
        tag in OMIT or "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true"
        or HIDDEN_STYLE.search(attrs.get("style") or "") is not None
    )


def _xml_fragments(node: ET.Element) -> Iterator[str]:
    # ElementTree has already resolved XML entities and CDATA. Never serialize attributes.
    tag = node.tag.rpartition("}")[2].lower()
    if tag == "img" or _hidden(tag, {k.lower(): v for k, v in node.items()}):
        return
    if tag in BLOCKS:
        yield " "
    if node.text:
        yield node.text
    for child in node:
        yield from _xml_fragments(child)
        if child.tail:
            yield child.tail
    if tag in BLOCKS:
        yield " "


class _SubtitleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
        elif tag not in VOID and _hidden(tag, dict(attrs)):
            self.hidden.append(tag)
        elif tag in BLOCKS:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTML ignores a trailing slash on non-void elements like script
        # and hidden spans. XML empty nodes were handled by _xml_fragments.
        if tag not in VOID and tag not in {"svg", "image"} and _hidden(tag, dict(attrs)):
            self.handle_starttag(tag, attrs)
        else:
            super().handle_startendtag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
        elif tag in BLOCKS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)

    def plain_text(self, node: ET.Element) -> str | None:
        for fragment in _xml_fragments(node):
            self.feed(fragment)
            # close() may silently discard a truncated tag.
            if MARKUP.match(self.rawdata):
                raise ValueError("invalid_subtitle")
            # Flush character references per XML text/tail. An ampersand at
            # one boundary must not combine with "copy;" in the next node.
            self.close()
        text = " ".join("".join(self.parts).split())
        # Reject leftover tag syntax, but allow an escaped comparison like A&lt;B.
        if self.hidden or RESIDUAL_TAG.search(text):
            raise ValueError("invalid_subtitle")
        return text or None


def subtitles(item: ET.Element) -> dict[str, str | None]:
    result: dict[str, str | None] = dict.fromkeys(SLOTS)
    seen: set[str] = set()
    for child in item:
        name = child.tag.rpartition("}")[2]
        if name not in result:
            continue
        if name in seen:
            raise ValueError("invalid_subtitle")
        seen.add(name)
        result[name] = _SubtitleText().plain_text(child)
    return result
