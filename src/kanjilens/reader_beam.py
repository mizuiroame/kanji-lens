"""The beam search of the text reader, as transformers' ``generate`` does it for manga-ocr.

manga-ocr was trained to be read with 4 beams, no repeated 3-token group, a length penalty of 2 and early
stopping: reading it any other way gives different text. Several images are searched at once (row
``image * beams + beam``), each on its own; the decoder is a function, so this needs only numpy."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np

START, END, PAD = 2, 3, 0
BEAMS, NGRAM, LENGTH_PENALTY, MAX_LENGTH = 4, 3, 2.0, 300
NEG = -1e9

Step = Callable[[np.ndarray, int, Any], tuple[np.ndarray, Any]]  # (tokens, position, cache) -> (log-probs, cache)
Reorder = Callable[[Any, np.ndarray], Any]  # (cache, rows to keep) -> cache


class Found(NamedTuple):
    """The search's answer for one image."""

    ids: list[int]  # without START and END
    score: float  # log-probability / length ** penalty: nearer 0 is surer


class Reading(NamedTuple):
    """The text read in one image, and its Found.score."""

    text: str
    score: float


def banned(seq: np.ndarray, n: int = NGRAM) -> list[int]:
    """Tokens that would repeat an n-token group already in the sequence."""
    if len(seq) < n:
        return []
    tail = tuple(seq[len(seq) - n + 1:])
    return [int(seq[i + n - 1]) for i in range(len(seq) - n + 1) if tuple(seq[i:i + n - 1]) == tail]


class _Image:
    """The search of one image."""

    def __init__(self, beams: int) -> None:
        self.beams = beams
        self.done: list[tuple[float, list[int]]] = []
        self.finished = False

    def choose(self, logp: np.ndarray, seqs: np.ndarray, scores: np.ndarray, length: int,
               ngram: int, penalty: float) -> list[tuple[int, int, float]]:
        """(beam, token, score) of the beams that go on; those that end are kept in ``done``."""
        logp = logp.copy()
        for beam in range(self.beams):
            for token in banned(seqs[beam], ngram):
                logp[beam, token] = -np.inf
        total = (logp + scores[:, None]).reshape(-1)
        vocab, going = logp.shape[1], []
        for rank, index in enumerate(np.argsort(-total, kind="stable")[: 2 * self.beams]):
            beam, token = divmod(int(index), vocab)
            score = float(total[index])
            if token != END:
                going.append((beam, token, score))
            elif rank < self.beams:  # the length with START, without END: as transformers 5 does
                self.done.append((score / length ** penalty, seqs[beam, 1:].tolist()))
            if len(going) == self.beams:
                break
        self.done = sorted(self.done, key=lambda d: -d[0])[: self.beams]
        self.finished = len(self.done) >= self.beams  # early stopping
        return going

    def best(self, seqs: np.ndarray, scores: np.ndarray, penalty: float) -> Found:
        if not self.finished:
            self.done += [(scores[b] / seqs.shape[1] ** penalty, seqs[b, 1:].tolist()) for b in range(self.beams)]
        score, ids = max(self.done, key=lambda d: d[0])
        return Found([t for t in ids if t != PAD], float(score))


def search(step: Step, reorder: Reorder, images: int, beams: int = BEAMS, max_length: int = MAX_LENGTH,
           length_penalty: float = LENGTH_PENALTY, ngram: int = NGRAM) -> list[list[int]]:
    """The token ids of each image, without START and END."""
    return [found.ids for found in search_scored(step, reorder, images, beams, max_length, length_penalty, ngram)]


def search_scored(step: Step, reorder: Reorder, images: int, beams: int = BEAMS, max_length: int = MAX_LENGTH,
                  length_penalty: float = LENGTH_PENALTY, ngram: int = NGRAM) -> list[Found]:
    """search(), with the score of each image's answer."""
    seqs = np.full((images * beams, 1), START, dtype=np.int64)
    scores = np.tile(np.array([0.0] + [NEG] * (beams - 1)), images)  # at first only one beam is real
    searches = [_Image(beams) for _ in range(images)]
    cache = None
    for length in range(1, max_length):
        logp, cache = step(seqs[:, -1], length - 1, cache)
        new_seqs, new_scores, rows = [], [], []
        for image, s in enumerate(searches):
            base = image * beams
            part = slice(base, base + beams)
            if s.finished:  # it waits for the others with its rows unchanged
                going = [(b, PAD, NEG) for b in range(beams)]
            else:
                going = s.choose(logp[part], seqs[part], scores[part], length, ngram, length_penalty)
            for beam, token, score in going:
                new_seqs.append(np.append(seqs[base + beam], token))
                new_scores.append(score)
                rows.append(base + beam)
        if all(s.finished for s in searches):
            break
        seqs, scores = np.stack(new_seqs), np.array(new_scores)
        cache = reorder(cache, np.array(rows))
    return [s.best(seqs[i * beams:(i + 1) * beams], scores[i * beams:(i + 1) * beams], length_penalty)
            for i, s in enumerate(searches)]
