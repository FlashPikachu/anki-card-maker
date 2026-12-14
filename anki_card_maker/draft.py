from dataclasses import dataclass
from hashlib import sha256
from html import escape
import json
import re
import unicodedata
from uuid import uuid4


class UserError(Exception):
    """An error that can be displayed in the add-on without exposing credentials."""


@dataclass(frozen=True)
class Example:
    text: str
    start: int
    end: int

    @classmethod
    def from_qt_selection(cls, text, start, end):
        # Qt cursor offsets count UTF-16 units, whereas Python counts code points.
        encoded = text.encode("utf-16-le")
        start, end = (len(encoded[:2 * i].decode("utf-16-le")) for i in (start, end))
        selected = text[start:end]
        start += len(selected) - len(selected.lstrip())
        end -= len(selected) - len(selected.rstrip())
        if end <= start or not re.search(r"[A-Za-z]", selected):
            raise UserError("请在例句中选中一个英文单词或连续短语。")
        if len(text) > 2000:
            raise UserError("例句最多可输入 2,000 个字符。")
        return cls(text, start, end)

    @property
    def target(self):
        return self.text[self.start:self.end]

    @property
    def parts(self):
        return self.text[:self.start], self.target, self.text[self.end:]

    @property
    def html(self):
        before, target, after = (escape(s).replace("\n", "<br>") for s in self.parts)
        return f'{before}<strong class="vocab-target">{target}</strong>{after}'

    @property
    def key(self):
        # Include the surrounding context so two occurrences in one sentence differ.
        parts = [unicodedata.normalize("NFC", " ".join(s.split())) for s in self.parts]
        return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Vocabulary:
    word: str
    part_of_speech: str
    meaning: str
    translation: str
    ipa: str = ""
    origin: str = ""

    def validate(self):
        for value in (self.word, self.part_of_speech, self.meaning, self.translation):
            if not isinstance(value, str) or not value.strip() or len(value) > 2000:
                raise UserError("词头、词性、释义和译文都必须填写，且每项最多 2,000 字符。")
        if not re.search(r"[A-Za-z]", self.word):
            raise UserError("词头需要包含英文单词。")
        if not isinstance(self.ipa, str) or len(self.ipa) > 256:
            raise UserError("音标必须是最多 256 字符的文本。")
        if not isinstance(self.origin, str) or len(self.origin) > 2000:
            raise UserError("单词来源必须是最多 2,000 字符的文本。")
        return self


def card_number(word):
    ascii_word = unicodedata.normalize("NFKD", word.casefold()).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_word).strip("-")
    return f"{slug[:80].rstrip('-')}-{uuid4().hex[:8]}"


def html_value(value):
    return escape(value).replace("\n", "<br>")
