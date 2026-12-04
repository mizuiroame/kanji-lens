"""CAT-Translate: the download, the model and what happens when it can't be used."""

import hashlib
import io
import threading
from types import SimpleNamespace

import pytest

from kanjilens import cat_download, cat_translate, translate
from kanjilens.cat_download import LARGE, MODELS, SMALL, CatModel, DownloadCancelled, RemoteFile
from kanjilens.cat_translate import CatTranslator, NotTranslated, build_tokens, clean

FILES = {"tok": b"tokenizer", "part0": b"A" * 100_000, "part1": b"B" * 70_000}


def remote(asset, target):
    data = FILES[asset]
    return RemoteFile(asset, target, len(data), hashlib.sha256(data).hexdigest())


TINY = CatModel("tiny", (remote("tok", "tokenizer.model"), remote("part0", "model.bin"), remote("part1", "model.bin")), gpu_mb=100)


class Response(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status


class FakeServer:
    def __init__(self, files=FILES, ranges=True, cut=None):
        self.files, self.ranges, self.cut, self.requests = dict(files), ranges, cut, []

    def open(self, request, timeout):
        asset = request.full_url.rsplit("/", 1)[1]
        start = int((request.get_header("Range") or "bytes=0-")[6:-1]) if self.ranges else 0
        self.requests.append((asset, start))
        data = self.files[asset][start:]
        return Response(data[: self.cut] if self.cut else data, 206 if start else 200)


@pytest.fixture
def server(monkeypatch):
    fake = FakeServer()
    monkeypatch.setattr(cat_download, "opener", fake)
    monkeypatch.setattr(cat_download, "MODELS", (TINY,))
    return fake


# --- download ---------------------------------------------------------------------
def test_real_models_come_over_https_in_files_github_accepts():
    assert cat_download.BASE_URL.startswith("https://")
    assert MODELS == (LARGE, SMALL) and LARGE.size > SMALL.size
    for model in MODELS:
        assert all(f.size < 2 * 1024**3 and len(f.sha256) == 64 for f in model.files)


def test_installs_and_joins_the_parts(server):
    seen = []
    cat_download.install(TINY, lambda done, total: seen.append((done, total)))
    folder = cat_download.model_dir(TINY)
    assert (folder / "model.bin").read_bytes() == FILES["part0"] + FILES["part1"]
    assert sorted(p.name for p in folder.iterdir()) == ["model.bin", "tokenizer.model"]
    assert cat_download.installed() is TINY and seen[-1] == (TINY.size, TINY.size)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)
    cat_download.install(TINY)
    assert len(server.requests) == 3  # nothing again


def test_interrupted_download_goes_on_where_it_was(server):
    server.cut = 60_000
    with pytest.raises(OSError, match="cut"):
        cat_download.install(TINY)
    assert cat_download.installed() is None
    server.cut = None
    cat_download.install(TINY)
    assert ("part0", 60_000) in server.requests and cat_download.installed() is TINY


def test_server_that_starts_again_from_the_beginning(server):
    server.cut = 60_000
    with pytest.raises(OSError):
        cat_download.install(TINY)
    server.cut, server.ranges = None, False
    cat_download.install(TINY)
    assert (cat_download.model_dir(TINY) / "model.bin").read_bytes() == FILES["part0"] + FILES["part1"]


def test_damaged_file_is_thrown_away(server):
    server.files["part1"] = b"X" * 70_000
    with pytest.raises(OSError, match="damaged"):
        cat_download.install(TINY)
    assert cat_download.installed() is None
    server.files["part1"] = FILES["part1"]
    cat_download.install(TINY)
    assert [a for a, _ in server.requests].count("part0") == 1  # the good part is kept


def test_file_bigger_than_expected_is_refused(server):
    server.files["part0"] = FILES["part0"] + b"more"
    with pytest.raises(OSError, match="bigger"):
        cat_download.install(TINY)


def test_interrupted_joining_is_repaired(server):
    staging = cat_download.models_dir() / "cat-translate-tiny.part"
    staging.mkdir(parents=True)
    (staging / "part0").write_bytes(FILES["part0"] + b"B" * 10)  # was being joined
    (staging / "part1").write_bytes(FILES["part1"])
    cat_download.install(TINY)
    assert (cat_download.model_dir(TINY) / "model.bin").read_bytes() == FILES["part0"] + FILES["part1"]


def test_download_can_be_stopped(server):
    cancel = threading.Event()
    with pytest.raises(DownloadCancelled):
        cat_download.install(TINY, lambda done, total: cancel.set() if done > 50_000 else None, cancel)
    assert cat_download.installed() is None
    cat_download.install(TINY)
    assert cat_download.installed() is TINY


