"""HTML for the dictionary panel (pure functions, no widgets — easy to test)."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from ..dictionary.lookup import Entry
from ..reader import SentenceAnalysis, WordDetail
from ..text.chars import has_kanji, kanji_in, to_hiragana
from ..text.grammar_notes import GrammarNote
from . import theme

MAX_SENSES = 8
LEVEL_ORDER = ["N5", "N4", "N3", "N2", "N1", "?"]


def _badge(level: int | None) -> str:
    color = theme.JLPT_COLORS.get(level, theme.UNLEVELED) if level else theme.UNLEVELED
    label = f"JLPT N{level}" if level else "not in JLPT lists"
    return f'<span style="color:{color}; font-weight:600;">● {label}</span>'


KNOWN_MARK = f'&nbsp;&nbsp;<span style="color:{theme.PAPER_DIM};">✓ known</span>'


def _reading(word) -> str:
    """Of the word as found, when it has kanji to read."""
    return to_hiragana(word.reading) if has_kanji(word.surface) else ""


def _dictionary_form(detail: WordDetail) -> str:
    """The form the dictionary has it in, when not the one found (聞いてみて: 聞く), with its reading."""
    word = detail.word
    entry = detail.entries[0] if detail.entries else None
    # The entry's kanji form only when it is how the word is written: not 彼処 for あそこ, 有難う for ありがとう.
    form = entry.headword if entry is not None and not entry.usually_kana and has_kanji(word.surface) else word.lemma
    if word.is_particle or form == word.surface:
        return ""
    reading = word.lemma_reading if form == word.lemma and word.lemma_reading != form else ""
    return f"{form}（{reading}）" if reading else form


def _game_reading(detail: WordDetail) -> str:
    """Said when the reading is the game's furigana: and how the dictionary reads it instead, if otherwise."""
    word = detail.word
    if not word.from_game:
        return ""
    game = to_hiragana(word.lemma_reading)
    other = next((r for e in detail.entries for r in map(to_hiragana, e.readings) if r != game), None)
    return f"as the game reads it (dictionary: {other})" if other else "as the game reads it"


def _badges(detail: WordDetail, known_word: bool, known_mark: str) -> str:
    if detail.word.is_particle:
        return f'<span style="color:{theme.PAPER_DIM}; font-weight:600;">particle</span>'
    return _badge(detail.jlpt) + (known_mark if known_word else "")


def word_html(detail: WordDetail, known_word: bool, known_kanji: set[str]) -> str:
    word = detail.word
    parts = [
        f'<div style="font-size:26pt; color:{theme.PAPER};">{escape(word.surface)}</div>',
        f'<div style="font-size:16pt; color:{theme.RUBY};">{escape(_reading(word))}</div>',
        f'<p>{_badges(detail, known_word, KNOWN_MARK)}</p>',
    ]
    if note := _game_reading(detail):
        parts.insert(2, f'<div style="color:{theme.PAPER_DIM}; font-size:11pt;">{escape(note)}</div>')
    if form := _dictionary_form(detail):
        parts.append(f'<p style="color:{theme.PAPER_DIM}; font-size:14pt;">dictionary form: {escape(form)}</p>')
    if detail.grammar:
        notes = "".join(f"<li>{escape(n)}</li>" for n in detail.grammar)
        parts.append(f'<p style="color:{theme.PAPER_DIM}; margin-bottom:0;">GRAMMAR</p><ul style="margin-top:2px;">{notes}</ul>')

    parts.append(_name(detail))
    if not detail.entries and not detail.name and not detail.word.is_particle:
        parts.append(f'<p style="color:{theme.PAPER_DIM};">No dictionary entry found.</p>')
    for entry in detail.entries[:3]:
        other_forms = [f for f in (*entry.kanji, *entry.readings) if f not in (word.lemma, word.lemma_reading)]
        header = escape(entry.headword) + ("" if not other_forms else f' <span style="color:{theme.PAPER_DIM};">· {escape("、".join(other_forms[:4]))}</span>')
        senses = []
        for sense in entry.senses[:MAX_SENSES]:
            pos = f'<span style="color:{theme.PAPER_DIM}; font-size:9pt;">{escape("; ".join(sense.pos))}</span><br>' if sense.pos else ""
            extra = "; ".join((*sense.misc, *sense.info))
            extra_html = f' <i style="color:{theme.PAPER_DIM};">({escape(extra)})</i>' if extra else ""
            senses.append(f"<li>{pos}{escape('; '.join(sense.glosses))}{extra_html}</li>")
        parts.append(
            f'<hr style="border:0; background:{theme.INK_LINE};"><p style="font-size:16pt; margin-bottom:2px;">{header}</p>'
            f'<ol style="margin-top:2px;">{"".join(senses)}</ol>'
        )

    kanji = kanji_in(word.surface)
    if kanji:
        chips = " ".join(
            f'<span style="color:{theme.PAPER_DIM if k in known_kanji else theme.PAPER}; font-size:22pt;">{escape(k)}</span>'
            for k in kanji
        )
        parts.append(f'<p style="color:{theme.PAPER_DIM};">KANJI&nbsp;&nbsp;{chips}</p>')
    return "".join(parts)


