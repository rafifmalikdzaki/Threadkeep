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
_MEASURE = re.compile(
    r"\d|[$€£¥%]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?"
    r"|millions?|dozens?|single|double|triple|once|twice|pair|couple|between|at least"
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


def incompatible(question: str, note: MemoryRecord, margin: int) -> bool:
    """A veto only. Never let an intent match add a result or change its scope."""
    if question.count("?") != 1:
        return False
    # Don't treat a preference or a number in an introductory sentence as a request.
    request = re.split(r"[.!]\s+|[\r\n]+", question.split("?")[0])[-1]
    if _PERSONAL.search(request):
        return note.scope == "tenant" and not _PREFERENCE.search(note.content)
    return (
        margin < 0 and _QUANTITY.search(request) is not None and not _MEASURE.search(note.content)
    )
