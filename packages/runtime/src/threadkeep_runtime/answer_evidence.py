"""Conservative checks for a mismatch between a question and a proposed excerpt."""

from __future__ import annotations

import re

from threadkeep_core.models import MemoryRecord

# A shared policy about a topic does not establish an individual's preference.
# Shared notes can still express preferences, and private notes can be terse.
_PERSONAL = re.compile(
    r"\b(?:do i (?:personally )?(?:like|prefer|want|enjoy)|my (?:preferred|favou?rite|preference)"
    r"|saya (?:suka|sukai|pilih)|favorit saya)\b",
    re.I,
)
_PREFERENCE = re.compile(
    r"\b(?:i|me|my|mine|we|our|you|yours?|users?|owners?|personal\w*|prefer\w*|favou?r\w*"
    r"|(?:dis)?likes?|enjoy\w*|wants?|saya|kamu|anda|suka\w*|memilih|favorit)\b",
    re.I,
)
_QUANTITY = re.compile(
    r"\b(?:how (?:many|much|long|often|far|old|tall|wide|deep|heavy)|berapa)\b", re.I
)
# Absence of digits alone is weak evidence. Protect word numbers, intervals,
# relative amounts, exceptions and explicit statements that no limit exists.
_CARDINALS = (
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?"
    r"|millions?|dozens?|single|double|triple|once|twice|pair|couple"
)
_MEASURE = re.compile(
    rf"\d|[$€£¥%]|\b(?:{_CARDINALS}|between|at least"
    r"|half|quarters?|each|every\w*|both|all|few|some|several|many|most|per|about"
    r"|no|not|none|never|free|included|complimentary|unlimited|unrestricted|without|waived"
    r"|unknown|varies|depend\w*|until|before|after|when\w*|always|as|while|immediate\w*|instant\w*"
    r"|indefinite\w*|forever|permanent\w*|continuous\w*|short|long|brief|frequent\w*|sometimes"
    r"|seconds?|minutes?|hours?|days?|weeks?|months?|years?|daily|hourly|weekly|monthly|yearly"
    r"|annually|morning|noon|night|evening|midnight|today|tomorrow|yesterday"
    r"|nol|satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh|setiap|belas|puluh"
    r"|ratus|ribu|juta|gratis|tanpa|tidak|jam|hari|minggu|bulan|tahun)\b",
    re.I,
)


# An elapsed interval may be defined by an event alone ("on receipt").
# Counts are different, but even a count can be qualitative or unbounded.
_COUNT = re.compile(r"\b(?:how many|berapa jumlah)\b", re.I)
_OPEN_COUNT = re.compile(
    r"\b(?:any|either|neither|each|everyone|nobody|limited|variable|unbounded|uncapped"
    r"|multiple|flexible|seluruh|semua|bebas|terbatas)\b",
    re.I,
)


# A schedule such as "before closing" is a time cue, not a count. Keep
# numerical, approximate, unlimited, variable and unknown amounts.
_AMOUNT = re.compile(
    rf"\d|[$€£¥%]|\b(?:{_CARDINALS}|half|quarter|both|all|few|some|several|many|most|per|no|not|none|never"
    r"|free|included|complimentary|unlimited|unrestricted|without|waived|unknown"
    r"|varies|depend\w*|enough|additional|less|more|fewer|discount\w*|cheaper"
    r"|nol|satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh|belas|puluh"
    r"|ratus|ribu|juta|gratis|tanpa|tidak)\b",
    re.I,
)
_AMOUNT_REQUEST = re.compile(r"\b(?:how much|berapa (?:harga|biaya|banyak))\b", re.I)
_DIRECT = re.compile(r"^(?:who|whose|what time|which year)\b", re.I)


def _request(question: str) -> str:
    # Ignore an introduction or a second question that could change the intent.
    if question.count("?") != 1:
        return ""
    return re.split(r"[.!]\s+|[\r\n]+", question.split("?")[0])[-1]


def missing_fact(question: str, note: MemoryRecord, margin: int) -> bool:
    """Reject clear no-answer evidence even for a leading topical match."""
    request = _request(question)
    if not request or margin >= 0:
        return False
    if _COUNT.search(request) or _AMOUNT_REQUEST.search(request):
        return not (_AMOUNT.search(note.content) or _OPEN_COUNT.search(note.content))
    return margin < -10_000 and bool(_DIRECT.search(request))


def incompatible(
    question: str, note: MemoryRecord, margin: int, *, protect_implicit: bool = False
) -> bool:
    """A veto only. Never let an intent match add a result or change its scope."""
    request = _request(question)
    if _PERSONAL.search(request):
        return note.scope == "tenant" and not _PREFERENCE.search(note.content)
    # Don't overrule strong retrieval evidence on the basis of a missing
    # number alone for duration, frequency, price, or distance questions.
    if protect_implicit and (not _COUNT.search(request) or _OPEN_COUNT.search(note.content)):
        return False
    return (
        margin < 0 and _QUANTITY.search(request) is not None and not _MEASURE.search(note.content)
    )


