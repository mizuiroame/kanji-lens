"""SQLite schema shared by the builder and the lookup side."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,           -- JMdict ent_seq
    priority INTEGER NOT NULL,        -- lower = more common
    senses TEXT NOT NULL              -- JSON list of {pos, glosses, misc, info}
);
CREATE TABLE IF NOT EXISTS forms (
    entry_id INTEGER NOT NULL REFERENCES entries(id),
    text TEXT NOT NULL,
    is_kanji INTEGER NOT NULL,        -- 1 = kanji form (keb), 0 = reading (reb)
    common INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS forms_text ON forms(text);
CREATE INDEX IF NOT EXISTS forms_entry ON forms(entry_id);

CREATE TABLE IF NOT EXISTS jlpt (
    expression TEXT NOT NULL,
    reading TEXT NOT NULL,
    level INTEGER NOT NULL,           -- 5 (easiest) .. 1 (hardest)
    PRIMARY KEY (expression, reading)
);
CREATE INDEX IF NOT EXISTS jlpt_reading ON jlpt(reading);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
