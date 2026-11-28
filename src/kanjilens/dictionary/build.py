"""Build the offline dictionary database from JMdict XML and JLPT CSV lists.

Sources (downloaded by ``kanjilens setup``; see README for licenses):
* JMdict_e.gz — EDRDG, CC BY-SA 4.0
* JLPT vocab CSVs — open-anki-jlpt-decks (MIT), derived from tanos.co.uk lists
"""

from __future__ import annotations

import csv
import gzip
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import IO, Iterable, Iterator

from ..text.chars import to_hiragana
from .schema import SCHEMA

_COMMON_TAGS = {"news1", "ichi1", "spec1", "spec2", "gai1"}
_NF_RE = re.compile(r"nf(\d\d)")
_LEVEL_TAG_RE = re.compile(r"JLPT_N([1-5])")
_FILE_LEVEL_RE = re.compile(r"n([1-5])", re.IGNORECASE)
_NO_PRIORITY = 99


def _priority(tags: Iterable[str]) -> int:
    """Map JMdict ke_pri/re_pri tags to a sortable rank (1 best, 99 none)."""
    best = _NO_PRIORITY
    for tag in tags:
        nf = _NF_RE.fullmatch(tag)
        if nf:
            best = min(best, int(nf.group(1)))
        elif tag in _COMMON_TAGS:
            best = min(best, 10)
        elif tag in {"news2", "ichi2", "gai2"}:
            best = min(best, 60)
    return best


_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _gloss_lang(gloss: ET.Element) -> str:
    return gloss.get(_XML_LANG) or gloss.get("lang") or "eng"


def _parse_entry(elem: ET.Element) -> tuple[int, int, list[tuple[str, bool, bool]], list[dict]]:
    ent_id = int(elem.findtext("ent_seq", "0"))
    forms: list[tuple[str, bool, bool]] = []
    priorities: list[int] = []
    for tag, text_tag, pri_tag, is_kanji in (("k_ele", "keb", "ke_pri", True), ("r_ele", "reb", "re_pri", False)):
        for form in elem.findall(tag):
            pri = [p.text or "" for p in form.findall(pri_tag)]
            rank = _priority(pri)
            priorities.append(rank)
            forms.append((form.findtext(text_tag, ""), is_kanji, rank < _NO_PRIORITY))

    senses: list[dict] = []
    last_pos: list[str] = []
    for sense in elem.findall("sense"):
        glosses = [g.text or "" for g in sense.findall("gloss") if _gloss_lang(g) == "eng"]
        if not glosses:
            continue
        pos = [p.text or "" for p in sense.findall("pos")] or last_pos  # pos carries over per JMdict spec
        last_pos = pos
        senses.append(
            {
                "pos": pos,
                "glosses": glosses,
                "misc": [m.text or "" for m in sense.findall("misc")],
                "info": [i.text or "" for i in sense.findall("s_inf")],
            }
        )
    return ent_id, min(priorities, default=_NO_PRIORITY), forms, senses


def iter_jmdict(stream: IO[bytes]) -> Iterator[tuple[int, int, list[tuple[str, bool, bool]], list[dict]]]:
    root = None
    for event, elem in ET.iterparse(stream, events=("start", "end")):
        if event == "start":
            if root is None:
                root = elem
            continue
        if elem.tag == "entry":
            parsed = _parse_entry(elem)
            if root is not None:
                root.clear()  # drop finished entries from the tree; keeps memory flat
            if parsed[3]:
                yield parsed


def load_jmdict(conn: sqlite3.Connection, path: Path) -> int:
    opener = gzip.open if path.suffix == ".gz" else open
    count = 0
    with opener(path, "rb") as stream, conn:
        for ent_id, priority, forms, senses in iter_jmdict(stream):
            conn.execute("DELETE FROM forms WHERE entry_id = ?", (ent_id,))
            conn.execute(
                "INSERT OR REPLACE INTO entries(id, priority, senses) VALUES (?, ?, ?)",
                (ent_id, priority, json.dumps(senses, ensure_ascii=False)),
            )
            conn.executemany(
                "INSERT INTO forms(entry_id, text, is_kanji, common) VALUES (?, ?, ?, ?)",
                [(ent_id, text, int(k), int(c)) for text, k, c in forms],
            )
            count += 1
    return count


def _level_from(row: dict[str, str], fallback: int | None) -> int | None:
    match = _LEVEL_TAG_RE.search(row.get("tags", ""))
    return int(match.group(1)) if match else fallback


def load_jlpt(conn: sqlite3.Connection, csv_paths: Iterable[Path]) -> int:
    """Load JLPT CSVs. When a word appears at several levels, keep the easiest."""
    count = 0
    with conn:
        for path in csv_paths:
            name_match = _FILE_LEVEL_RE.search(path.stem)
            file_level = int(name_match.group(1)) if name_match else None
            with open(path, encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    level = _level_from(row, file_level) if file_level is None else file_level
                    expression = (row.get("expression") or "").strip()
                    reading = to_hiragana((row.get("reading") or expression).strip())
                    if not expression or level is None:
                        continue
                    for expr in _split_variants(expression):
                        conn.execute(
                            "INSERT INTO jlpt(expression, reading, level) VALUES (?, ?, ?) "
                            "ON CONFLICT(expression, reading) DO UPDATE SET level = MAX(level, excluded.level)",
                            (expr, reading, level),
                        )
                        count += 1
    return count


def _split_variants(expression: str) -> list[str]:
    """'会う; 逢う' or '一昨日・おととい' -> separate expressions."""
    parts = re.split(r"[;；、・/／]", expression)
    return [p.strip() for p in parts if p.strip()]


class DatabaseInUse(RuntimeError):
    pass


def _ensure_replaceable(db_path: Path) -> None:
    """Fail fast (before a minute of work) if Windows won't let us replace the file."""
    if not db_path.exists():
        return
    probe = db_path.with_suffix(".probe")
    try:
        db_path.replace(probe)
    except PermissionError as exc:
        raise DatabaseInUse(f"{db_path} is in use — close KanjiLens and run setup again") from exc
    probe.replace(db_path)


def build(db_path: Path, jmdict_path: Path | None, jlpt_csvs: list[Path]) -> dict[str, int]:
    _ensure_replaceable(db_path)
    tmp = db_path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(str(tmp))
    try:
        conn.executescript(SCHEMA)
        stats = {"entries": 0, "jlpt": 0}
        if jmdict_path is not None:
            stats["entries"] = load_jmdict(conn, jmdict_path)
        stats["jlpt"] = load_jlpt(conn, jlpt_csvs)
        with conn:
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema', '1')")
    finally:
        conn.close()
    tmp.replace(db_path)
    return stats
