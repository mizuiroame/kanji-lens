"""A report of a bad reading or translation, made into a GitHub issue to fill in."""

from urllib.parse import parse_qs, urlsplit

from PIL import Image

from kanjilens import report
from kanjilens.report import PROBLEMS, Report

REPORT = Report(problem="read", expected="ゼルダさま", text="おやおやこれはゼルクさま", translation="Oh my, it's Lady Zelk.",
                word="ゼルク", boxes=((124, 109, 785, 201),), picture_size=(1625, 941), game="mGBA - Minish Cap",
                devices="Reading: NVIDIA GeForce RTX 5050 Laptop GPU · Translating: CPU")


def test_the_issue_says_what_was_read_and_what_it_should_be():
    body = report.body(REPORT, version="0.11.0", system="Windows-11", picture=True)
    for part in ("ゼルダさま", "おやおやこれはゼルクさま", "Lady Zelk", "ゼルク", "124, 109, 785, 201", "1625 × 941",
                 "mGBA - Minish Cap", "RTX 5050", "0.11.0", "Windows-11", PROBLEMS["read"], "Ctrl+V"):
        assert part in body
    assert "Ctrl+V" not in report.body(REPORT, version="0.11.0", system="Windows-11", picture=False)


def test_the_title_names_the_problem_and_the_line():
    assert report.title(REPORT) == "Read wrong: おやおやこれはゼルクさま"
    assert len(report.title(REPORT._replace(text="あ" * 200))) < 80


def test_the_link_opens_a_new_issue_filled_in():
    url = report.issue_url(REPORT, version="0.11.0", system="Windows-11", picture=True)
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "github.com", "/mizuiroame/kanji-lens/issues/new")
    query = parse_qs(parts.query)
    assert query["title"] == [report.title(REPORT)] and "ゼルダさま" in query["body"][0]


def test_a_long_text_is_cut_so_the_link_still_opens():
    long = REPORT._replace(text="長" * 3000, translation="long " * 2000)
    url = report.issue_url(long, version="0.11.0", system="Windows-11", picture=True)
    assert len(url) <= report.MAX_URL
    assert "ゼルダさま" in parse_qs(urlsplit(url).query)["body"][0]  # what the user wrote is kept whole


def test_it_is_kept_in_a_folder_with_the_picture(tmp_path):
    picture = Image.new("RGB", (320, 240), "navy")
    folder = report.save(REPORT, picture, tmp_path, version="0.11.0", system="Windows-11")
    assert folder.parent == tmp_path
    assert Image.open(folder / "game.png").size == (320, 240)
    assert "ゼルダさま" in (folder / "report.md").read_text(encoding="utf-8")
    assert not (report.save(REPORT, None, tmp_path, version="0.11.0", system="Windows-11") / "game.png").exists()


def test_game_text_cannot_break_out_of_its_block_nor_mention_anyone():
    tricky = REPORT._replace(text="あ```\n# @everyone", translation="hi @someone", expected="@x", game="@y")
    text = report.body(tricky, version="0.11.0", system="Windows-11")
    assert "````" in text  # a fence longer than any run of backticks inside
    assert "@" not in text.replace("@\u200b", "")


def test_the_title_is_one_line():
    assert "\n" not in report.title(REPORT._replace(text="一行目\n二行目"))


def test_what_is_sent_is_what_fits_and_the_preview_can_show_it():
    long = REPORT._replace(text="長" * 3000, expected="正" * 3000, word="語" * 3000, game="窓" * 3000)
    sent = report.fit(long, version="0.11.0", system="Windows-11", picture=True)
    url = report.issue_url(long, version="0.11.0", system="Windows-11", picture=True)
    assert len(url) <= report.MAX_URL
    assert parse_qs(urlsplit(url).query)["body"][0] == report.body(sent, "0.11.0", "Windows-11", True)
    assert sent.expected.startswith("正") and report.fit(REPORT, "0.11.0", "Windows-11", True) == REPORT
