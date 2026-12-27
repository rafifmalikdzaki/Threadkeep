"""Version 2 retires both v1 partitions into development. All test topics here are new."""

from evals.memory_cases import HOLDOUT as RETIRED
from evals.memory_cases import TUNING as ORIGINAL
from evals.memory_cases import Workspace

TUNING = (
    ORIGINAL
    + RETIRED
    + (
        Workspace(
            "catalog",
            {
                "pricing": "Put product prices in the public catalog in euros.",
                "stock": "Update stock counts in the catalog every Monday.",
                "images": "Each product needs two photographs with a neutral background.",
                "pickup": "Customers can collect orders at the west entrance.",
                "policy": "Unused products can be returned up to thirty days after delivery.",
                "changes": "The editor signs off on all changes to the online catalog.",
            },
            {"newsletter": "I read store updates by email on Fridays."},
            (
                ("job", "What currency do we use for product prices?", ("pricing",)),
                ("chat", "How do I get my weekly shop news?", ("newsletter",)),
                (
                    "job",
                    "What are the catalog rules for product prices, stock counts and photographs?",
                    ("pricing", "stock", "images"),
                ),
                (
                    "job",
                    "Tell me where to pick things up and how long people have to send them back.",
                    ("pickup", "policy"),
                ),
                ("chat", "What are the store opening hours?", ()),
                ("job", "Who approves a new version of the online list?", ("changes",)),
            ),
        ),
        Workspace(
            "engineering",
            {
                "runner": "Worker timeouts are set to 45 seconds.",
                "queue": "Background jobs run on queue KESTREL-9.",
                "release": "Use build BR-221 when deploying the worker.",
                "debug": "For debugging always attach the run identifier to a support ticket.",
                "backup": "Back up the job database to offline storage every night.",
                "network": "Only the internal network can access the dashboards.",
            },
            {"terminal": "I prefer a dark terminal with larger text."},
            (
                ("job", "Find KESTREL-9 and BR-221.", ("queue", "release")),
                ("chat", "Do I want a bright shell or the opposite?", ("terminal",)),
                (
                    "job",
                    "List the worker timeouts, build and queue used for background jobs.",
                    ("runner", "release", "queue"),
                ),
                (
                    "job",
                    "Where can I open dashboards and what should I include when asking for help?",
                    ("network", "debug"),
                ),
                ("job", "Which terminal appearance do I prefer?", ()),
                ("job", "What is our job database backup frequency?", ("backup",)),
            ),
        ),
        Workspace(
            "venue",
            {
                "key": "Spare auditorium keys are kept in the security office.",
                "chairs": "The auditorium seats 180 guests.",
                "stage": "Test the stage lighting before rehearsals.",
                "microphone": "After each show return microphones to the equipment locker.",
                "screen": "The projector accepts HDMI input.",
                "greenroom": "The dressing room is two doors past the ticket booth.",
            },
            {"sound": "My preferred listening position is beside the mixing console."},
            (
                ("job", "How many people fit inside the hall?", ("chairs",)),
                ("chat", "Where do I like to stand when I listen?", ("sound",)),
                (
                    "job",
                    "Summarize the projector input, stage lighting test and microphone return instructions.",
                    ("screen", "stage", "microphone"),
                ),
                (
                    "job",
                    "Where is the dressing room and who has a way to unlock the hall?",
                    ("greenroom", "key"),
                ),
                ("chat", "Can guests bring pets?", ()),
                ("job", "How do we hook up a laptop for a presentation?", ("screen",)),
            ),
        ),
        Workspace(
            "library",
            {
                "lost": "File lost property at the main service desk.",
                "hours": "The reading room closes at 18:00 on weekdays.",
                "research": "Researchers must reserve the manuscript collection online.",
                "scans": "The library scanner produces TIFF files.",
                "access": "Archive access requires a valid researcher card.",
                "loan": "Visitors can borrow four books for ten days.",
            },
            {"reader": "I need large print editions of novels."},
            (
                ("job", "How long can visitors borrow books?", ("loan",)),
                ("chat", "What type of fiction works for my eyesight?", ("reader",)),
                (
                    "job",
                    "List the archive access, manuscript reservation and reading room closing rules.",
                    ("access", "research", "hours"),
                ),
                (
                    "job",
                    "What files does the scanner produce and where should I report a missing umbrella?",
                    ("scans", "lost"),
                ),
                ("job", "Can you tell me about public transport nearby?", ()),
                ("chat", "Do I have to book old handwritten texts in advance?", ("research",)),
            ),
        ),
    )
)