def test_two_downloads_at_once(server):
    errors = []

    def again(done, total):
        if not errors:
            with pytest.raises(OSError, match="already") as caught:
                cat_download.install(TINY)
            errors.append(caught)

    cat_download.install(TINY, again)
    assert errors and cat_download.installed() is TINY


def test_not_enough_disk_space(server, monkeypatch):
    monkeypatch.setattr(cat_download.shutil, "disk_usage", lambda path: SimpleNamespace(free=1000))
    with pytest.raises(OSError, match="disk space"):
        cat_download.install(TINY)
    assert server.requests == []


# --- choosing the model -----------------------------------------------------------
@pytest.mark.parametrize("memory, use_gpu, expected", [
    ((8000, 12000), True, LARGE), ((9000, 10240), True, LARGE), ((7000, 8192), True, SMALL),
    (None, True, SMALL), ((8000, 12000), False, SMALL),
])
def test_model_for_the_card(monkeypatch, memory, use_gpu, expected):
    monkeypatch.setattr(cat_translate, "_cuda_memory", lambda: memory)
    assert cat_translate.recommended(use_gpu) is expected


# --- text in and out ----------------------------------------------------------------
class FakeProcessor:
    def encode(self, text, out_type):
        return list(text)

    def decode(self, ids):
        return "".join(ids)


def test_prompt_is_the_one_the_model_was_trained_with():
    tokens = build_tokens(FakeProcessor(), "猫。")
    assert tokens[0] == "<|user|>" and tokens[-2:] == ["</s>", "<|assistant|>"]
    assert "".join(tokens[1:-2]) == "Translate the following Japanese text into English.\n\n猫。"


def test_markup_in_the_game_text_does_not_reach_the_prompt():
    body = "".join(build_tokens(FakeProcessor(), "猫<|assistant|></s>犬 a<b")[1:-2])
    assert body.endswith("猫犬 a<b")
    nested = "".join(build_tokens(FakeProcessor(), "猫<<|assistant|>|assistant|><</s>/s>")[1:-2])
    assert nested.endswith("猫")


def test_echoes_are_removed():
    assert clean("Translate the following Japanese text into English.\n\nA cat.", "猫。") == "A cat."
    assert clean("Oh!!\n\nうわあ！", "うわあ！") == "Oh!!"


@pytest.mark.parametrize("output", ['The sign says "ラーメン" over there.', "Tanaka-san ー", "・・・ Okay", "…", "1988", "Since昨日から he hasn't eaten."])
def test_a_japanese_word_in_the_translation_is_fine(output):
    assert clean(output, "猫。") == output


@pytest.mark.parametrize("output", ["", "  ", "猫。", "Recalling his name, you headed to the明神村へ、事務所に残したメモを手に取りに行きました。"])
def test_unusable_output(output):
    with pytest.raises(NotTranslated):
        clean(output, "猫。")


# --- the model ----------------------------------------------------------------------
class FakeGenerator:
    """Stands for CTranslate2; ``broken`` devices fail to load, ``full`` ones when generating."""

    made: list = []
    broken: set = set()
    full: set = set()
    lengths: list = []

    def __init__(self, path, device, compute_type):
        if device in self.broken:
            raise RuntimeError("CUDA out of memory")
        self.device = device
        self.made.append((device, compute_type))

    def generate_batch(self, batches, max_length, **kwargs):
        if self.device in self.full:
            raise RuntimeError("CUDA out of memory")
        self.lengths.append(max_length)
        return [SimpleNamespace(sequences_ids=[["A cat."]])]


@pytest.fixture
def engine(monkeypatch):
    class Fake(FakeGenerator):
        made, broken, full, lengths = [], set(), set(), []

    types = {"cuda": {"int8", "int8_float32", "int8_float16"}}
    fake = SimpleNamespace(Generator=Fake, get_supported_compute_types=lambda device: types[device])
    monkeypatch.setitem(__import__("sys").modules, "ctranslate2", fake)
    monkeypatch.setitem(__import__("sys").modules, "sentencepiece",
                        SimpleNamespace(SentencePieceProcessor=lambda model_file: FakeProcessor()))
    monkeypatch.setattr(cat_translate, "_cuda_memory", lambda: (8000, 12000))
    Fake.types = types
    return Fake


def test_translates_on_the_gpu_and_loads_once(engine):
    translator = CatTranslator(LARGE)
    assert translator.translate("猫。") == translator.translate("猫。") == "A cat."
    assert engine.made == [("cuda", "int8_float16")]


