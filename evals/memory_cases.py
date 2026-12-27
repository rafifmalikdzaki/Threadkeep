"""Synthetic judgments frozen before tuning. Each partition has distinct workspaces.

Each note has a short ID, scope and body. A query specifies who asks (chat or
shared-only job) and the complete relevant set. Empty sets require abstention.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Workspace:
    name: str
    shared: dict[str, str]
    private: dict[str, str]
    queries: tuple[tuple[str, str, tuple[str, ...]], ...]


TUNING = (
    Workspace(
        "release",
        {
            "report": "Release reports must include the dataset revision.",
            "table": "Put the baseline and candidate scores in a comparison table.",
            "draft": "Send draft release notes for editorial review on Tuesday.",
            "timing": "The deployment calendar closes at noon on Friday.",
            "archive": "Archive raw experiment outputs as compressed files.",
        },
        {"language": "I prefer my release summaries in Indonesian."},
        (
            ("job", "Which dataset detail belongs in the release report?", ("report",)),
            ("job", "How should the baseline and candidate scores be presented?", ("table",)),
            ("chat", "What language do I use for release summaries?", ("language",)),
            (
                "job",
                "Show the comparison table and dataset revision requirements for the release report.",
                ("table", "report"),
            ),
            ("job", "Which language do I prefer for summaries?", ()),
            ("chat", "When should the deployment calendar close?", ("timing",)),
        ),
    ),
    Workspace(
        "studio",
        {
            "logo": "The company logo uses a dark teal wordmark on ivory.",
            "fonts": "Use the approved serif typeface in annual report headings.",
            "files": "Illustrations are exported as SVG files for the design library.",
            "contrast": "The accessibility review checks contrast for every chart.",
            "axis": "Label both chart axes with their units.",
        },
        {"font-size": "I read drafts at eighteen point type."},
        (
            ("chat", "How large do I like the text when reading drafts?", ("font-size",)),
            ("job", "Which colours are used in the company logo?", ("logo",)),
            ("job", "Which file format should illustrators export for the library?", ("files",)),
            ("job", "List contrast checks and chart axis labeling rules.", ("axis", "contrast")),
            ("chat", "What is the emergency hotline number?", ()),
            ("job", "What typeface should annual report headings use?", ("fonts",)),
        ),
    ),
    Workspace(
        "operations",
        {
            "incident": "Incident reports include the affected service and duration.",
            "page": "The overnight escalation contact is the on-call coordinator.",
            "restore": "Restore drills happen on the first Monday of each quarter.",
            "review": "Peer review is needed before editing the incident handbook.",
            "retention": "Archive application logs for thirty days.",
        },
        {"timezone": "Use Singapore local time for my calendar reminders."},
        (
            ("job", "How long are application logs kept?", ("retention",)),
            ("job", "Who handles an overnight escalation?", ("page",)),
            ("chat", "Which timezone do I use for reminders?", ("timezone",)),
            (
                "job",
                "What should an incident report include and who reviews handbook edits?",
                ("incident", "review"),
            ),
            ("chat", "Do we have a pet policy in the office?", ()),
            ("job", "When are the quarterly restore drills?", ("restore",)),
        ),
    ),
    Workspace(
        "writing",
        {
            "voice": "Use active voice and short sentences in tutorials.",
            "references": "Cite original sources in the reference section.",
            "figures": "Place the figure caption below its illustration.",
            "summary": "The executive summary is limited to two paragraphs.",
            "notes": "Keep meeting notes in the shared project notebook.",
        },
        {"layout": "I prefer reading in a single column."},
        (
            ("chat", "What page layout do I like when reading?", ("layout",)),
            ("job", "How many paragraphs may the executive summary contain?", ("summary",)),
            ("job", "Where does the figure caption go?", ("figures",)),
            (
                "job",
                "What are the tutorial writing and reference citation rules?",
                ("voice", "references"),
            ),
            ("chat", "What is the train fare to the airport?", ()),
            ("chat", "Where can I find the notes from our meeting?", ("notes",)),
        ),
    ),
)


HOLDOUT = (
    Workspace(
        "fieldwork",
        {
            "temperature": "Record weather station temperatures in Celsius.",
            "coordinates": "Site coordinates should use decimal degrees.",
            "rain": "Rainfall totals use millimetres for every weather station.",
            "clock": "Log observation times in UTC.",
            "instrument": "Check the field instrument calibration every seven days.",
        },
        {"route": "I prefer traveling to observation sites by train."},
        (
            ("job", "Which unit should I use for weather station temperatures?", ("temperature",)),
            ("job", "What is the required format for site coordinates?", ("coordinates",)),
            ("chat", "How do I like to get to the observation sites?", ("route",)),
            (
                "job",
                "Give me the units for rain totals and temperature readings.",
                ("rain", "temperature"),
            ),
            ("job", "What transport do I prefer when traveling to sites?", ()),
            ("job", "How frequently do we check field instrument calibration?", ("instrument",)),
        ),
    ),
    Workspace(
        "course",
        {
            "lab": "The practical lab meets on Wednesday afternoon.",
            "submission": "Upload assignments as a single PDF document.",
            "deadline": "The weekly assignment deadline is Sunday at noon.",
            "library": "Students may renew library books twice.",
            "materials": "Each student needs a notebook and a pencil for the lab.",
        },
        {"seat": "I like to sit near the front of the lecture hall."},
        (
            ("chat", "Where do I usually sit during lectures?", ("seat",)),
            ("job", "What file type is required for assignment submissions?", ("submission",)),
            ("chat", "When is the weekly assignment due?", ("deadline",)),
            (
                "job",
                "When does the practical lab meet and what materials do students need?",
                ("lab", "materials"),
            ),
            ("chat", "How much does the swimming pool cost?", ()),
            ("job", "How many times can library books be renewed?", ("library",)),
        ),
    ),
    Workspace(
        "podcast",
        {
            "master": "Export the final podcast master in WAV format.",
            "mix": "Keep background music quieter than the interview dialogue.",
            "cover": "Episode artwork uses a square cover image.",
            "archive": "Keep the original interview recordings on the archive drive.",
            "show": "The show notes include chapter timestamps and guest names.",
        },
        {"monitor": "I listen to rough cuts using headphones."},
        (
            ("job", "Which format should the final audio master use?", ("master",)),
            ("job", "Where do original interview recordings belong?", ("archive",)),
            ("chat", "How do I listen to rough edits?", ("monitor",)),
            ("job", "List the episode cover image and show notes requirements.", ("cover", "show")),
            ("chat", "When does the bakery close on weekends?", ()),
            ("job", "How loud should music be compared with interview dialogue?", ("mix",)),
        ),
    ),
    Workspace(
        "travel",
        {
            "receipts": "Expense claims must include itemized receipts.",
            "rail": "Reserve rail tickets at least two weeks before departure.",
            "hotel": "Hotel reservations are made through the travel desk.",
            "currency": "Record reimbursement amounts in the local currency.",
            "itinerary": "Share the trip itinerary with the event coordinator.",
        },
        {"meal": "I choose vegetarian food during flights."},
        (
            ("job", "How far ahead should we reserve train tickets?", ("rail",)),
            ("chat", "What meals do I like on airplanes?", ("meal",)),
            ("job", "Who arranges hotel reservations?", ("hotel",)),
            (
                "job",
                "Which receipts and currency should be used for expense reimbursement?",
                ("receipts", "currency"),
            ),
            ("chat", "How many people are in the hiring pipeline?", ()),
            ("job", "Who needs the trip itinerary?", ("itinerary",)),
        ),
    ),
)
