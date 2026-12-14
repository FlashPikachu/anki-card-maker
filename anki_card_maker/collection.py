from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
import re

from .draft import UserError, card_number, html_value
from .runtime import pronunciation

NOTE_TYPE = "例句制卡"
PAPER_NOTE_TYPE = "例句制卡 · 纸质书页"
NOTE_TYPES = (NOTE_TYPE, PAPER_NOTE_TYPE)
PAPER_STYLESHEET = "anki-common-editorial-paper.css"
FIELDS = ("CardNumber", "Example", "Target", "Word", "PartOfSpeech", "Meaning",
          "Translation", "WordAudio", "ExampleAudio", "ExampleKey")
IPA_FIELD = "IPA"
ORIGIN_FIELD = "Origin"
HEADWORD = '<div class="word">{{Word}}</div>'
IPA_BLOCK = '{{#IPA}}<div class="ipa">{{IPA}}</div>{{/IPA}}'
ORIGIN_BLOCK = '{{#Origin}}<div class="origin"><div class="origin-label">单词来源</div><div class="origin-text">{{Origin}}</div></div>{{/Origin}}'
AUDIO_FIELDS = {"word": "WordAudio", "example": "ExampleAudio"}
FRONT = """<div class="example">{{Example}}</div>
{{#ExampleAudio}}<div class="audio">例句 {{ExampleAudio}}</div>{{/ExampleAudio}}"""
BACK = "\n".join((
    FRONT, '<hr id="answer">', HEADWORD, IPA_BLOCK,
    '<div class="pos">{{PartOfSpeech}}</div>',
    '{{#WordAudio}}<div class="audio">词头 {{WordAudio}}</div>{{/WordAudio}}',
    '<div class="meaning">{{Meaning}}</div>',
    '<div class="translation">{{Translation}}</div>',
    ORIGIN_BLOCK,
))
ORIGIN_STYLE = """.origin { margin-top: .85em; padding-top: .65em; border-top: 1px solid rgba(127, 127, 127, .25); font-size: .88em; }
.origin-label { font-size: .82em; font-weight: 600; opacity: .72; margin-bottom: .25em; }
"""
STYLE = """
.card { font: 20px/1.55 sans-serif; text-align: left; margin: 1.25em; }
.example { font-size: 1.14em; }
.vocab-target { font-weight: 750; text-decoration: underline; text-underline-offset: .2em; }
.word { font-size: 1.45em; font-weight: 700; }
.pos, .audio { font-size: .82em; }
.meaning { margin-top: .8em; font-weight: 650; }
.translation { margin-top: .5em; }
""" + ORIGIN_STYLE

PAPER_EXAMPLE = """<div class="example">{{Example}}</div>
{{#ExampleAudio}}
<div class="audio-row"><span class="audio-pill"><span class="audio-label">例句</span>{{ExampleAudio}}</span></div>
{{/ExampleAudio}}"""
PAPER_IPA = '{{#IPA}}<div class="phonetic">{{IPA}}</div>{{/IPA}}'
PAPER_ORIGIN = """{{#Origin}}
<section class="origin">
  <div class="origin-label">单词来源</div>
  <div class="origin-text">{{Origin}}</div>
</section>
{{/Origin}}"""
PAPER_ANSWER = """<hr id="answer" class="paper-divider">
<div class="word-header">
  <div class="word-heading">
    <div class="word-main">
      <span class="word">{{Word}}</span>
      {{#PartOfSpeech}}<span class="pos">{{PartOfSpeech}}</span>{{/PartOfSpeech}}
    </div>
    """ + PAPER_IPA + """
  </div>
  {{#WordAudio}}<div class="word-audio">{{WordAudio}}</div>{{/WordAudio}}
</div>
<div class="meaning">{{Meaning}}</div>
<div class="translation">{{Translation}}</div>
""" + PAPER_ORIGIN


def paper_template(body):
    return f'<main class="paper-shell"><article class="paper-card">\n{body}\n</article></main>'


def paper_stylesheet():
    bundled = Path(__file__).with_name(PAPER_STYLESHEET)
    stylesheet = bundled if bundled.is_file() else bundled.parent.parent / PAPER_STYLESHEET
    return stylesheet.read_text(encoding="utf-8")


def managed(note):
    return note.note_type()["name"] in NOTE_TYPES and all(field in note for field in FIELDS)


def note_type(col, name=NOTE_TYPE):
    use_paper = name == PAPER_NOTE_TYPE
    model = col.models.by_name(name)
    if model:
        field_names = {field["name"] for field in model["flds"]}
        if not set(FIELDS).issubset(field_names):
            raise UserError("已有同名笔记类型，但字段不匹配。请先为现有类型改名。")
        if IPA_FIELD in field_names and ORIGIN_FIELD in field_names:
            return model
        # Append new fields so all existing ordinals, card IDs and sort settings are preserved.
        model = deepcopy(model)
        template = next((t for t in model["tmpls"] if t["name"] == "语境识词"), model["tmpls"][0])
        if IPA_FIELD not in field_names:
            col.models.add_field(model, col.models.new_field(IPA_FIELD))
            back = template["afmt"]
            ipa_block = PAPER_IPA if use_paper else IPA_BLOCK
            if HEADWORD in back:
                template["afmt"] = back.replace(HEADWORD, HEADWORD + "\n" + ipa_block, 1)
            else:
                template["afmt"] = back + "\n" + ipa_block
        if ORIGIN_FIELD not in field_names:
            col.models.add_field(model, col.models.new_field(ORIGIN_FIELD))
            back = template["afmt"]
            if use_paper:
                if "</article>" in back:
                    template["afmt"] = back.replace("</article>", PAPER_ORIGIN + "\n</article>", 1)
                else:
                    template["afmt"] = back + "\n" + PAPER_ORIGIN
                model["css"] = paper_stylesheet()
            else:
                template["afmt"] = back + "\n" + ORIGIN_BLOCK
                if ".origin" not in model.get("css", ""):
                    model["css"] = model.get("css", "").rstrip() + "\n" + ORIGIN_STYLE
        col.models.update_dict(model)
        return col.models.get(model["id"])
    model = col.models.new(name)
    for field in (*FIELDS, IPA_FIELD, ORIGIN_FIELD):
        col.models.add_field(model, col.models.new_field(field))
    template = col.models.new_template("语境识词")
    if use_paper:
        template.update(qfmt=paper_template(PAPER_EXAMPLE), afmt=paper_template(PAPER_EXAMPLE + "\n" + PAPER_ANSWER))
    else:
        template.update(qfmt=FRONT, afmt=BACK)
    col.models.add_template(model, template)
    model["css"] = paper_stylesheet() if use_paper else STYLE
    col.models.add(model)
    return model