SHORT_GLOSSES = 3


def _name(detail: WordDetail) -> str:
    """A name is not what the same sound means as a word (あゆみ isn't "walking")."""
    if not detail.name:
        return ""
    meaning = f'<p style="color:{theme.PAPER_DIM}; margin:8px 0 0 0;">As an ordinary word:</p>' if detail.entries else ""
    return (f'<p style="font-size:14pt; color:{theme.PAPER}; margin:8px 0 0 0;">{escape(detail.name)} '
            f'<span style="font-size:10pt; color:{theme.PAPER_DIM};">{escape(detail.name_kind)}</span></p>{meaning}')


def _breakdown(details: list[WordDetail]) -> str:
    """Word-by-word table: the sentence-level dictionary."""
    rows = []
    for detail in details:
        word = detail.word
        color = theme.JLPT_COLORS.get(detail.jlpt, theme.UNLEVELED) if detail.jlpt else theme.UNLEVELED
        level = f"N{detail.jlpt}" if detail.jlpt else "–"
        gloss = "; ".join(detail.entries[0].senses[0].glosses[:SHORT_GLOSSES]) if detail.entries else "—"
        if detail.name:
            gloss = f"{detail.name} ({detail.name_kind})"
        head = escape(word.surface)
        if word.surface != word.lemma:
            head += f'<br><span style="color:{theme.PAPER_DIM}; font-size:14pt;">← {escape(word.lemma)}</span>'
        grammar = (
            f'<br><span style="color:{theme.RUBY}; font-size:9pt;">{escape(", ".join(detail.grammar))}</span>'
            if detail.grammar
            else ""
        )
        rows.append(
            f'<tr><td style="padding:4px 8px 4px 0; font-size:17pt; vertical-align:top;">{head}</td>'
            f'<td style="padding:4px 8px 4px 0; color:{color}; vertical-align:top;">{level}</td>'
            f'<td style="padding:4px 0; vertical-align:top;"><span style="color:{theme.RUBY}; font-size:13pt;">{escape(word.lemma_reading)}</span>'
            f"<br>{escape(gloss)}{grammar}</td></tr>"
        )
    return f'<p style="color:{theme.PAPER_DIM};">WORD BY WORD</p><table width="100%">{"".join(rows)}</table>'


def grammar_html(text: str, notes: Sequence[GrammarNote]) -> str:
    rows = []
    for n in sorted(notes, key=lambda note: note.start):  # in the order of the text
        part = text[n.start:n.end]
        label = "" if n.label.strip("〜") == part else f' <span style="color:{theme.PAPER_DIM};">{escape(n.label)}</span>'
        rows.append(f'<p style="margin:2px 0;"><span style="color:{theme.RUBY};">{escape(part)}</span>{label}'
                    f' — {escape(n.note)}</p>')
    return "".join(rows)


def sentence_html(analysis: SentenceAnalysis, details: list[WordDetail] | None = None, note: str = "",
                  grammar: Sequence[GrammarNote] = ()) -> str:
    """``note`` stands where the translation will be."""
    total = sum(analysis.jlpt_counts.values())
    rows = []
    for label in LEVEL_ORDER:
        count = analysis.jlpt_counts.get(label, 0)
        if not count:
            continue
        level = int(label[1]) if label != "?" else None
        color = theme.JLPT_COLORS.get(level, theme.UNLEVELED) if level else theme.UNLEVELED
        pct = round(100 * count / total) if total else 0
        rows.append(
            f'<tr><td style="color:{color}; padding-right:8px;">{label}</td>'
            f'<td style="padding-right:8px;">{count}</td><td style="color:{theme.PAPER_DIM};">{pct}%</td></tr>'
        )
    parts = []
    if analysis.translation or note:
        text = (f'<p style="font-size:15pt; color:{theme.PAPER};">{escape(analysis.translation)}</p>' if analysis.translation
                else f'<p style="color:{theme.PAPER_DIM};">{escape(note)}</p>')
        parts.append(f'<p style="color:{theme.PAPER_DIM}; margin-bottom:0;">TRANSLATION (machine, approximate)</p>{text}')
    if grammar:
        parts.append(f'<p style="color:{theme.PAPER_DIM}; margin-bottom:0;">GRAMMAR</p>{grammar_html(analysis.text, grammar)}')
    if details:
        parts.append(_breakdown(details))
    parts.append(f'<p style="color:{theme.PAPER_DIM};">SENTENCE LEVEL</p><table>{"".join(rows)}</table>')
    return "".join(parts)


