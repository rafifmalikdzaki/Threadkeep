"""Sixth trial. Freeze these new workspaces before fitting the next policy.

Include topical near misses, implicit amounts, paraphrases with prior context,
shared and private preferences, and multi-note requests. All text is synthetic.
"""

from evals.memory_cases import Workspace
from evals.memory_cases_v5 import HOLDOUT as RETIRED
from evals.memory_cases_v5 import TUNING as PREVIOUS

TUNING = PREVIOUS + RETIRED

HOLDOUT = (
    Workspace(
        "picture_desk",
        {
            "credit": "Photo credits use the photographer's full name followed by the agency.",
            "caption": "Write captions in the present tense.",
            "crop": "Keep a copy of the uncropped frame in the picture library.",
            "correction": "Send caption corrections to the morning deputy.",
            "rights": "Check rights on syndicated images before uploading.",
            "front": "The front page needs a landscape photo at least 2400 pixels wide.",
        },
        {"contact": "I like reviewing photos as a contact sheet."},
        (
            ("chat", "How do I prefer to look through a set of shots?", ("contact",)),
            ("job", "How wide must a front page picture be?", ("front",)),
            ("chat", "The place in the caption is wrong. Who should I tell?", ("correction",)),
            (
                "job",
                "Explain the credit line and the tense for picture captions.",
                (
                    "credit",
                    "caption",
                ),
            ),
            ("chat", "How many front page photos did we run last week?", ()),
            ("job", "What needs checking before an agency image goes up?", ("rights",)),
            (
                "chat",
                "I cut off one side of a picture. What should I do with the original?",
                ("crop",),
            ),
            ("job", "What do I like to use for photo review?", ()),
            (
                "job",
                "Summarize rules for crops, front page images and syndication rights.",
                (
                    "crop",
                    "front",
                    "rights",
                ),
            ),
            ("chat", "Which agency sent the photo on yesterday's front page?", ()),
        ),
    ),
    Workspace(
        "climbing_centre",
        {
            "shoes": "Rental climbing shoes are free for first time visitors.",
            "packs": "Leave bags in the cubbies under the benches.",
            "test": "A yellow wristband shows that a climber passed the rope assessment.",
            "mat": "Keep the landing mats clear of water bottles.",
            "class": "A beginner course takes three evenings.",
            "quiet": "The bouldering room is quietest on Monday mornings.",
        },
        {"snack": "I like a banana between climbs."},
        (
            ("chat", "How much do hire shoes cost on my first visit?", ("shoes",)),
            ("job", "How long is the course for beginners?", ("class",)),
            ("job", "How many climbers passed the rope test today?", ()),
            ("chat", "I brought a backpack. Where can I leave it?", ("packs",)),
            ("chat", "What snack do I usually want at the wall?", ("snack",)),
            (
                "job",
                "What do the yellow bands mean and what must stay off landing mats?",
                (
                    "test",
                    "mat",
                ),
            ),
            ("chat", "Can I get a discount for booking two courses?", ()),
            ("job", "When is the bouldering room least busy?", ("quiet",)),
            (
                "job",
                "Where should bags go and what is the offer for shoe rental?",
                (
                    "packs",
                    "shoes",
                ),
            ),
            ("chat", "Who teaches the beginner course?", ()),
        ),
    ),
    Workspace(
        "inference_service",
        {
            "quota": "Batch calls accept up to 64 examples.",
            "fallback": "On a capacity error retry on the smaller local model.",
            "retention": "The service discards prediction inputs immediately.",
            "keys": "Use the project alias as the request tag.",
            "probe": "The readiness probe is at /health/ready.",
            "candidate": "Only the shadow pool runs model cedar-v8.",
        },
        {"plot": "I prefer inference timings as a percentile chart."},
        (
            ("job", "Which pool serves cedar-v8?", ("candidate",)),
            (
                "chat",
                "The main model is at capacity. What should my next attempt use?",
                ("fallback",),
            ),
            ("job", "What is the accuracy of the smaller model?", ()),
            ("chat", "How long do we keep prediction inputs?", ("retention",)),
            (
                "job",
                "Give the request tag and the batch size limit.",
                (
                    "quota",
                    "keys",
                ),
            ),
            ("chat", "How do I like latency results presented?", ("plot",)),
            ("job", "Where does the readiness check live?", ("probe",)),
            ("chat", "How many failures did the probe report today?", ()),
            (
                "job",
                "Remind me about the maximum batch, the shadow model and the capacity fallback.",
                (
                    "quota",
                    "candidate",
                    "fallback",
                ),
            ),
            ("job", "How much memory is allocated to the shadow pool?", ()),
        ),
    ),
    Workspace(
        "coach_station",
        {
            "late": "The night coach makes a final stop at West Quay.",
            "express": "Airport express passengers board at stand twelve.",
            "desk": "The staffed ticket desk shuts at 9 pm.",
            "pass": "Use the scanner beside the driver to validate a travel pass.",
            "refund": "Refund requests need the original card receipt.",
            "stroller": "Fold pushchairs before putting them in the hold.",
        },
        {"seat": "I prefer sitting upstairs on the left."},
        (
            ("job", "Which stand do people use for the airport bus?", ("express",)),
            ("chat", "How much is a single ticket to the airport?", ()),
            ("chat", "Where on a double decker do I prefer to sit?", ("seat",)),
            (
                "job",
                "Give me the last stop of the night coach and closing time for the ticket desk.",
                (
                    "late",
                    "desk",
                ),
            ),
            ("chat", "I want my money back. What proof of purchase should I bring?", ("refund",)),
            ("job", "How late is tonight's coach running?", ()),
            (
                "chat",
                "I'm taking a stroller along. Can it stay open in the luggage compartment?",
                ("stroller",),
            ),
            ("job", "Tell me how to validate a travel pass.", ("pass",)),
            (
                "job",
                "Which stop ends the night route and which stand serves the airport?",
                (
                    "late",
                    "express",
                ),
            ),
            ("chat", "Does West Quay have a covered waiting area?", ()),
        ),
    ),
    Workspace(
        "compost",
        {
            "carry": "Borrow a green bucket from the tool shed.",
            "empty": "Empty food scraps into the bin with the sliding lid.",
            "linings": "Paper liners are fine but remove all plastic bags.",
            "rest": "Let a full heap rest for at least six months.",
            "turn": "Rotate the drum twice a week.",
            "finished": "Finished compost smells like forest soil.",
        },
        {"route": "I take the path past the pond to drop off scraps."},
        (
            ("job", "How often should the drum turn?", ("turn",)),
            ("chat", "Is there a smell I can use to tell when it is ready?", ("finished",)),
            ("job", "Who empties the full compost bins?", ()),
            ("chat", "Which route do I take to the dropoff?", ("route",)),
            (
                "job",
                "Give the resting period for a heap and the rotation schedule for the drum.",
                (
                    "rest",
                    "turn",
                ),
            ),
            ("chat", "How much compost is in a full heap?", ()),
            ("job", "What kinds of bag can go in the bin?", ("linings",)),
            ("chat", "I need something to carry my scraps in. Where do I borrow it?", ("carry",)),
            ("job", "When was the last load of compost delivered?", ()),
            (
                "job",
                "Where do food scraps go and which liners are okay?",
                (
                    "empty",
                    "linings",
                ),
            ),
        ),
    ),
    Workspace(
        "match_league",
        {
            "record": "Write both players' names at the top of the scoresheet.",
            "clock": "Each player starts with forty minutes on the chess clock.",
            "appeal": "Hand pairing appeals to the tournament director.",
            "pairing": "The next round appears on the board by the lift.",
            "missing": "A player without an opponent receives a bye.",
            "sunday": "Sunday games start after the junior lesson.",
        },
        {"opening": "I like to open with the queen's pawn."},
        (
            ("job", "Where will the next opponents be posted?", ("pairing",)),
            ("chat", "How many rounds will the chess tournament last?", ()),
            ("job", "How much time does each player start with?", ("clock",)),
            (
                "job",
                "Explain the bye rule and where to send pairing appeals.",
                (
                    "missing",
                    "appeal",
                ),
            ),
            ("chat", "What is my preferred first move with white?", ("opening",)),
            ("job", "What is my favorite chess opening?", ()),
            (
                "chat",
                "I think I've been paired twice with the same person. Who takes complaints?",
                ("appeal",),
            ),
            ("job", "Whose names go on the scoresheet?", ("record",)),
            ("chat", "Has anyone appealed the Sunday pairings?", ()),
            (
                "job",
                "Summarize the time control, scoresheet names and Sunday start.",
                (
                    "clock",
                    "record",
                    "sunday",
                ),
            ),
        ),
    ),
    Workspace(
        "building_plans",
        {
            "scale": "Site plans are drawn at 1:500.",
            "sections": "Label building sections with uppercase letters.",
            "export": "Submit drawings as a single PDF file.",
            "scan": "Scan signed drawings in grayscale.",
            "stamp": "The issue stamp goes in the lower right corner.",
            "owner": "Our client prefers dimension labels in metres.",
        },
        {"paper": "I mark up drafts on tracing paper."},
        (
            ("chat", "What paper do I use for corrections to a draft?", ("paper",)),
            ("job", "What unit does our client prefer on dimension labels?", ("owner",)),
            (
                "job",
                "Give the stamp position and the site plan scale.",
                (
                    "stamp",
                    "scale",
                ),
            ),
            ("chat", "How many plans has the client signed?", ()),
            ("job", "Should signed drawings be scanned in colour?", ("scan",)),
            ("chat", "Which application created the PDF?", ()),
            ("job", "How do I identify the sections through the building?", ("sections",)),
            ("job", "How many files should drawings be submitted in?", ("export",)),
            (
                "chat",
                "Where is the issue stamp and how do I package the submission?",
                (
                    "stamp",
                    "export",
                ),
            ),
            ("job", "How large can the drawing file be?", ()),
        ),
    ),
    Workspace(
        "mail_room",
        {
            "letter": "Place outgoing letters in the tray marked Send.",
            "fragile": "Keep breakable deliveries on the padded shelf.",
            "code": "Temporary locker codes expire at midnight.",
            "courier": "Couriers sign the log in the lobby.",
            "size": "Oversized packages go to the caretaker's office.",
            "notify": "Post a delivery reminder in the residents' channel each Friday.",
        },
        {"alert": "Please let me know by text when my parcel arrives."},
        (
            ("chat", "How do I want to hear that a parcel has arrived?", ("alert",)),
            ("job", "Where should a courier park?", ()),
            ("job", "My box is marked fragile. Which shelf should it go on?", ("fragile",)),
            ("job", "What time does a temporary locker code stop working?", ("code",)),
            ("chat", "How many digits are there in the code?", ()),
            (
                "job",
                "Where should we put big parcels and outgoing letters?",
                (
                    "size",
                    "letter",
                ),
            ),
            ("chat", "The driver is asking about a register. Where is it?", ("courier",)),
            ("job", "When do we remind residents about deliveries?", ("notify",)),
            (
                "job",
                "Which channel takes the reminder and where do couriers sign in?",
                (
                    "notify",
                    "courier",
                ),
            ),
            ("chat", "Has my parcel arrived yet?", ()),
        ),
    ),
    Workspace(
        "pasar",
        {
            "pagi": "Pasar tani mulai melayani pembeli pukul enam pagi.",
            "pintu": "Pedagang membawa barang lewat gerbang utara.",
            "uang": "Pembayaran tunai diterima di semua kios.",
            "sayur": "Kios sayuran berada di seberang penjual bunga.",
            "sisa": "Sisa buah dibawa ke dapur umum.",
            "kantong": "Kantong belanja kain dapat dipinjam tanpa biaya di pintu masuk.",
        },
        {"pilihan": "Saya paling suka membeli mangga muda di pasar."},
        (
            ("job", "Jam berapa pasar mulai buka untuk pembeli?", ("pagi",)),
            ("chat", "Saya mencari penjual sayuran. Di sebelah mana letaknya?", ("sayur",)),
            ("job", "Berapa jumlah kios bunga di pasar?", ()),
            ("chat", "Berapa biaya meminjam tas belanja kain?", ("kantong",)),
            (
                "job",
                "Jelaskan jalur masuk pedagang dan tujuan buah yang tersisa.",
                (
                    "pintu",
                    "sisa",
                ),
            ),
            ("chat", "Buah apa yang paling saya sukai di pasar?", ("pilihan",)),
            ("job", "Di mana saya biasanya membeli mangga muda?", ()),
            ("chat", "Bisa bayar dengan uang tunai di kios mana saja?", ("uang",)),
            (
                "job",
                "Kapan pasar buka, lewat mana pedagang masuk dan di mana meminjam kantong?",
                (
                    "pagi",
                    "pintu",
                    "kantong",
                ),
            ),
            ("chat", "Siapa yang mengelola dapur umum?", ()),
        ),
    ),
    Workspace(
        "backups",
        {
            "full": "A full backup runs at the start of every month.",
            "copies": "Keep two copies of the monthly archive.",
            "delta": "Incremental snapshots go to the cold storage bucket.",
            "check": "Validate the archive manifest before restoring files.",
            "owner": "A failed restore drill goes to the continuity lead.",
            "tag": "Each manifest starts with the storage region code.",
        },
        {"format": "I prefer recovery reports that start with downtime."},
        (
            ("chat", "What should be validated before we put the files back?", ("check",)),
            ("job", "How long did yesterday's restore take?", ()),
            ("job", "How many copies do we keep of the monthly backup?", ("copies",)),
            (
                "job",
                "Explain what starts the manifest and what to validate before a restore.",
                (
                    "tag",
                    "check",
                ),
            ),
            ("chat", "What do I like to see first in a recovery report?", ("format",)),
            ("chat", "How much does the cold storage bucket cost each month?", ()),
            ("job", "Our practice recovery failed. Who handles this?", ("owner",)),
            ("job", "Where are incremental backups stored?", ("delta",)),
            (
                "job",
                "When do we run the complete backup and where do the deltas go?",
                (
                    "full",
                    "delta",
                ),
            ),
            ("job", "Which bucket does the full archive use?", ()),
        ),
    ),
    Workspace(
        "weaving",
        {
            "end": "Leave a handspan of warp at each end.",
            "sample": "Weave a small test swatch before starting the full scarf.",
            "loom": "Small looms are stored below the north window.",
            "warp": "Wind the warp onto the back beam.",
            "brush": "Clean the reed with a soft brush.",
            "record": "Put the yarn lot on the project card.",
        },
        {"texture": "I like a ribbed texture for scarves."},
        (
            ("job", "Which beam takes the warp?", ("warp",)),
            ("chat", "How much wool does a complete scarf require?", ()),
            ("job", "What do we make before starting the scarf itself?", ("sample",)),
            (
                "chat",
                "Where can I find a small loom and what should I clean its reed with?",
                (
                    "loom",
                    "brush",
                ),
            ),
            ("chat", "How do I prefer the surface of a scarf to feel?", ("texture",)),
            ("job", "How many looms are under the window?", ()),
            ("job", "What yarn detail belongs on the project card?", ("record",)),
            ("chat", "How much warp should stick out on either side?", ("end",)),
            (
                "job",
                "Describe the spare length of warp and the beam to wind it onto.",
                (
                    "end",
                    "warp",
                ),
            ),
            ("job", "Which texture do I prefer for a scarf?", ()),
        ),
    ),
    Workspace(
        "customer_trials",
        {
            "period": "The evaluation account remains active for a fortnight.",
            "users": "Invitations for extra evaluators are unlimited.",
            "start": "Trial access begins after the team lead accepts the invitation.",
            "renew": "An email reminder goes out the day before a trial ends.",
            "invoice": "Converting to a paid account requires a billing address.",
            "team": "The trial help desk prefers screenshots over pasted logs.",
        },
        {"digest": "My trial digest should list inactive workspaces first."},
        (
            ("job", "How many extra evaluators can we invite?", ("users",)),
            ("job", "How long does the evaluation account stay active?", ("period",)),
            ("chat", "Who approved the latest trial account?", ()),
            ("job", "What does the trial help desk prefer as evidence?", ("team",)),
            ("chat", "What should appear at the top of my digest?", ("digest",)),
            (
                "job",
                "Give the access trigger and the timing of the email reminder.",
                (
                    "start",
                    "renew",
                ),
            ),
            ("chat", "I want to convert my trial. Which address do I need?", ("invoice",)),
            ("job", "How much is a paid account per user?", ()),
            (
                "job",
                "What is the length of a trial and is there a cap on invitations?",
                (
                    "period",
                    "users",
                ),
            ),
            ("chat", "Can an expired trial be reactivated?", ()),
        ),
    ),
    Workspace(
        "job_review",
        {
            "note": "Record a brief explanation when refusing a proposed write.",
            "retry": "An unknown write outcome requires a receipt check before retrying.",
            "priority": "Review blocked jobs before completed jobs.",
            "notify": "The queue owner gets notified when a job is paused.",
            "draft": "A saved draft stays editable until it starts.",
            "waiting": "The review queue refreshes every half minute.",
        },
        {"filter": "My favorite job filter shows only tasks waiting for approval."},
        (
            ("chat", "No one knows if the write took effect. Can we just try again?", ("retry",)),
            ("job", "How many jobs are currently waiting for review?", ()),
            ("job", "Which jobs should we review first?", ("priority",)),
            ("chat", "What do I prefer to see when filtering jobs?", ("filter",)),
            (
                "job",
                "Explain declining a write and retrying an unknown outcome.",
                (
                    "note",
                    "retry",
                ),
            ),
            ("chat", "I have a draft. Can I still change it?", ("draft",)),
            ("job", "Who is alerted when a job pauses?", ("notify",)),
            ("chat", "How much does a retry cost?", ()),
            (
                "job",
                "How often does the queue update and which jobs come first?",
                (
                    "waiting",
                    "priority",
                ),
            ),
            ("job", "What is my preferred filter for jobs?", ()),
        ),
    ),
    Workspace(
        "trail_markers",
        {
            "arrows": "Follow blue arrows to reach the lookout.",
            "paint": "A green dot means a trail inspection is due.",
            "storm": "Report fallen branches with the nearest post number.",
            "shelter": "The east shelter has a refill tap.",
            "detour": "The winter detour runs through the pine grove.",
            "signs": "Use reflective lettering for the signs at junctions.",
        },
        {"view": "I prefer the sunrise view from the west ridge."},
        (
            ("job", "What is the elevation of the lookout?", ()),
            ("chat", "Which colour should I follow to get to the viewing point?", ("arrows",)),
            (
                "job",
                "What does a green dot signify and what detail accompanies a fallen branch report?",
                (
                    "paint",
                    "storm",
                ),
            ),
            ("chat", "Where do I like to watch the sun come up?", ("view",)),
            ("chat", "My bottle is empty. Is there a place to get water?", ("shelter",)),
            ("job", "Where is the path diverted in winter?", ("detour",)),
            ("job", "Who is in charge of trail inspections?", ()),
            ("job", "What lettering is needed at path junctions?", ("signs",)),
            (
                "job",
                "Give directions for the lookout and the winter diversion.",
                (
                    "arrows",
                    "detour",
                ),
            ),
            ("chat", "How far is the east shelter from the ridge?", ()),
        ),
    ),
    Workspace(
        "ledger_export",
        {
            "amount": "Store totals in minor currency units.",
            "quote": "Surround fields containing commas with double quotes.",
            "format": "The ledger export uses UTF-8.",
            "blank": "Leave a missing department code blank.",
            "date": "Use the final day of the accounting period as the export date.",
            "identifier": "Append a sequence number to repeated invoice identifiers.",
        },
        {"view": "I prefer dates on the left when reviewing a ledger."},
        (
            ("job", "What should go in the department field when there is no code?", ("blank",)),
            ("chat", "What is the most common currency in the ledger?", ()),
            ("job", "A value contains a comma. How should I handle it?", ("quote",)),
            (
                "job",
                "State the units for totals and the character encoding.",
                (
                    "amount",
                    "format",
                ),
            ),
            ("chat", "Where do I like dates in the ledger review?", ("view",)),
            ("job", "Two invoice IDs are the same. What goes on the end?", ("identifier",)),
            ("job", "What is the maximum number of digits in an invoice ID?", ()),
            ("chat", "How do we choose a date for the ledger export?", ("date",)),
            ("job", "How many departments were missing in the last export?", ()),
            (
                "job",
                "Cover missing departments, commas inside fields and duplicate invoice numbers.",
                (
                    "blank",
                    "quote",
                    "identifier",
                ),
            ),
        ),
    ),
    Workspace(
        "room_booking",
        {
            "window": "The meeting room calendar opens a week in advance.",
            "extend": "Only the host may extend a reservation.",
            "screen": "Request a display cable from reception.",
            "clear": "Release unused rooms through the calendar.",
            "chair": "The oval table has eight seats.",
            "hybrid": "For remote participants put the microphone in the centre of the table.",
        },
        {"quiet": "I prefer the room farthest from the lift."},
        (
            ("job", "How many people can sit at the oval table?", ("chair",)),
            ("chat", "Which room do I like to book?", ("quiet",)),
            ("job", "How long can a host extend a reservation?", ()),
            ("chat", "I left my video cable at home. Who can provide one?", ("screen",)),
            (
                "job",
                "When can rooms be booked and how do we free a slot we no longer need?",
                (
                    "window",
                    "clear",
                ),
            ),
            ("job", "Who can make a booking longer?", ("extend",)),
            ("chat", "Is there a charge for a replacement display cable?", ()),
            ("job", "Where should the mic go if people are dialling in?", ("hybrid",)),
            ("chat", "How many rooms have a working microphone?", ()),
            (
                "job",
                "Explain getting a cable and setting up the microphone.",
                (
                    "screen",
                    "hybrid",
                ),
            ),
        ),
    ),
)