def find_managed_notes(col, field, value):
    models = " or ".join(f'note:"{name}"' for name in NOTE_TYPES)
    return col.find_notes(f"({models}) {field}:{value}")


def duplicates(col, example):
    return list(find_managed_notes(col, "ExampleKey", example.key))


def note_type_for_deck(col, deck_id):
    if not col.decks.card_count(deck_id, include_subdecks=False):
        return PAPER_NOTE_TYPE
    paper = col.models.by_name(PAPER_NOTE_TYPE)
    if paper and col.db.scalar(
        """SELECT 1 FROM cards AS c JOIN notes AS n ON n.id = c.nid
        WHERE (c.did = ? OR c.odid = ?) AND n.mid = ? LIMIT 1""",
        deck_id, deck_id, paper["id"],
    ):
        return PAPER_NOTE_TYPE
    return NOTE_TYPE


def duplicate_labels(col, note_ids):
    names = []
    for nid in note_ids:
        for cid in col.card_ids_of_note(nid):
            card = col.get_card(cid)
            name = col.decks.name(card.current_deck_id())
            if name not in names:
                names.append(name)
    return names


def source_text(html):
    text = []

    class Parser(HTMLParser):
        def handle_data(self, data):
            text.append(data)

        def handle_starttag(self, tag, attrs):
            if tag == "br" or tag in {"div", "p"} and text:
                text.append("\n")

    parser = Parser()
    parser.feed(html)
    parser.close()
    return "".join(text)


def _write_audio(col, note, audio, write):
    new_files = []
    try:
        for key, data in audio.items():
            if not data:
                continue
            safe_number = re.sub(r"[^a-zA-Z0-9-]+", "-", note["CardNumber"])[:90]
            name = f"vocab-{safe_number}-{key}.mp3"
            existed = col.media.have(name)
            actual = col.media.write_data(name, data)
            if not existed and actual == name:
                new_files.append(actual)
            note[AUDIO_FIELDS[key]] = f"[sound:{actual}]"
        return write()
    except Exception:
        if new_files:
            try:
                col.media.trash_files(new_files)
            except Exception:
                # Anki's Check Media can recover leftover unreferenced files.
                pass
        raise


def add_card(col, deck_id, example, vocab, audio):
    vocab.validate()
    deck = col.decks.get(deck_id, default=False)
    if not deck or deck["dyn"]:
        raise UserError("目标牌组已不可用，请重新选择普通牌组。")
    model = note_type(col, note_type_for_deck(col, deck_id))
    number = card_number(vocab.word)
    while find_managed_notes(col, "CardNumber", number):
        number = card_number(vocab.word)
    note = col.new_note(model)
    values = {
        "CardNumber": number, "Example": example.html, "Target": html_value(example.target),
        "Word": html_value(vocab.word), "PartOfSpeech": html_value(vocab.part_of_speech),
        "Meaning": html_value(vocab.meaning), "Translation": html_value(vocab.translation),
        "ExampleKey": example.key, IPA_FIELD: html_value(vocab.ipa),
        ORIGIN_FIELD: html_value(vocab.origin),
    }
    for key, value in values.items():
        note[key] = value
    return _write_audio(col, note, audio, lambda: col.add_note(note, deck_id))


def audio_to_repair(note):
    if not managed(note):
        raise UserError("请选择一张由「例句制卡」创建的卡片。")
    word = source_text(note["Word"])
    pos = source_text(note["PartOfSpeech"])
    missing = {}
    if not note["WordAudio"] and word.strip():
        missing["word"] = (word, pos)
    if not note["ExampleAudio"]:
        example = example_audio_source(note["Example"], pos)
        if example[2].strip():
            missing["example"] = example
    return missing


def example_audio_source(markup, part_of_speech):
    return spoken_example(markup, part_of_speech), None, source_text(markup)


def spoken_example(markup, part_of_speech):
    highlight = re.search(r'<strong class="vocab-target">(.*?)</strong>', markup, flags=re.S)
    if not highlight:
        return source_text(markup)
    target = source_text(highlight[1])
    return (
        source_text(markup[:highlight.start()])
        + pronunciation(target, part_of_speech, in_example=True)
        + source_text(markup[highlight.end():])
    )


def repair_audio(col, nid, sources, audio):
    note = col.get_note(nid)
    current = audio_to_repair(note)
    audio = {key: data for key, data in audio.items() if sources[key] == current.get(key)}
    if not audio:
        raise UserError("卡片已修改，或音频已补齐，请重新检查。")
    return _write_audio(col, note, audio, lambda: col.update_note(note))