# A duration or opening hour is weak evidence of a price or count.
# Only remove unambiguous time units when testing another type of fact.
_TIME_WORDS = (
    r"[ap]\.?m|seconds?|minutes?|hours?|days?|weeks?|months?|years?"
    r"|jam|detik|menit|hari|minggu|bulan|tahun"
)
_TIME_UNIT = re.compile(rf"\b(?:pukul|{_TIME_WORDS})\b", re.I)
_TIME_VALUE = re.compile(
    rf"\b(?:\d+(?:[:.]\d+)?|{_CARDINALS}|nol|satu|dua|tiga|empat|lima|enam|tujuh|delapan"
    rf"|sembilan|sepuluh|sebelas)[ -]*(?:{_TIME_WORDS})\b",
    re.I,
)
_COUNT_ASK = re.compile(r"\b(?:how many|berapa (?:jumlah|banyak))\b", re.I)
_COST_ASK = re.compile(
    r"\b(?:how much\b.*\b(?:cost\w*|pay\w*|charge\w*|spend|fee|price)|berapa (?:harga|biaya))\b",
    re.I,
)
_COST_HINT = re.compile(
    r"\b(?:cost\w*|pric\w*|fees?|pay\w*|charge\w*|expenses?|gift|complimentary|ceiling|rates?"
    r"|euros?|dollars?|pounds?|cents?|usd|eur|gbp|idr|rupiah|rp|harga|bayar\w*|biaya)\b",
    re.I,
)
# Protect implicit counts, lists, ranges, allowances and unbounded answers.
_COUNT_HINT = re.compile(
    r"[,;/&+]|\b(?:and|dan|any|either|neither|nobody|everyone|limited|variable|unbounded"
    r"|uncapped|multiple|flexible|individual|up to|more|less|fewer|other|different|empty|full"
    r"|setiap|seluruh|semua|bebas|terbatas|masing|seorang|sebuah|sepasang)\b",
    re.I,
)
# A historical date needs independent timing evidence. This check excludes
# questions about relative timing, validity and the duration of an event.
_HISTORICAL_DATE = re.compile(
    r"^(?:when (?:did|was|were)|what year|which year|kapan terakhir)\b", re.I
)
_DIRECT_FACT = re.compile(r"^(?:where|di mana|who|whose|siapa|which|what time)\b", re.I)
_DATE_HINT = re.compile(
    r"\d|\b(?:[a-z]*day\w*|morning|afternoon|evening|week\w*|months?|years?|ago|previous\w*|last|at"
    r"|night|until|earlier|before|after\w*|in|on|since|when|following|upon|during|immediate\w*|once"
    r"|today|yesterday|recent\w*|this|then|now|never|not|unknown|date\w*|spring|summer|autumn|winter"
    r"|january|february|march|april|may|june|july|august|september|october|november|december"
    r"|sejak|setelah|sebelum|ketika|saat|sampai|lalu|tanggal|bulan|tahun|hari|kemarin|pada|belum|tidak)\b",
    re.I,
)


def unsupported_request(
    question: str, text: str, margin: int, *, best: int, agreement: bool
) -> bool:
    """A single direct question can require a different fact from the one in the note."""
    request = _request(question)
    if not request or margin >= 1_000:
        return False
    # A clear competing answer is insufficient to override two independent leaders.
    if margin < -4_000 and best >= 6_000 and not agreement:
        return True
    if margin < -9_000 and _DIRECT_FACT.search(request):
        return True
    if (
        _COUNT_ASK.search(request)
        and not _TIME_UNIT.search(request)
        and not _COUNT_HINT.search(text)
        and not _AMOUNT.search(_TIME_VALUE.sub(" ", text))
    ):
        return True
    if margin < 0 and _COST_ASK.search(request) and not _COST_HINT.search(text):
        return not _AMOUNT.search(_TIME_VALUE.sub(" ", text))
    return (
        margin < -6_000 and bool(_HISTORICAL_DATE.search(request)) and not _DATE_HINT.search(text)
    )


# An extractive reader may give a strongly negative margin to an answer
# without a number, especially when a price is waived or a list is given.
_ZERO_OR_COVERED = re.compile(
    r"\b(?:nothing|nil|none|free|complimentary|gratis|included|waived|covered|exempt\w*"
    r"|pro bono|on the house|at our expense|without (?:payment|charge)|no (?:fee|cost|charge)"
    r"|cuma[- ]cuma|ditanggung|dibebaskan|tanpa (?:ongkos|biaya)|tidak (?:ada|dipungut))\b",
    re.I,
)
_ENUMERATION = re.compile(r"[,;/&+]|\b(?:and|dan|respectively|sebuah|seorang)\b", re.I)


def implicit_quantity(question: str, text: str) -> bool:
    """Do not require a digit or a recoverable span for an implicit amount."""
    request = _request(question)
    if _COUNT_ASK.search(request):
        return bool(_ENUMERATION.search(text) or _ZERO_OR_COVERED.search(text))
    return bool(_AMOUNT_REQUEST.search(request) and _ZERO_OR_COVERED.search(text))