HOLDOUT = (
    Workspace(
        "experiments",
        {
            "split": "Evaluate the validation fold using the frozen patient split.",
            "seed": "Use training seed 1327 for reproducible experiments.",
            "naming": "Experiment names include the dataset slug and architecture.",
            "artifacts": "Store the best checkpoint under the run identifier.",
            "metric": "Rank models by validation macro F1.",
            "publish": "Upload the evaluation plots in SVG format.",
            "baseline": "Compare with baseline run LARCH42 before approving a model.",
        },
        {"digest": "I want a weekly digest of failed experiments grouped by cause."},
        (
            ("job", "Which seed makes training repeatable?", ("seed",)),
            ("job", "What goes in experiment names?", ("naming",)),
            ("chat", "How should I get a summary of what went wrong in my trials?", ("digest",)),
            (
                "job",
                "Which validation metric and patient split should we use?",
                ("metric", "split"),
            ),
            (
                "job",
                "Describe the checkpoint location, evaluation plots format, and required baseline run.",
                ("artifacts", "publish", "baseline"),
            ),
            ("job", "Find LARCH42.", ("baseline",)),
            ("job", "When should I receive a personal summary of failed experiments?", ()),
            ("chat", "How many GPUs do we have available?", ()),
        ),
    ),
    Workspace(
        "museum",
        {
            "tour": "Guided exhibition tours begin at the east staircase.",
            "bags": "Large bags must be left in the cloakroom.",
            "cafe": "The cafe serves lunch until 14:00.",
            "transport": "Take bus number 86 to reach the gallery.",
            "tickets": "Group tickets require a booking at least three days ahead.",
            "maps": "Floor plans are available at the front desk.",
            "art": "Flash photography is prohibited in the painting exhibition.",
        },
        {"favorite": "I like to visit the sculpture garden first."},
        (
            ("job", "Where should I join a guided tour?", ("tour",)),
            ("job", "How can I get there on public transit?", ("transport",)),
            ("chat", "Which area do I visit before the rest of the museum?", ("favorite",)),
            ("chat", "Where do bags belong and how do I get a map?", ("bags", "maps")),
            (
                "job",
                "Summarize group tickets, guided tours and flash photography rules.",
                ("tickets", "tour", "art"),
            ),
            ("chat", "When does the cafe stop serving lunch?", ("cafe",)),
            ("job", "Whose paintings are on display?", ()),
            ("chat", "Is there a shuttle to the central train station?", ()),
        ),
    ),
    Workspace(
        "farm",
        {
            "north": "The north field uses drip irrigation.",
            "south": "Plant barley in the south field in April.",
            "gates": "Lock the western gate when leaving the farm.",
            "reports": "Record crop yields in kilograms per hectare.",
            "delivery": "Fresh produce deliveries leave the barn by 6 am.",
            "chiller": "The cold storage room is in the blue shed.",
            "containers": "Stack empty harvest baskets near the greenhouse.",
        },
        {"contact": "I prefer to receive farm updates by text message."},
        (
            ("job", "How do we water the northern plot?", ("north",)),
            ("job", "Which month is used for planting barley?", ("south",)),
            ("chat", "How do I want farm news delivered?", ("contact",)),
            (
                "job",
                "Where is the cold storage room and where are empty baskets kept?",
                ("chiller", "containers"),
            ),
            (
                "job",
                "What are the crop yield units, fresh produce delivery time and western gate procedure?",
                ("reports", "delivery", "gates"),
            ),
            ("job", "Where do the vegetables leave from early in the morning?", ("delivery",)),
            ("chat", "How many workers are employed on the farm?", ()),
            ("job", "Which method do I like for receiving news?", ()),
        ),
    ),
    Workspace(
        "localization",
        {
            "terms": "The product glossary is maintained in a shared spreadsheet.",
            "date": "Use day-month-year order in Indonesian date labels.",
            "regions": "Ship language packs for Indonesia and Malaysia together.",
            "currency": "Display rupiah amounts without fractional digits.",
            "quality": "A second translator reviews each completed language pack.",
            "layout": "Leave room for text expansion in narrow dialog boxes.",
            "format": "Export translation strings as UTF-8 JSON.",
        },
        {"summary": "Saya lebih suka ringkasan dalam bahasa Indonesia."},
        (
            (
                "job",
                "Which format and encoding do we use to export translation strings?",
                ("format",),
            ),
            ("chat", "Who double-checks a finished translation?", ("quality",)),
            ("chat", "Bahasa apa yang saya suka untuk ringkasan?", ("summary",)),
            (
                "job",
                "What are our rules for rupiah amounts and Indonesian date labels?",
                ("currency", "date"),
            ),
            (
                "job",
                "Tell me about the product glossary, dialog boxes and language packs for Malaysia.",
                ("terms", "layout", "regions"),
            ),
            ("chat", "Where are terms defined for the product?", ("terms",)),
            ("job", "What is my preferred summary language?", ()),
            ("chat", "When did we add Swedish?", ()),
        ),
    ),
    Workspace(
        "distribution",
        {
            "carrier": "Use the courier service for overnight shipments.",
            "label": "Include a barcode on every shipping label.",
            "track": "Store tracking numbers in the order ledger.",
            "box": "Electronics are shipped in padded boxes.",
            "code": "Route inventory with code P-194 to warehouse two.",
            "pallet": "No more than twenty boxes may be placed on a pallet.",
            "intake": "Inbound deliveries are received between seven and nine.",
        },
        {"alerts": "I want delivery exceptions collected in a daily email."},
        (
            ("job", "Which service handles next-day shipping?", ("carrier",)),
            ("chat", "What goes on the shipping label?", ("label",)),
            ("chat", "How should I be notified when a parcel is delayed?", ("alerts",)),
            (
                "job",
                "Which warehouse gets P-194 and when are inbound deliveries received?",
                ("code", "intake"),
            ),
            (
                "job",
                "List the tracking number location, packaging for electronics and pallet box limit.",
                ("track", "box", "pallet"),
            ),
            ("job", "How many cartons fit on one pallet?", ("pallet",)),
            ("job", "When will I receive my delivery exceptions email?", ()),
            ("chat", "How much is shipping to Canada?", ()),
        ),
    ),
    Workspace(
        "community",
        {
            "events": "The community forum meets every second Saturday.",
            "topics": "Submit agenda items to the chair one week in advance.",
            "minutes": "Publish the meeting minutes on the public notice board.",
            "rules": "Speakers are limited to three minutes each.",
            "translation": "Volunteer interpreters wear green badges.",
            "child": "The playroom next to reception opens during the forum.",
            "sign": "Collect volunteer sign-up sheets in the main hall.",
        },
        {"activity": "I enjoy helping with neighborhood cleanup projects."},
        (
            ("chat", "How often does the community forum meet?", ("events",)),
            ("job", "Who should receive agenda proposals?", ("topics",)),
            ("chat", "What kind of local volunteering do I enjoy?", ("activity",)),
            (
                "job",
                "How do I recognize interpreters and find the playroom?",
                ("translation", "child"),
            ),
            (
                "job",
                "What are the speaker time limit, meeting minutes location and sign-up sheet collection point?",
                ("rules", "minutes", "sign"),
            ),
            ("job", "How can I tell who provides language assistance?", ("translation",)),
            ("chat", "Are refreshments provided at meetings?", ()),
            ("job", "What neighborhood project do I like?", ()),
        ),
    ),
    Workspace(
        "observatory",
        {
            "focus": "Calibrate telescope focus before the first exposure.",
            "camera": "Use camera C-18 for wide field images.",
            "times": "Stargazing sessions start at sunset on clear nights.",
            "log": "Include the exposure duration in the image log.",
            "visitor": "Visitors enter the dome via the south ramp.",
            "lamps": "Use red lamps inside the dome to protect night vision.",
            "weather": "Wind measurements are taken on the roof.",
        },
        {"series": "I collect pictures of Saturn and its rings."},
        (
            ("job", "Which camera is for wide field photos?", ("camera",)),
            ("job", "When does stargazing begin?", ("times",)),
            ("chat", "Which planet do I like to photograph?", ("series",)),
            (
                "job",
                "Where do visitors enter the dome and what color lamps are allowed?",
                ("visitor", "lamps"),
            ),
            (
                "job",
                "Explain the telescope focus calibration, image log, and wind measurement location.",
                ("focus", "log", "weather"),
            ),
            ("job", "Why is the lighting red?", ("lamps",)),
            ("job", "What magnification does this telescope have?", ()),
            ("chat", "Will it rain this afternoon?", ()),
        ),
    ),
    Workspace(
        "contest",
        {
            "classes": "The robotics competition has junior and senior divisions.",
            "starts": "Each round starts with a sound signal.",
            "clock": "Teams have four minutes to finish the course.",
            "judges": "Three judges inspect each robot before the round.",
            "scores": "The final score combines speed and accuracy.",
            "teams": "Each team can register up to five students.",
            "station": "Collect spare parts at the blue repair station.",
        },
        {"role": "I prefer helping new participants as a mentor."},
        (
            ("job", "How many students are allowed on each team?", ("teams",)),
            ("job", "What factors are used for scoring?", ("scores",)),
            ("chat", "What would I enjoy doing for beginners?", ("role",)),
            (
                "job",
                "How is the start of each round marked and how long do teams have?",
                ("starts", "clock"),
            ),
            (
                "job",
                "Describe competition divisions, robot inspections by judges and where to collect spare parts.",
                ("classes", "judges", "station"),
            ),
            ("chat", "Where can I get replacement components?", ("station",)),
            ("chat", "How large is the prize?", ()),
            ("job", "How do I like to help first-time contestants?", ()),
        ),
    ),
)
