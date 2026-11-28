"""Human-readable notes for auxiliaries, particles and conjugation forms."""

from __future__ import annotations

# Auxiliary verbs / endings keyed by UniDic lemma.
AUXILIARY_NOTES: dict[str, str] = {
    "ます": "polite (-masu)",
    "た": "past / completed (-ta)",
    "だ": "copula 'is' (da)",
    "です": "polite copula (desu)",
    "ない": "negative (-nai)",
    "ぬ": "classical negative (-nu / -n)",
    "ん": "negative (-n, colloquial)",
    "れる": "passive / potential / honorific (-reru)",
    "られる": "passive / potential / honorific (-rareru)",
    "せる": "causative (-seru)",
    "させる": "causative (-saseru)",
    "たい": "want to (-tai)",
    "たがる": "(someone else) wants to (-tagaru)",
    "う": "volitional 'let's' (-ou)",
    "よう": "volitional 'let's' (-you)",
    "まい": "negative volitional (-mai)",
    "らしい": "seems / apparently (rashii)",
    "そう": "looks like / I heard (sou)",
    "みたい": "seems like (mitai)",
    "べし": "should / must (beshi)",
    "ちゃう": "do completely / regrettably (-chau)",
    "じゃう": "do completely / regrettably (-jau)",
    "てる": "ongoing state (-teru, colloquial -te iru)",
}

# Particles / suffixes / dependent verbs that attach to a preceding verb.
ATTACHED_NOTES: dict[str, str] = {
    "て": "te-form (connective)",
    "で": "te-form (connective)",
    "ば": "conditional 'if' (-ba)",
    "たら": "conditional 'if/when' (-tara)",
    "ながら": "while doing (-nagara)",
    "つつ": "while doing (-tsutsu)",
    "ても": "even if (-temo)",
    "いる": "ongoing / resulting state (-te iru)",
    "ある": "resulting state (-te aru)",
    "しまう": "do completely / regrettably (-te shimau)",
    "おく": "do in advance (-te oku)",
    "くる": "come to / start (-te kuru)",
    "いく": "go on doing (-te iku)",
    "みる": "try doing (-te miru)",
    "くれる": "do for me (-te kureru)",
    "もらう": "have someone do (-te morau)",
    "あげる": "do for someone (-te ageru)",
    "ください": "please do (-te kudasai)",
    "下さる": "please do (-te kudasaru)",
}

# Dependent (補助) verbs that only count as auxiliaries right after a te-form.
TE_DEPENDENT = {"いる", "ある", "しまう", "おく", "くる", "いく", "みる", "くれる", "もらう", "あげる", "下さる", "居る", "来る", "行く", "見る", "置く", "仕舞う", "貰う", "上げる", "呉れる"}

_LEMMA_ALIASES = {"居る": "いる", "来る": "くる", "行く": "いく", "見る": "みる", "置く": "おく", "仕舞う": "しまう", "貰う": "もらう", "上げる": "あげる", "呉れる": "くれる"}

CONJ_FORM_NOTES: dict[str, str] = {
    "未然形": "irrealis stem",
    "連用形": "continuative (masu) stem",
    "終止形": "plain form",
    "連体形": "attributive form",
    "仮定形": "hypothetical (-ba) stem",
    "命令形": "imperative",
    "意志推量形": "volitional",
}


def note_for(lemma: str) -> str | None:
    key = _LEMMA_ALIASES.get(lemma, lemma)
    return AUXILIARY_NOTES.get(key) or ATTACHED_NOTES.get(key)


def conj_form_note(conj_form: str) -> str | None:
    head = conj_form.split("-", 1)[0]
    return CONJ_FORM_NOTES.get(head)