def asks_for_identity_or_place(question: str) -> bool:
    return bool(_DIRECT_FACT.search(_request(question)))


# A service can have a bundled or sponsored price with no currency or digits.
# A price term on a leading result is useful evidence even for an unfamiliar
# way of describing the arrangement.
_BUNDLED = re.compile(
    r"\b(?:termasuk|tercakup|bebas biaya|disubsidi|bundled|sponsor\w*|waiver"
    r"|on us|covered by|covers? (?:the )?(?:cost|charge|fee))\b",
    re.I,
)


def has_cost_evidence(question: str, text: str, *, leader: bool) -> bool:
    request = _request(question)
    return bool(
        _AMOUNT_REQUEST.search(request)
        and (_BUNDLED.search(text) or (leader and _COST_HINT.search(text)))
    )


# Relative directions can answer a location request without sharing nouns
# with it. Use the substantive sentence even if a reminder follows it.
_PLACE_REQUEST = re.compile(
    r"(?:^|[.?!]\s+|\n)(?:where|which (?:area|entrance|exit|room|desk|place|way)"
    r"|di mana|di bagian mana|ke mana|lewat mana)\b",
    re.I,
)
_POSITION = re.compile(
    r"\b(?:behind|inside|in front of|on top of|beside|near(?:by)?|close to|under(?:neath)?"
    r"|below|above|across from|opposite|alongside|next to|between|outside|beyond|adjacent"
    r"|left of|right of|facing|upstairs|downstairs|floor|corner|corridor|lobby|entrance|exit"
    r"|room|hall|street|lane|station|office|reception|at (?:the|our)|in the|on the"
    r"|di (?:samping|depan|belakang|sebelah|bawah|atas|ruang|dalam|luar)|dekat|antara"
    r"|seberang|sepanjang|lantai|pojok|pintu|gedung|kantor)\b",
    re.I,
)


def location_evidence(question: str, text: str) -> bool:
    return bool(_PLACE_REQUEST.search(question) and _POSITION.search(text))


def independent_support(
    question: str, note: MemoryRecord, *, leader: bool, corroborated: bool
) -> bool:
    """Recognize non-extractive answers without using a negative score as a veto."""
    request = _request(question)
    if not request:
        return False
    if _PERSONAL.search(request):
        # The only personal answer may use a synonym for the topic and sit
        # behind several generic passages about it.
        return note.scope == "private" or bool(_PREFERENCE.search(note.content))
    if _COUNT_ASK.search(request) or _AMOUNT_REQUEST.search(request):
        # Physical amounts can be qualitative. A quantity of fuel, for
        # example, can be a full tank. A pickup time alone is insufficient.
        return bool(_COUNT_HINT.search(note.content) or _OPEN_COUNT.search(note.content))
    # A reader trained on English spans can underrate implicit answers and
    # other languages. Require both retrieval methods and one first place.
    return leader and corroborated and not _HISTORICAL_DATE.search(request)


# A permission or availability question can be answered by a restriction.
# The reader frequently finds no extractable span in a negative answer.
_YES_NO = re.compile(
    r"(?:^|[.?!]\s+|\n)(?:is|are|am|do|does|did|could|can|will|would|should|may|was|were"
    r"|have|has|apakah|bisakah|bolehkah|apa boleh|ada|bisa)\b",
    re.I,
)
_CONDITION = re.compile(
    r"\b(?:no|not|never|without|forbidden|unavailable|banned|cannot|only|neither|either"
    r"|must|can|allow\w*|permitted|prevent\w*|unless|except\w*"
    r"|tidak|tanpa|bisa|tak|hanya|boleh|harus|dilarang)\b",
    re.I,
)
_BERAPA = re.compile(r"\bberapa\b", re.I)


def combined_evidence(
    question: str, note: MemoryRecord, margin: int, *, leader: bool
) -> bool | None:
    """Check what fact is requested before comparing competing passages."""
    text = note.content
    if _YES_NO.search(question) and _CONDITION.search(text):
        return True
    if (
        location_evidence(question, text)
        or implicit_quantity(question, text)
        or has_cost_evidence(question, text, leader=leader)
    ):
        return True

    request = _request(question)
    # A quantity can be requested in the first person. Determine the type
    # of answer before treating "saya pilih" as a personal preference.
    amount = _COUNT_ASK.search(request) or _AMOUNT_REQUEST.search(request)
    if amount or _BERAPA.search(question):
        expressed = _COUNT_HINT.search(text) or _AMOUNT.search(text) or _OPEN_COUNT.search(text)
        if amount and not expressed and margin < 0:
            return False
        if expressed and leader:
            return True
    elif _PERSONAL.search(request):
        return note.scope == "private" or bool(_PREFERENCE.search(text))

    if leader:
        return not (
            margin < -6_000 and _HISTORICAL_DATE.search(request) and not _DATE_HINT.search(text)
        )
    return None
