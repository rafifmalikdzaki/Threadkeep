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
