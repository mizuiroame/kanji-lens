"""The cards of the game panel are kept between sessions, in user.sqlite."""

import pytest

from kanjilens.card_store import RESTORED, CardStore
from kanjilens.game_cards import IMAGES_KEPT, MAX_CARDS, CardDeck


@pytest.fixture
def store(tmp_path):
    s = CardStore(tmp_path / "user.sqlite")
    yield s
    s.close()


def _keep(store, deck, text, picture=b"jpg", manual=False):
    deck, card = deck.add(text, picture, manual)
    store.add(card)
    return deck, card


def test_cards_come_back_in_order_with_their_ids(store, tmp_path):
    deck = store.deck()
    deck, first = _keep(store, deck, "一行目", manual=True)
    deck, second = _keep(store, deck, "二行目")
    store.close()
    again = CardStore(tmp_path / "user.sqlite")
    restored = again.deck()
    assert [(c.id, c.text, c.manual) for c in restored.cards] == [(first.id, "一行目", True), (second.id, "二行目", False)]
    assert restored.cards[-1].picture == b"jpg"
    assert restored.next_id == second.id + 1  # a new card never takes an old id
    again.close()


def test_a_corrected_or_removed_card_stays_so(store):
    deck = store.deck()
    deck, card = _keep(store, deck, "まちがい")
    deck, gone = _keep(store, deck, "けす")
    store.replace_text(card.id, "正しい")
    store.remove(gone.id)
    assert [c.text for c in store.deck().cards] == ["正しい"]


def test_only_the_newest_are_restored_and_only_they_keep_a_picture(store):
    deck = store.deck()
    for i in range(RESTORED + 5):
        deck, _ = _keep(store, deck, f"行{i}")
    cards = store.deck().cards
    assert len(cards) == RESTORED and cards[-1].text == f"行{RESTORED + 4}"
    assert all(c.picture is None for c in cards[:-IMAGES_KEPT]) and all(c.picture for c in cards[-IMAGES_KEPT:])


def test_old_cards_and_old_pictures_are_dropped_from_disk(store):
    deck = CardDeck()
    for i in range(MAX_CARDS + 3):
        deck, _ = _keep(store, deck, f"行{i}")
    assert store.count() == MAX_CARDS
    assert store.pictures() == IMAGES_KEPT


def test_clear_forgets_every_card(store):
    deck = store.deck()
    deck, card = _keep(store, deck, "一行目")
    store.clear()
    assert store.deck().cards == () and store.deck().next_id > card.id


def test_a_setting_that_is_not_true_or_false_is_ignored():
    from kanjilens.config import _from_dict

    assert _from_dict({"anki_auto_send": "false"}).anki_auto_send is True
    assert _from_dict({"anki_auto_send": False}).anki_auto_send is False
