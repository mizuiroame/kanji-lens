"""The beam search of the text reader: the rules manga-ocr was trained to be read with (transformers' generate)."""

import numpy as np
import pytest

from kanjilens.reader_beam import END, START, banned, search, search_scored

VOCAB = 8


def model(script):
    """A toy decoder: ``script[item][position]`` is {token: probability} for every beam of that image."""

    calls = []

    def step(tokens, position, cache):
        calls.append(len(tokens))
        beams = len(tokens) // len(script)
        logp = np.full((len(tokens), VOCAB), np.log(1e-6))
        for row in range(len(tokens)):
            table = script[row // beams]
            for token, p in table[min(position, len(table) - 1)].items():
                logp[row, token] = np.log(p)
        return logp, (cache or 0) + 1

    step.calls = calls
    return step


def keep(cache, rows):
    return cache


def test_the_most_likely_text_and_where_it_ends():
    step = model([[{5: 0.9, 6: 0.1}, {6: 0.8, END: 0.2}, {END: 1.0}]])
    assert search(step, keep, 1) == [[5, 6]]


def test_images_of_a_batch_are_searched_apart():
    a = [[{5: 1.0}, {END: 1.0}]]
    b = [[{7: 0.6, 6: 0.4}, {6: 0.9, END: 0.1}, {END: 1.0}]]
    together = search(model(a + b), keep, 2)
    assert together == search(model(a), keep, 1) + search(model(b), keep, 1)


def test_a_three_token_group_is_never_repeated():
    assert banned(np.array([START, 5, 6, 5, 6]), 3) == [5]  # "5 6 5" is there already
    assert banned(np.array([START, 5, 6]), 3) == []
    step = model([[{5: 1.0}, {6: 1.0}, {5: 1.0}, {6: 1.0}, {5: 0.99, END: 0.01}, {END: 1.0}]])
    assert search(step, keep, 1) == [[5, 6, 5, 6]]


def test_longer_texts_are_favoured_by_the_length_penalty():
    # ending at once is likelier, but 2 tokens divided by 1**2 lose to a longer one divided by 2**2
    step = model([[{5: 1.0}, {END: 0.55, 6: 0.45}, {END: 1.0}]])
    assert search(step, keep, 1, length_penalty=2.0) == [[5, 6]]
    assert search(model([[{5: 1.0}, {END: 0.55, 6: 0.45}, {END: 1.0}]]), keep, 1, length_penalty=0.0) == [[5]]


def test_each_text_comes_with_how_sure_the_model_is():
    sure, doubtful = [[{5: 1.0}, {END: 1.0}]], [[{5: 0.5, 6: 0.4}, {END: 1.0}]]
    found = search_scored(model(sure + doubtful), keep, 2)
    assert [f.ids for f in found] == search(model(sure + doubtful), keep, 2)
    assert found[0].score == 0.0
    assert found[1].score == pytest.approx(np.log(0.5) / 2 ** 2)  # the beam's score: log-probability / length**2


def test_it_stops_at_the_longest_allowed():
    step = model([[{5: 0.5, 6: 0.5}]])  # never ends
    result = search(step, keep, 1, max_length=6)
    assert len(result[0]) == 5 and len(step.calls) == 5
