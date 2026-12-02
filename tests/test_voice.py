"""0.7: the voice of the game with the word added to Study: what sounded since its line appeared on screen."""

import io

import numpy as np
import pytest
import soundfile as sf

from kanjilens import voice

RATE = voice.RATE


def _tone(seconds, level=0.3):
    t = np.arange(int(RATE * seconds)) / RATE
    return (level * np.sin(2 * np.pi * 220 * t)).astype("float32")


def _silence(seconds):
    return np.zeros(int(RATE * seconds), dtype="float32")


# --- the last seconds of sound ------------------------------------------------------------------------
def test_the_ring_gives_the_sound_between_two_moments():
    ring = voice.Ring(seconds=10)
    ring.add(_silence(2), ended_at=102.0)  # 100..102
    ring.add(_tone(1), ended_at=103.0)  # 102..103
    clip = ring.clip(102.0, 103.0)
    assert len(clip) == RATE and abs(clip).max() > 0.2
    assert len(ring.clip(95.0, 103.0)) == 3 * RATE  # only what it heard


def test_the_ring_forgets_what_is_older_than_its_length():
    ring = voice.Ring(seconds=2)
    for second in range(5):
        ring.add(_tone(1), ended_at=101.0 + second)
    assert len(ring.clip(0, 200)) == 2 * RATE


def test_nothing_heard_in_that_time_is_no_clip():
    ring = voice.Ring(seconds=5)
    ring.add(_tone(1), ended_at=101.0)
    assert len(ring.clip(200.0, 210.0)) == 0
    assert len(voice.Ring(seconds=5).clip(0, 10)) == 0


# --- when each line was on screen -----------------------------------------------------------------------
def test_a_line_is_heard_from_when_it_appeared_until_the_next():
    clock = voice.LineClock()
    clock.seen(("おはよう。",), now=10.0)
    clock.seen(("こんにちは。",), now=15.0)
    assert clock.window("おはよう。", now=20.0) == (10.0 - voice.PRE_ROLL_S, 15.0)
    assert clock.window("こんにちは。", now=20.0) == (15.0 - voice.PRE_ROLL_S, 20.0)


def test_text_typed_letter_by_letter_counts_from_its_first_letters():
    clock = voice.LineClock()
    clock.seen(("日本に",), now=10.0)
    clock.seen(("日本に行きたい。",), now=11.0)
    start, _ = clock.window("日本に行きたい。", now=12.0)
    assert start == 10.0 - voice.PRE_ROLL_S


def test_a_sentence_of_a_longer_line_is_found_in_it():
    clock = voice.LineClock()
    clock.seen(("今日は晴れ。明日は雨。",), now=10.0)
    assert clock.window("明日は雨。", now=12.0) == (10.0 - voice.PRE_ROLL_S, 12.0)


def test_a_long_line_keeps_only_its_last_seconds_and_an_unknown_one_none():
    clock = voice.LineClock()
    clock.seen(("長い。",), now=10.0)
    start, end = clock.window("長い。", now=100.0)
    assert end - start == voice.MAX_CLIP_S
    assert clock.window("知らない。", now=12.0) is None


# --- the clip -------------------------------------------------------------------------------------------------
def test_silence_around_the_voice_is_cut():
    samples = np.concatenate([_silence(2), _tone(1.5), _silence(3)])
    trimmed = voice.trim_silence(samples)
    assert 1.5 * RATE <= len(trimmed) <= (1.5 + 2 * voice.KEEP_AROUND_S) * RATE + 1


def test_only_silence_is_no_voice():
    assert voice.encode(_silence(3)) is None
    assert voice.encode(np.zeros(0, dtype="float32")) is None


def test_a_clip_is_small_ogg_opus():
    data = voice.encode(np.concatenate([_tone(10, 0.2), _silence(0.5)]))
    assert data[:4] == b"OggS" and len(data) < 60_000
    decoded, rate = sf.read(io.BytesIO(data))
    assert rate in (voice.RATE, 48000) and len(decoded) > 9 * rate


@pytest.mark.parametrize("channels", [1, 2])
def test_stereo_and_other_rates_become_the_ring_format(channels):
    block = np.full((4800, channels), 0.1, dtype="float32")
    mono = voice.to_ring_format(block, 48000)
    assert mono.ndim == 1 and len(mono) == 4800 * RATE // 48000


# --- review of 0.7 --------------------------------------------------------------------------------------------
def test_a_line_missed_by_one_reading_keeps_its_start():
    clock = voice.LineClock()
    clock.seen(("おはよう。",), now=10.0)
    clock.seen((), now=12.0)
    clock.seen(("おはよう。",), now=12.5)
    assert clock.window("おはよう。", now=13.0)[0] == 10.0 - voice.PRE_ROLL_S


def test_text_being_typed_is_one_line_not_one_a_letter():
    clock = voice.LineClock()
    for i, text in enumerate(("日", "日本", "日本に", "日本に行く。")):
        clock.seen((text,), now=10.0 + i * 0.2)
    assert len(clock._came) == 1


def test_the_line_on_screen_wins_over_an_older_one_with_the_same_words():
    clock = voice.LineClock()
    clock.seen(("はい。",), now=10.0)
    clock.seen(("いいえ。",), now=20.0)
    clock.seen(("はい。それで？",), now=30.0)
    clock.seen(("はい。", "いいえ。"), now=40.0)  # back after a long while: a new time it is said
    assert clock.window("はい。", now=41.0)[0] == 40.0 - voice.PRE_ROLL_S


def test_spaces_do_not_hide_a_sentence():
    clock = voice.LineClock()
    clock.seen(("日本に 行きたい。",), now=10.0)
    assert clock.window("日本に行きたい。", now=11.0) is not None


def test_48khz_is_halved_by_averaging_pairs():
    block = np.tile(np.array([[1.0], [-1.0]], dtype="float32"), (2400, 1))  # the highest tone, out of reach at 24 kHz
    assert abs(voice.to_ring_format(block, 48000)).max() < 1e-6


def test_one_clip_plays_at_a_time(monkeypatch):
    import threading

    started, release = [], threading.Event()
    monkeypatch.setattr(voice, "_play_now", lambda data: (started.append(data), release.wait(2)))
    voice.play(b"one")
    voice.play(b"two")
    release.set()
    for thread in threading.enumerate():
        if thread.name == "kanjilens-play":
            thread.join(2)
    assert started == [b"one"]
