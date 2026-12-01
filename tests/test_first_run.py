import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from kanjilens import paths  # noqa: E402
from kanjilens.ui import first_run  # noqa: E402
from kanjilens.ui.first_run import FirstRunDialog, Step, run_steps  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_OVERRIDE, str(tmp_path))
    return tmp_path


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _fail():
    raise OSError("no network")


def test_source_installs_never_see_the_first_start(home, monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert not first_run.is_needed()


def test_portable_build_needs_it_until_the_dictionary_exists(home, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert first_run.is_needed()
    paths.dictionary_db().touch()
    assert not first_run.is_needed()


def test_dictionary_is_last_because_it_marks_completion():
    assert first_run.default_steps()[-1].action is first_run._build_dictionary


def test_steps_run_in_order_and_optional_failures_are_reported():
    seen, ran = [], []
    steps = (Step("a", lambda: ran.append("a")), Step("b", _fail, required=False), Step("c", lambda: ran.append("c")))
    assert run_steps(steps, seen.append) == ("b",)
    assert ran == ["a", "c"]
    assert seen == ["1 of 3: a", "2 of 3: b", "3 of 3: c"]


def test_required_failure_stops_the_rest():
    ran = []
    with pytest.raises(OSError):
        run_steps((Step("a", _fail), Step("b", lambda: ran.append("b"))), lambda _: None)
    assert ran == []


def test_dialog_closes_when_everything_is_ready(app):
    dialog = FirstRunDialog((Step("a", lambda: None),))
    dialog.start()
    assert dialog.exec() == QDialog.DialogCode.Accepted


def test_dialog_offers_to_try_again_after_an_error(app):
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            _fail()

    dialog = FirstRunDialog((Step("a", flaky),))
    # Queued to the button, so that the click happens in the GUI thread.
    dialog._signals.failed.connect(dialog.retry.animateClick, Qt.ConnectionType.QueuedConnection)
    dialog.start()
    assert dialog.exec() == QDialog.DialogCode.Accepted
    assert len(attempts) == 2
