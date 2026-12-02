"""Command line entry point.

kanjilens                    open the reader
kanjilens capture            capture now (signals a running instance; bind this to a hotkey)
kanjilens hover              pick the game window, then point at text for readings/meanings/translation
kanjilens live               toggle the live panel: continuous OCR of a text box with furigana
kanjilens setup              download dictionary + JLPT data and build the database
kanjilens read "日本語"       print furigana / levels in the terminal
kanjilens ocr image.png      OCR an image and print the annotated text
kanjilens known add 食べる    manage known words (add/remove/list/import)
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import __version__, paths


def _reader():
    from .dictionary.lookup import Dictionary, DictionaryUnavailable
    from .known import KnownStore
    from .names import NameStore
    from .reader import Reader
    from .text.tokenizer import default_tokenizer

    try:
        dictionary = Dictionary(paths.dictionary_db())
    except DictionaryUnavailable:
        dictionary = None
        print("(dictionary not installed: run `kanjilens setup` for definitions and JLPT levels)", file=sys.stderr)
    return Reader(default_tokenizer(), KnownStore(paths.user_db()), dictionary, NameStore(paths.user_db()))


def _print_analysis(text: str, show_definitions: bool) -> None:
    from .annotate import to_bracket_text

    reader = _reader()
    analysis = reader.analyze(text)
    print(to_bracket_text(list(analysis.words)))
    print()
    for aw in analysis.content_words:
        level = f"N{aw.jlpt}" if aw.jlpt else "--"
        known = " (known)" if aw.known else ""
        line = f"  {level}  {aw.word.surface} [{aw.word.lemma} / {aw.word.lemma_reading}]{known}"
        if show_definitions:
            detail = reader.detail(aw.word)
            if detail.entries:
                line += "  " + "; ".join(detail.entries[0].senses[0].glosses[:3])
            if detail.grammar:
                line += "  <" + ", ".join(detail.grammar) + ">"
        print(line)
    summary = ", ".join(f"{k}: {v}" for k, v in sorted(analysis.jlpt_counts.items()))
    print(f"\n  levels: {summary}")


def _cmd_setup(args) -> int:
    from . import ocr
    from .setup_data import run_setup

    run_setup(force=args.force, jmdict_file=Path(args.jmdict) if args.jmdict else None)
    if ocr.is_available() and not ocr.OcrEngine().is_cached():
        status = _download("The text reader", ocr.READER.size, ocr.install)
        if status:
            return status
    if args.translation:
        from . import translate

        print("Installing offline translation model (ja -> en)...")
        translate.install_model()
        print("Translation model installed.")
    if args.cat:
        return _install_cat()
    return 0


def _install_cat() -> int:
    from . import cat_download, cat_translate, config

    model = cat_translate.recommended(config.load().use_gpu)
    return _download(model.title, model.size, lambda report: cat_download.install(model, report))


def _download(title: str, size: int, install) -> int:
    """``install(report)``; prints the percentage. Returns the exit status."""
    print(f"Downloading {title} ({size / 1e9:.1f} GB)...")
    shown = -1

    def report(done: int, total: int) -> None:
        nonlocal shown
        percent = done * 100 // total
        if percent != shown:
            shown = percent
            print(f"\r{percent}%", end="", flush=True)

    try:
        install(report)
    except OSError as exc:
        print(f"\nIt could not be downloaded: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped; it goes on from there next time.", file=sys.stderr)
        return 1
    print(f"\r{title} installed.")
    return 0


def _cmd_ocr(args) -> int:
    from PIL import Image

    from .ocr import OcrEngine

    with Image.open(args.image) as img:
        text = OcrEngine().read(img.copy())
    if not text:
        print("no text found", file=sys.stderr)
        return 1
    _print_analysis(text, show_definitions=True)
    return 0


def _cmd_known(args) -> int:
    from .known import KnownStore
    from .text.chars import is_kanji

    store = KnownStore(paths.user_db())
    try:
        if args.action == "add":
            for item in args.items:
                (store.add_kanji if len(item) == 1 and is_kanji(item) else store.add_word)(item)
        elif args.action == "remove":
            for item in args.items:
                store.remove_kanji(item) if len(item) == 1 and is_kanji(item) else store.remove_word(item)
        elif args.action == "import":
            for item in args.items:
                with open(item, encoding="utf-8-sig") as fh:
                    words, kanji = store.import_lines(fh)
                print(f"{item}: +{words} words, +{kanji} kanji")
        else:
            print("words:", " ".join(sorted(store.words())))
            print("kanji:", "".join(sorted(store.kanji())))
    finally:
        store.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kanjilens", description="Japanese OCR reader with selective furigana.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="open the reader (default)")
    sub.add_parser("capture", help="capture the screen now (use with a hotkey)")
    sub.add_parser("live", help="toggle the live furigana panel (use with a hotkey)")
    sub.add_parser("hover", help="hover mode: point at text in the game window")
    sub.add_parser("panel", help="the game panel: a card for each line of the game")
    setup = sub.add_parser("setup", help="download and build the dictionary")
    setup.add_argument("--force", action="store_true", help="re-download sources")
    setup.add_argument("--jmdict", help="use a local JMdict_e(.gz) file instead of downloading")
    setup.add_argument("--translation", action="store_true", help="also install the offline translation model")
    setup.add_argument("--cat", action="store_true", help="also download CAT-Translate, a better and bigger translation model")
    read = sub.add_parser("read", help="annotate text in the terminal")
    read.add_argument("text", nargs="+")
    ocr_p = sub.add_parser("ocr", help="OCR an image file")
    ocr_p.add_argument("image")
    known = sub.add_parser("known", help="manage known words/kanji")
    known.add_argument("action", choices=["add", "remove", "list", "import"])
    known.add_argument("items", nargs="*")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if args.command == "setup":
        return _cmd_setup(args)
    if args.command == "read":
        _print_analysis(" ".join(args.text), show_definitions=True)
        return 0
    if args.command == "ocr":
        return _cmd_ocr(args)
    if args.command == "known":
        return _cmd_known(args)
    from .ui.app import run

    return run(args.command if args.command in {"capture", "live", "hover", "panel"} else None)


if __name__ == "__main__":
    sys.exit(main())
