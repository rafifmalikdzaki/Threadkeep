"""Synthetic readers have opposing preferences on the same shared collection.

Each reader prefers one of the first two notes, hides the other and leaves the
third on auto. None of the probe questions is used to select a policy.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    topic: str
    notes: tuple[str, str, str]
    probes: tuple[str, str]


CASES = (
    Scenario(
        "briefing",
        (
            "Start the weekly briefing with upcoming deadlines.",
            "Lead the weekly briefing with risks that need a decision.",
            "The weekly briefing should fit on a single page.",
        ),
        ("What should the weekly briefing look like?", "How do I open the briefing?"),
    ),
    Scenario(
        "chart",
        (
            "Use a bar chart for comparing monthly order totals.",
            "Use a line chart to show changes in monthly orders.",
            "Add a clear chart legend to the monthly order report.",
        ),
        (
            "Which chart should I use for monthly orders?",
            "How should the monthly order chart look?",
        ),
    ),
    Scenario(
        "handoff",
        (
            "Attach the raw measurements to the handoff package.",
            "Include the validated summary in the handoff package.",
            "Store the handoff package with the project documents.",
        ),
        ("How should I prepare the handoff package?", "What belongs in a project handoff?"),
    ),
    Scenario(
        "meetings",
        (
            "Hold project meetings in a conference room.",
            "Join project meetings by video call.",
            "Send meeting agendas for the project the previous day.",
        ),
        ("How do we run project meetings?", "Where should I attend project meetings?"),
    ),
    Scenario(
        "export",
        (
            "For the quarterly export choose a plain CSV file.",
            "Prepare the quarterly export as an Excel workbook.",
            "Use the quarter and year in the quarterly export filename.",
        ),
        ("What format suits the quarterly export?", "How do I save my quarterly export?"),
    ),
    Scenario(
        "notes",
        (
            "Write field notes in short bullet points.",
            "Write field notes as narrative paragraphs.",
            "Date every entry in the field notes.",
        ),
        ("How should I organize my field notes?", "How do I write up field notes?"),
    ),
    Scenario(
        "language",
        (
            "Prepare client updates in English.",
            "Write client updates in Indonesian.",
            "Keep client updates under three hundred words.",
        ),
        (
            "What language should the client update use?",
            "What is my preferred style for client updates?",
        ),
    ),
    Scenario(
        "review",
        (
            "Share code review comments inline on the patch.",
            "Collect code review comments in a single summary.",
            "Keep code review comments limited to actionable changes.",
        ),
        ("How do I send code review comments?", "How should my code review feedback be presented?"),
    ),
)