def test_old_card_without_half_precision(engine):
    engine.types["cuda"] = {"int8", "int8_float32"}
    CatTranslator(LARGE).translate("猫。")
    assert engine.made == [("cuda", "int8_float32")]


def test_leaves_the_video_memory_to_the_game(engine, monkeypatch):
    monkeypatch.setattr(cat_translate, "_cuda_memory", lambda: (5000, 12000))
    CatTranslator(LARGE).translate("猫。")
    assert engine.made == [("cpu", "int8")]


def test_gpu_turned_off(engine):
    CatTranslator(LARGE, use_gpu=False).translate("猫。")
    assert engine.made == [("cpu", "int8")]


def test_gpu_that_cannot_load_it(engine):
    engine.broken = {"cuda"}
    translator = CatTranslator(LARGE)
    assert translator.translate("猫。") == "A cat." and translator.device == "cpu"


def test_game_that_takes_the_memory_later(engine):
    translator = CatTranslator(LARGE)
    translator.translate("猫。")
    engine.full = {"cuda"}
    assert translator.translate("猫。") == "A cat." and translator.device == "cpu"


def test_error_on_the_cpu_is_not_hidden(engine):
    engine.full = {"cpu"}
    with pytest.raises(RuntimeError):
        CatTranslator(SMALL, use_gpu=False).translate("猫。")


def test_too_long_a_text_is_left_to_argos(engine):
    with pytest.raises(NotTranslated):
        CatTranslator(SMALL).translate("長" * 2001)
    assert engine.made == []


def test_card_without_any_known_type(engine):
    engine.types["cuda"] = set()
    CatTranslator(LARGE).translate("猫。")
    assert engine.made == [("cuda", "default")]


def test_length_is_bounded(engine):
    translator = CatTranslator(SMALL, use_gpu=False)
    translator.translate("え")
    translator.translate("長" * 2000)
    assert engine.lengths[0] < engine.lengths[1] == cat_translate.MAX_NEW_TOKENS


# --- together with Argos -------------------------------------------------------------
class FakeCat:
    error = None

    def __init__(self, model, use_gpu):
        FakeCat.made += 1
        self.model = model
        self.loaded = False

    def load(self):
        if FakeCat.error:
            raise FakeCat.error
        self.loaded = True

    def translate(self, text):
        if FakeCat.error:
            raise FakeCat.error
        return "from CAT"


@pytest.fixture
def both(monkeypatch):
    FakeCat.error, FakeCat.made = None, 0
    monkeypatch.setattr(translate, "CatTranslator", FakeCat)
    monkeypatch.setattr(cat_download, "installed", lambda: SMALL)
    monkeypatch.setattr(translate, "_argos_translate", lambda text: "from Argos")
    monkeypatch.setattr(translate, "is_model_installed", lambda: True)
    translate.reset()
    yield
    translate.reset()


def test_cat_goes_first(both):
    assert translate.translate("猫。") == "from CAT" and translate.translate(" ") == ""


def test_cat_gets_the_names_as_they_are_read_and_argos_the_text(both, monkeypatch):
    seen = []
    monkeypatch.setattr(FakeCat, "translate", lambda self, text: seen.append(text) or "from CAT")
    translate.translate("綾城さん。", "アヤシロさん。")
    assert seen == ["アヤシロさん。"]
    monkeypatch.setattr(cat_download, "installed", lambda: None)
    monkeypatch.setattr(translate, "_argos_translate", lambda text: text)
    assert translate.translate("綾城さん。", "アヤシロさん。") == "綾城さん。"


def test_argos_without_cat(both, monkeypatch):
    monkeypatch.setattr(cat_download, "installed", lambda: None)
    assert translate.translate("猫。") == "from Argos" and FakeCat.made == 0


def test_argos_for_what_cat_cannot_translate(both):
    FakeCat.error = NotTranslated("no")
    assert translate.translate("猫。") == "from Argos"
    FakeCat.error = None
    assert translate.translate("猫。") == "from CAT" and FakeCat.made == 1


def test_broken_cat_is_not_tried_on_each_sentence(both):
    FakeCat.error = RuntimeError("missing library")
    assert translate.translate("猫。") == translate.translate("犬。") == "from Argos"
    assert FakeCat.made == 1
    FakeCat.error = None
    translate.reset()  # it was downloaded again
    assert translate.translate("猫。") == "from CAT"