HOVER_SENSES = 3

# JMdict part-of-speech descriptions are long; the hover card needs a glance.
_POS_SHORT = [
    ("noun or participle which takes the aux. verb suru", "suru verb"),
    ("noun (common)", "noun"),
    ("adverb taking the 'to' particle", "to-adverb"),
    ("adjectival nouns or quasi-adjectives", "na-adjective"),
    ("adjective (keiyoushi)", "i-adjective"),
    ("Ichidan verb", "ichidan verb"),
    ("Godan verb", "godan verb"),
    ("transitive verb", "transitive"),
    ("intransitive verb", "intransitive"),
    ("nouns which may take the genitive case particle 'no'", "no-adjective"),
    ("expressions (phrases, clauses, etc.)", "expression"),
    ("pre-noun adjectival", "pre-noun"),
    ("suffix", "suffix"),
    ("prefix", "prefix"),
    ("adverb (fukushi)", "adverb"),
    ("pronoun", "pronoun"),
    ("conjunction", "conjunction"),
    ("interjection", "interjection"),
    ("counter", "counter"),
]


def short_pos(pos: tuple[str, ...], limit: int = 3) -> list[str]:
    out: list[str] = []
    for full in pos:
        label = next((short for prefix, short in _POS_SHORT if full.startswith(prefix)), full.split(" (")[0])
        if label not in out:
            out.append(label)
    return out[:limit]


def _senses(entry: Entry) -> str:
    items = "".join(
        f'<li><span style="color:{theme.PAPER_DIM}; font-size:8.5pt;">{escape(" · ".join(short_pos(s.pos)))}</span>'
        f'{"<br>" if s.pos else ""}<span style="font-size:11.5pt;">{escape("; ".join(s.glosses[:4]))}</span></li>'
        for s in entry.senses[:HOVER_SENSES]
    )
    return f'<ol style="margin:8px 0 0 -18px;">{items}</ol>'


def entry_html(lemma: str, entries: Sequence[Entry]) -> str:
    """A word without the sentence it comes from."""
    reading = entries[0].readings[0] if entries and entries[0].readings else ""
    head = (f'<span style="font-size:26pt;">{escape(lemma)}</span>&nbsp;&nbsp;'
            f'<span style="font-size:15pt; color:{theme.RUBY};">{escape(reading)}</span>')
    return head + (_senses(entries[0]) if entries else f'<p style="color:{theme.PAPER_DIM};">No dictionary entry found.</p>')


def hover_html(detail: WordDetail, known_word: bool) -> str:
    """Compact card header + definitions for the hover popup."""
    word = detail.word
    known = f'&nbsp;&nbsp;<span style="color:{theme.JLPT_COLORS[5]}; font-weight:600;">✓ KNOWN</span>'
    parts = [
        f'<span style="font-size:26pt;">{escape(word.surface)}</span>&nbsp;&nbsp;'
        f'<span style="font-size:15pt; color:{theme.RUBY};">{escape(_reading(word))}</span>',
        f'<div style="margin-top:2px;">{_badges(detail, known_word, known)}</div>',
    ]
    form, note = _dictionary_form(detail), _game_reading(detail)
    if form or detail.grammar or note:
        bits = [escape(note)] if note else []
        if form:
            bits.append(f"dictionary form: {escape(form)}")
        if detail.grammar:
            bits.append(f'<span style="color:{theme.RUBY};">{escape(" · ".join(detail.grammar))}</span>')
        parts.append(f'<div style="color:{theme.PAPER_DIM}; margin-top:4px;">{"<br>".join(bits)}</div>')
    parts.append(_name(detail))
    if detail.entries:
        parts.append(_senses(detail.entries[0]))
    elif not detail.name and not word.is_particle:
        parts.append(f'<p style="color:{theme.PAPER_DIM};">No dictionary entry found.</p>')
    return "".join(parts)
