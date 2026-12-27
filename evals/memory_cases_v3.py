"""Final release suite. Prior exploratory benchmarks are now regression cases.

The held-out workspaces exercise research and operations support. There are no
query, label or note overrides. Version a new split before modifying a candidate
in response to any results on these workspaces.
"""

from evals.memory_cases import Workspace
from evals.memory_cases_v2 import HOLDOUT as RETIRED
from evals.memory_cases_v2 import TUNING as PREVIOUS

TUNING = PREVIOUS + RETIRED

HOLDOUT = (
    Workspace(
        "agreement",
        {
            "scope": "Double annotate one fifth of the evaluation examples.",
            "disputes": "A third reviewer resolves label disputes.",
            "pilot": "Use ten practice examples before beginning annotation.",
            "names": "Replace contributor names with participant codes in exports.",
            "metric": "Report agreement with Cohen's kappa.",
            "version": "The current annotation handbook is revision R19.",
            "cancel": "Withdrawn examples are excluded from all future reviews.",
        },
        {"personal": "I prefer to review examples with the text enlarged."},
        (
            ("job", "Which agreement metric should the report include?", ("metric",)),
            (
                "chat",
                "How many trial items do people do before starting the real work?",
                ("pilot",),
            ),
            ("job", "Who settles disagreements between labelers?", ("disputes",)),
            ("chat", "Do I like small print for reviewing examples?", ("personal",)),
            (
                "job",
                "Remind me how to handle withdrawn examples and contributor names.",
                ("cancel", "names"),
            ),
            (
                "job",
                "I need the handbook revision, double annotation fraction and agreement metric.",
                ("version", "scope", "metric"),
            ),
            ("job", "What is R19?", ("version",)),
            (
                "chat",
                "Tell me the dispute policy and what to put in place of people's names.",
                ("disputes", "names"),
            ),
            ("job", "Which text size do I prefer when reviewing examples?", ()),
            ("chat", "How long should each annotation take?", ()),
        ),
    ),
    Workspace(
        "automation",
        {
            "workflows": "Schedule maintenance workflows on the last Sunday of the month.",
            "timeout": "Abandon stale workflow leases after fifteen minutes.",
            "review": "Human review is required before sending messages outside the team.",
            "channel": "Deliver internal notifications to the engineering inbox.",
            "incident": "Flag duplicate delivery as an incident for the duty engineer.",
            "idempotency": "Key every message by its unique operation identifier.",
            "receipt": "Store the provider receipt alongside the message identifier.",
        },
        {"daily": "I prefer a short morning recap of paused workflows."},
        (
            ("job", "How long is a workflow lease valid?", ("timeout",)),
            ("job", "When does regular upkeep run?", ("workflows",)),
            ("chat", "What kind of summary do I want for paused workflows?", ("daily",)),
            ("job", "Where should internal notifications be delivered?", ("channel",)),
            (
                "chat",
                "Who handles repeated deliveries, and where do we save proof of delivery?",
                ("incident", "receipt"),
            ),
            (
                "job",
                "Describe external message review, operation identifiers, and provider receipts.",
                ("review", "idempotency", "receipt"),
            ),
            ("job", "Do we need someone to approve sending to another organization?", ("review",)),
            ("job", "What is the procedure for duplicate delivery?", ("incident",)),
            ("job", "Do I want updates about paused work at night?", ()),
            ("chat", "How much is charged for each message?", ()),
        ),
    ),
    Workspace(
        "compute",
        {
            "large": "Queue long training runs on the four accelerator nodes.",
            "lease": "Release idle compute reservations after thirty minutes.",
            "storage": "Scratch storage is cleared at the end of each week.",
            "interactive": "Use the small partition for interactive notebooks.",
            "quota": "Compute allocations reset at the start of each quarter.",
            "files": "Keep exported weights in the durable model registry.",
            "images": "The approved worker image is tagged river-115.",
        },
        {"view": "I prefer utilization charts with separate lines for each device."},
        (
            ("job", "Where should we submit long training runs?", ("large",)),
            ("job", "Which partition should I choose for interactive notebooks?", ("interactive",)),
            (
                "chat",
                "Do I like one line per device or an average on utilization charts?",
                ("view",),
            ),
            ("job", "How often do unused reservations expire?", ("lease",)),
            (
                "job",
                "What happens to scratch storage and where do I save trained models permanently?",
                ("storage", "files"),
            ),
            (
                "job",
                "I need the approved worker image, allocation reset date and idle reservation limit.",
                ("images", "quota", "lease"),
            ),
            ("job", "Is river-115 the right tag?", ("images",)),
            ("chat", "What is the renewal cycle for our share of processing time?", ("quota",)),
            ("job", "How do I like to see device usage?", ()),
            ("chat", "Is it possible to request more memory per node?", ()),
        ),
    ),
    Workspace(
        "sensor",
        {
            "calibration": "Zero the load cell before every batch.",
            "sampling": "The sensor logger takes twenty readings a second.",
            "stream": "Write raw sensor readings to partition delta.",
            "units": "Report the measured mass in grams.",
            "reject": "Reject samples flagged as saturated by the logger.",
            "stop": "Pause the acquisition when a sensor loses power.",
            "end": "At completion store a checksum with the measurement file.",
        },
        {"plots": "Saya memilih grafik dengan garis biru untuk data sensor."},
        (
            ("job", "How many readings are captured each second?", ("sampling",)),
            ("job", "What is the required unit for measured mass?", ("units",)),
            ("chat", "Warna garis apa yang saya pilih untuk grafik sensor?", ("plots",)),
            ("job", "Where do the unprocessed measurements go?", ("stream",)),
            (
                "chat",
                "When should I zero the load cell and stop data capture?",
                ("calibration", "stop"),
            ),
            (
                "job",
                "List the sampling frequency, saturated sample rule and measurement file checksum requirement.",
                ("sampling", "reject", "end"),
            ),
            ("job", "How should we respond to a sensor power failure?", ("stop",)),
            ("job", "What goes into the delta partition?", ("stream",)),
            ("job", "Which color do I prefer for plots of sensor readings?", ()),
            ("chat", "Who manufactures the sensors?", ()),
        ),
    ),
    Workspace(
        "procurement",
        {
            "quotes": "Collect at least two quotes for equipment purchases.",
            "approver": "The department lead authorizes orders above the spending limit.",
            "parts": "Replacement parts use order prefix AX49.",
            "tax": "Present taxes separately in the purchase summary.",
            "deadline": "Submit the supplier checklist by Thursday afternoon.",
            "warranty": "Keep warranty certificates in the equipment register.",
            "returns": "A return request must include the serial number.",
        },
        {"list": "I prefer a side by side comparison when selecting suppliers."},
        (
            ("job", "How many quotes are needed for new equipment?", ("quotes",)),
            ("job", "Who can sign off on an order that exceeds our budget?", ("approver",)),
            ("chat", "How do I like to compare potential vendors?", ("list",)),
            ("job", "Which orders start with AX49?", ("parts",)),
            (
                "job",
                "When is the supplier checklist due and where do the warranty certificates go?",
                ("deadline", "warranty"),
            ),
            (
                "job",
                "Summarize purchase taxes, equipment quotes and authorization for expensive orders.",
                ("tax", "quotes", "approver"),
            ),
            ("chat", "What detail is needed to send an item back?", ("returns",)),
            ("job", "Do taxes have their own line?", ("tax",)),
            ("job", "What arrangement of supplier information do I like?", ()),
            ("chat", "What is the exact spending limit?", ()),
        ),
    ),
    Workspace(
        "data_quality",
        {
            "nulls": "Mark missing observations with a null value.",
            "duplicates": "Deduplicate records by customer identifier and event time.",
            "export": "Deliver validated records as Parquet files.",
            "naming": "Column names must be lowercase with underscores.",
            "rejects": "Write malformed rows to the quarantine table.",
            "refresh": "Refresh the daily dataset at 03:00 UTC.",
            "schema": "Validate all incoming files against schema Juniper7.",
        },
        {"report": "I like to see data quality issues sorted by severity."},
        (
            ("job", "How should we represent an absent observation?", ("nulls",)),
            ("job", "How do we name columns?", ("naming",)),
            ("chat", "Which issue ordering do I prefer for data quality reports?", ("report",)),
            ("job", "What goes to the quarantine table?", ("rejects",)),
            (
                "job",
                "What is our export format and how do we detect duplicate records?",
                ("export", "duplicates"),
            ),
            (
                "job",
                "Tell me the dataset refresh time, input schema and policy for malformed rows.",
                ("refresh", "schema", "rejects"),
            ),
            ("job", "What is Juniper7 used for?", ("schema",)),
            ("chat", "Which fields identify repeated events?", ("duplicates",)),
            ("job", "What order do I like for issue lists?", ()),
            ("chat", "Which country provides most of our customers?", ()),
        ),
    ),
    Workspace(
        "handover",
        {
            "intro": "Begin each handover with unresolved blockers.",
            "links": "Link the last successful run in the handover document.",
            "access": "New maintainers request access from the workspace owner.",
            "contacts": "List an emergency contact for every service.",
            "archive": "Archive previous handovers under the project year.",
            "next": "Assign each follow-up task to a named owner.",
            "diagrams": "Include the dependency diagram as a separate attachment.",
        },
        {"language": "I want handover summaries in plain English."},
        (
            ("job", "What comes first in a handover?", ("intro",)),
            ("job", "What belongs in a separate attachment?", ("diagrams",)),
            ("chat", "What language do I prefer for a handover summary?", ("language",)),
            ("job", "Who grants permission for someone taking over?", ("access",)),
            ("job", "What do I need to link and where do old handovers go?", ("links", "archive")),
            (
                "job",
                "Give me the requirements for follow-up assignments, service emergency contacts and the dependency diagram.",
                ("next", "contacts", "diagrams"),
            ),
            ("chat", "How should I organize earlier transition documents?", ("archive",)),
            ("job", "What should we add about the last successful run?", ("links",)),
            ("job", "Do I like technical jargon in the transition summary?", ()),
            ("chat", "When is the incoming maintainer's first day?", ()),
        ),
    ),
    Workspace(
        "support",
        {
            "ack": "Acknowledge new support tickets within four hours.",
            "triage": "Prioritize issues affecting multiple workspaces.",
            "routing": "Route billing requests to team Copper.",
            "attachments": "Use only redacted screenshots in support tickets.",
            "status": "Post updates to the incident page every hour.",
            "resolve": "Close requests after confirmation from the customer.",
            "survey": "Send a satisfaction survey after resolution.",
        },
        {"style": "I like concise responses with numbered instructions."},
        (
            ("job", "When must a new ticket be acknowledged?", ("ack",)),
            ("job", "Which issues should we handle first?", ("triage",)),
            ("chat", "How do I like instructions presented in a response?", ("style",)),
            ("job", "What goes to team Copper?", ("routing",)),
            (
                "job",
                "How often do we update the incident page and who handles payment questions?",
                ("status", "routing"),
            ),
            (
                "job",
                "Explain our screenshot restrictions, request closure and satisfaction survey rules.",
                ("attachments", "resolve", "survey"),
            ),
            ("job", "What must happen before we close a ticket?", ("resolve",)),
            ("chat", "Can I include images of my screen in a support ticket?", ("attachments",)),
            ("job", "Which style of reply do I personally prefer?", ()),
            ("chat", "Is customer support available on holidays?", ()),
        ),
    ),
)
