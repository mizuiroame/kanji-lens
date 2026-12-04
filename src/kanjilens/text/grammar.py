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

# Suffixes after a name or a noun (接尾辞): how someone is spoken of. Only read as here: 読み方 (かた),
# 史上 (じょう) or 一等 (とう) are no such suffix.
_SAMA = "very respectful 'Mr/Ms', lord, lady (-sama)"
_KUN = "familiar, to a boy or a junior (-kun)"
_DONO = "formal, old-fashioned 'Sir' (-dono)"
_TACHI = "plural: and the others (-tachi)"
_DOMO = "plural, humble or scornful (-domo)"
_RA = "plural, casual (-ra)"
_GATA = "plural, respectful (-gata)"
SUFFIX_NOTES: dict[tuple[str, str], str] = {  # (as written, reading in hiragana)
    ("様", "さま"): _SAMA, ("さま", "さま"): _SAMA,
    ("さん", "さん"): "polite 'Mr/Ms' (-san)",
    ("君", "くん"): _KUN, ("くん", "くん"): _KUN,
    ("ちゃん", "ちゃん"): "affectionate, to a child or a close friend (-chan)",
    ("殿", "どの"): _DONO, ("どの", "どの"): _DONO,
    ("殿", "でん"): _DONO,  # the tokenizer's reading in 勇者殿, 王殿: a palace (神殿) is one word, not a suffix
    ("上", "うえ"): "respectful, for one's own parents (-ue)",
    ("氏", "し"): "formal 'Mr/Ms', in writing (-shi)",
    ("たち", "たち"): _TACHI, ("達", "たち"): _TACHI,
    ("ども", "ども"): _DOMO, ("共", "ども"): _DOMO,
    ("ら", "ら"): _RA, ("等", "ら"): _RA,
    ("方", "がた"): _GATA, ("がた", "がた"): _GATA,
}

# Particles on their own, by how they are written; "surface:pos2" when one particle does two jobs.
PARTICLE_NOTES: dict[str, str] = {
    "は": "topic: 'as for …' (wa)",
    "が": "subject: who or what does it, often new information (ga)",
    "が:接続助詞": "'but', 'and' between two clauses (ga)",
    "を": "direct object: what is acted on (o)",
    "に": "to, at, in; a time; who receives or does it to you (ni)",
    "で": "where it happens; by means of, with; because of (de)",
    "へ": "towards (e)",
    "と": "and (a full list); with; quoting what is said or thought (to)",
    "と:接続助詞": "when, whenever; if (to)",
    "も": "also, too; even (mo)",
    "の": "of, 's: ties a noun to the next (no)",
    "の:準体助詞": "the one, the thing; makes the clause before it a noun (no)",
    "の:終助詞": "soft question or explanation, often women's or children's speech (no)",
    "から": "from; because (kara)",
    "まで": "until, as far as (made)",
    "より": "than; from (yori)",
    "や": "and (one of a few, not a full list) (ya)",
    "か": "question: spoken '?'; 'or' between two things (ka)",
    "ね": "seeking agreement: 'right?', 'isn't it?' (ne)",
    "よ": "telling something new, with conviction: 'you know', 'I tell you' (yo)",
    "な": "after a plain verb, 'don't!'; at the end, emphasis or seeking agreement, casual and mostly men's (na)",
    "ぞ": "strong assertion or warning, rough, men's speech (zo)",
    "ぜ": "light, rough emphasis, men's speech (ze)",
    "さ": "casual emphasis, 'you see' (sa)",
    "わ": "soft emphasis, mostly women's speech (in western Japan anyone's) (wa)",
    "かしら": "'I wonder', mostly women's speech (kashira)",
    "かな": "'I wonder' (kana)",
    "のか": "plain question asking for an explanation: 'so it's that …?', blunt, mostly men's (no ka)",
    "のかな": "'I wonder if it's that …' (no kana)",
    "のよ": "explaining with conviction, women's speech (no yo)",
    "のね": "'so it's that …', confirming what one sees, soft (no ne)",
    "よね": "'right?', checking that the other agrees (yo ne)",
    "わよ": "telling with conviction, women's speech (wa yo)",
    "わね": "seeking agreement softly, women's speech (wa ne)",
    "ので": "because, since (non-de)",
    "のに": "although, even though; 'if only' (no ni)",
    "けど": "but, although; softens what was said (kedo)",
    "けれど": "but, although (keredo)",
    "けれども": "but, although (keredomo)",
    "し": "and what's more; giving reasons (shi)",
    "って": "casual quote: 'they say', 'you mean' (tte)",
    "だけ": "only, just (dake)",
    "しか": "only, nothing but (with a negative verb) (shika)",
    "ばかり": "only, nothing but; just did (bakari)",
    "ほど": "to the extent of, about (hodo)",
    "くらい": "about, at least (kurai)",
    "ぐらい": "about, at least (gurai)",
    "など": "and so on, such as (nado)",
    "でも": "even; or something (demo)",
    "こそ": "it is precisely … (koso)",
    "さえ": "even (sae)",
    "なら": "if it's …, as for (nara)",
}


def particle_note(surface: str, pos2: str = "") -> str | None:
    return PARTICLE_NOTES.get(f"{surface}:{pos2}") or PARTICLE_NOTES.get(surface)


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


def suffix_note(surface: str, reading: str) -> str | None:
    """``reading`` in hiragana."""
    return SUFFIX_NOTES.get((surface, reading))


def conj_form_note(conj_form: str) -> str | None:
    head = conj_form.split("-", 1)[0]
    return CONJ_FORM_NOTES.get(head)
