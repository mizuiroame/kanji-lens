"""HTML for the dictionary panel (pure functions, no widgets — easy to test)."""

from __future__ import annotations

from html import escape

from ..reader import SentenceAnalysis, WordDetail
from ..text.chars import kanji_in
from . import theme

MAX_SENSES = 8
LEVEL_ORDER = ["N5", "N4", "N3", "N2", "N1", "?"]


def _badge(level: int | None) -> str:
    color = theme.JLPT_COLORS.get(level, theme.UNLEVELED) if level else theme.UNLEVELED
    label = f"JLPT N{level}" if level else "not in JLPT lists"
    return f'<span style="color:{color}; font-weight:600;">● {label}</span>'


def word_html(detail: WordDetail, known_word: bool, known_kanji: set[str]) -> str:
    word = detail.word
    parts = [
        f'<div style="font-size:26pt; color:{theme.PAPER};">{escape(word.lemma)}</div>',
        f'<div style="font-size:13pt; color:{theme.RUBY};">{escape(word.lemma_reading)}</div>',
        f'<p>{_badge(detail.jlpt)}'
        + (f'&nbsp;&nbsp;<span style="color:{theme.PAPER_DIM};">✓ known</span>' if known_word else "")
        + "</p>",
    ]
    if word.surface != word.lemma:
        parts.append(f'<p style="color:{theme.PAPER_DIM};">as written: {escape(word.surface)} ({escape(word.reading)})</p>')
    if detail.grammar:
        notes = "".join(f"<li>{escape(n)}</li>" for n in detail.grammar)
        parts.append(f'<p style="color:{theme.PAPER_DIM}; margin-bottom:0;">GRAMMAR</p><ul style="margin-top:2px;">{notes}</ul>')

    if not detail.entries:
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
            f'<hr style="border:0; background:{theme.INK_LINE};"><p style="font-size:12pt; margin-bottom:2px;">{header}</p>'
            f'<ol style="margin-top:2px;">{"".join(senses)}</ol>'
        )

    kanji = kanji_in(word.surface)
    if kanji:
        chips = " ".join(
            f'<span style="color:{theme.PAPER_DIM if k in known_kanji else theme.PAPER}; font-size:15pt;">{escape(k)}</span>'
            for k in kanji
        )
        parts.append(f'<p style="color:{theme.PAPER_DIM};">KANJI&nbsp;&nbsp;{chips}</p>')
    return "".join(parts)


SHORT_GLOSSES = 3


def _breakdown(details: list[WordDetail]) -> str:
    """Word-by-word table: the sentence-level dictionary."""
    rows = []
    for detail in details:
        word = detail.word
        color = theme.JLPT_COLORS.get(detail.jlpt, theme.UNLEVELED) if detail.jlpt else theme.UNLEVELED
        level = f"N{detail.jlpt}" if detail.jlpt else "–"
        gloss = "; ".join(detail.entries[0].senses[0].glosses[:SHORT_GLOSSES]) if detail.entries else "—"
        head = escape(word.surface)
        if word.surface != word.lemma:
            head += f'<br><span style="color:{theme.PAPER_DIM}; font-size:9pt;">← {escape(word.lemma)}</span>'
        grammar = (
            f'<br><span style="color:{theme.RUBY}; font-size:9pt;">{escape(", ".join(detail.grammar))}</span>'
            if detail.grammar
            else ""
        )
        rows.append(
            f'<tr><td style="padding:4px 8px 4px 0; font-size:13pt; vertical-align:top;">{head}</td>'
            f'<td style="padding:4px 8px 4px 0; color:{color}; vertical-align:top;">{level}</td>'
            f'<td style="padding:4px 0; vertical-align:top;"><span style="color:{theme.RUBY};">{escape(word.lemma_reading)}</span>'
            f"<br>{escape(gloss)}{grammar}</td></tr>"
        )
    return f'<p style="color:{theme.PAPER_DIM};">WORD BY WORD</p><table width="100%">{"".join(rows)}</table>'


def sentence_html(analysis: SentenceAnalysis, details: list[WordDetail] | None = None) -> str:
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
    if analysis.translation:
        parts.append(f'<p style="color:{theme.PAPER_DIM};">TRANSLATION (machine, offline — approximate)</p><p style="font-size:12pt;">{escape(analysis.translation)}</p>')
    if details:
        parts.append(_breakdown(details))
    parts.append(f'<p style="color:{theme.PAPER_DIM};">SENTENCE LEVEL</p><table>{"".join(rows)}</table>')
    return "".join(parts)