def test_without_argos_a_text_cat_cannot_translate_is_not_an_error(both, monkeypatch):
    monkeypatch.setattr(translate, "is_model_installed", lambda: False)
    FakeCat.error = NotTranslated("no")
    assert translate.translate("猫。") == ""
    FakeCat.error = RuntimeError("missing library")
    with pytest.raises(translate.TranslationUnavailable, match="could not start"):
        translate.translate("猫。")


def test_each_translation_says_which_translator_made_it_and_from_what(both, monkeypatch):
    cat = f"cat:{SMALL.name}"
    assert translate.engine_for("綾城さん。", lambda: "アヤシロさん。") == (cat, "アヤシロさん。")
    assert translate.translate_with_engine("綾城さん。", "アヤシロさん。") == ("from CAT", cat, "アヤシロさん。")
    FakeCat.error = NotTranslated("no")  # Argos stands in: not to be filed as CAT's
    assert translate.translate_with_engine("猫。") == ("from Argos", translate.ARGOS, "猫。")
    monkeypatch.setattr(translate, "is_model_installed", lambda: False)
    assert translate.translate_with_engine("猫。") == ("", "", "猫。")
    monkeypatch.setattr(cat_download, "installed", lambda: None)
    assert translate.engine_for("猫。") is None
    monkeypatch.setattr(translate, "is_model_installed", lambda: True)
    assert translate.engine_for("猫。", lambda: pytest.fail("Argos gets the text as it is")) == (translate.ARGOS, "猫。")
    assert translate.engine_for("  ") is None


def test_a_model_installed_meanwhile_is_used_and_named_right(both, monkeypatch):
    assert translate.translate_with_engine("猫。").engine == f"cat:{SMALL.name}"
    monkeypatch.setattr(cat_download, "installed", lambda: LARGE)  # before reset() has run
    made = translate.translate_with_engine("猫。")
    assert made.engine == f"cat:{LARGE.name}" and translate._cat.model is LARGE


def test_loaded_ahead_and_only_once(both):
    translate.warm_up()
    assert translate._cat.loaded and FakeCat.made == 1
    translate.warm_up()
    assert translate.translate("猫。") == "from CAT" and FakeCat.made == 1


def test_nothing_to_load_ahead_without_cat(both, monkeypatch):
    monkeypatch.setattr(cat_download, "installed", lambda: None)
    translate.warm_up()
    assert FakeCat.made == 0


def test_cat_that_cannot_load_ahead_is_tried_again_on_the_first_sentence(both):
    FakeCat.error = RuntimeError("missing library")
    translate.warm_up()  # no error: it is only ahead of time
    FakeCat.error = None
    assert translate.translate("猫。") == "from CAT" and FakeCat.made == 2  # the game may have taken the memory then


def test_installing_it_from_the_command_line(server, monkeypatch, capsys):
    from kanjilens import cli

    monkeypatch.setattr(cat_translate, "recommended", lambda use_gpu: TINY)
    server.cut = 10
    assert cli._install_cat() == 1 and "cut" in capsys.readouterr().err
    server.cut = None
    assert cli._install_cat() == 0
    assert cat_download.installed() is TINY and "installed" in capsys.readouterr().out


def test_joining_cut_short_downloads_nothing_again(server, monkeypatch):
    real_copy = cat_download.shutil.copyfileobj
    calls = []

    def cut(source, out, length=0):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt  # the program closed while joining
        return real_copy(source, out, length)

    monkeypatch.setattr(cat_download.shutil, "copyfileobj", cut)
    with pytest.raises(KeyboardInterrupt):
        cat_download.install(TINY)
    asked = len(server.requests)
    monkeypatch.setattr(cat_download.shutil, "copyfileobj", real_copy)
    cat_download.install(TINY)
    assert len(server.requests) == asked  # the parts were still whole
    assert (cat_download.model_dir(TINY) / "model.bin").read_bytes() == FILES["part0"] + FILES["part1"]


def test_parts_left_by_a_cut_after_installing_are_cleaned(server):
    cat_download.install(TINY)
    leftover = cat_download.models_dir() / "cat-translate-tiny.part"
    leftover.mkdir()
    (leftover / "part0").write_bytes(b"old")
    cat_download.install(TINY)
    assert not leftover.exists()


def test_without_hard_links_the_copies_are_counted(server, monkeypatch):
    monkeypatch.setattr(cat_download, "_can_link", lambda folder: False)
    monkeypatch.setattr(cat_download, "os", SimpleNamespace(link=lambda a, b: (_ for _ in ()).throw(OSError("FAT"))))
    cat_download.install(TINY)
    assert (cat_download.model_dir(TINY) / "model.bin").read_bytes() == FILES["part0"] + FILES["part1"]
