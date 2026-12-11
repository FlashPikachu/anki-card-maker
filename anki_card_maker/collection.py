from copy import deepcopy
from html.parser import HTMLParser
import re

from .draft import UserError, card_number, html_value
from .runtime import pronunciation

NOTE_TYPE = "例句制卡"
FIELDS = ("CardNumber", "Example", "Target", "Word", "PartOfSpeech", "Meaning",
          "Translation", "WordAudio", "ExampleAudio", "ExampleKey")
IPA_FIELD = "IPA"
HEADWORD = '<div class="word">{{Word}}</div>'
IPA_BLOCK = '{{#IPA}}<div class="ipa">{{IPA}}</div>{{/IPA}}'
AUDIO_FIELDS = {"word": "WordAudio", "example": "ExampleAudio"}
FRONT = """<div class="example">{{Example}}</div>
{{#ExampleAudio}}<div class="audio">例句 {{ExampleAudio}}</div>{{/ExampleAudio}}"""
BACK = "\n".join((
    FRONT, '<hr id="answer">', HEADWORD, IPA_BLOCK,
    '<div class="pos">{{PartOfSpeech}}</div>',
    '{{#WordAudio}}<div class="audio">词头 {{WordAudio}}</div>{{/WordAudio}}',
    '<div class="meaning">{{Meaning}}</div>',
    '<div class="translation">{{Translation}}</div>',
))
STYLE = """
.card { font: 20px/1.55 sans-serif; text-align: left; margin: 1.25em; }
.example { font-size: 1.14em; }
.vocab-target { font-weight: 750; text-decoration: underline; text-underline-offset: .2em; }
.word { font-size: 1.45em; font-weight: 700; }
.pos, .audio { font-size: .82em; }
.meaning { margin-top: .8em; font-weight: 650; }
.translation { margin-top: .5em; }
"""


def managed(note):
    return note.note_type()["name"] == NOTE_TYPE and all(field in note for field in FIELDS)


def note_type(col):
    model = col.models.by_name(NOTE_TYPE)
    if model:
        field_names = {field["name"] for field in model["flds"]}
        if not set(FIELDS).issubset(field_names):
            raise UserError("已有同名笔记类型，但字段不匹配。请先为现有类型改名。")
        if IPA_FIELD in field_names:
            return model
        # Append the field so all existing ordinals, card IDs and sort settings are preserved.
        model = deepcopy(model)
        col.models.add_field(model, col.models.new_field(IPA_FIELD))
        template = next((t for t in model["tmpls"] if t["name"] == "语境识词"), model["tmpls"][0])
        back = template["afmt"]
        if HEADWORD in back:
            template["afmt"] = back.replace(HEADWORD, HEADWORD + "\n" + IPA_BLOCK, 1)
        else:
            template["afmt"] = back + "\n" + IPA_BLOCK
        col.models.update_dict(model)
        return col.models.get(model["id"])
    model = col.models.new(NOTE_TYPE)
    for field in (*FIELDS, IPA_FIELD):
        col.models.add_field(model, col.models.new_field(field))
    template = col.models.new_template("语境识词")
    template.update(qfmt=FRONT, afmt=BACK)
    col.models.add_template(model, template)
    model["css"] = STYLE
    col.models.add(model)
    return model


def duplicates(col, example):
    return list(col.find_notes(f'note:"{NOTE_TYPE}" ExampleKey:{example.key}')) if col.models.by_name(NOTE_TYPE) else []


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
    model = note_type(col)
    number = card_number(vocab.word)
    while col.find_notes(f'note:"{NOTE_TYPE}" CardNumber:{number}'):
        number = card_number(vocab.word)
    note = col.new_note(model)
    values = {
        "CardNumber": number, "Example": example.html, "Target": html_value(example.target),
        "Word": html_value(vocab.word), "PartOfSpeech": html_value(vocab.part_of_speech),
        "Meaning": html_value(vocab.meaning), "Translation": html_value(vocab.translation),
        "ExampleKey": example.key, IPA_FIELD: html_value(vocab.ipa),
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
