"""Ninth trial. Include lowercase questions without a final question mark, short
instructions, mixed personal and shared lookup, unknown attributes and follow-ups.
"""

from evals.memory_cases import Workspace
from evals.memory_cases_v8 import HOLDOUT as RETIRED
from evals.memory_cases_v8 import TUNING as PREVIOUS

TUNING = PREVIOUS + RETIRED

HOLDOUT = (
    Workspace(
        "experiment_archive",
        {
            "fingerprint": "Use the dataset digest as the archive folder name.",
            "bundle": "Include the resolved configuration with every completed run.",
            "model": "Keep model checkpoints until the reproduction run completes.",
            "series": "Plot only the validation series on the comparison page.",
            "failed": "Send broken archives to the quarantine bucket.",
        },
        {
            "chart": "I prefer an unbroken line for the best validation curve.",
            "notice": "I like a private message if a reproduction attempt fails.",
        },
        (
            ("job", "how do we name the folder for an archived experiment", ("fingerprint",)),
            ("job", "How long should a checkpoint survive a successful reproduction?", ("model",)),
            ("chat", "how should I hear about a failed reproduction", ("notice",)),
            (
                "chat",
                "Which series goes on the comparison page and how do I like the best curve drawn?",
                (
                    "chart",
                    "series",
                ),
            ),
            ("job", "What settings file accompanies a completed experiment?", ("bundle",)),
            ("job", "What happens to a corrupted archive?", ("failed",)),
            (
                "job",
                "Summarize the required settings file and archive naming scheme.",
                (
                    "bundle",
                    "fingerprint",
                ),
            ),
            ("chat", "how many checkpoints did we save yesterday", ()),
            ("chat", "Which tool do I use to open an archive?", ()),
            ("job", "Who last viewed the validation series?", ()),
        ),
    ),
    Workspace(
        "hack_night",
        {
            "pairs": "Find a coding partner at the welcome desk.",
            "demo": "Project showcases run immediately after dinner.",
            "tag": "Put the team name on a card beside the laptop.",
            "badge": "Collect a red badge to volunteer as a judge.",
            "charge": "Charging cables are in the blue bin behind the stage.",
        },
        {"time": "I like to give a demo early in the lineup."},
        (
            ("chat", "when do I prefer to show my work", ("time",)),
            ("job", "When are project demos scheduled?", ("demo",)),
            ("job", "My battery is flat. Where can I borrow a cable", ("charge",)),
            ("chat", "I came on my own. How do I find a teammate?", ("pairs",)),
            ("job", "What should we display next to the computer?", ("tag",)),
            (
                "job",
                "Tell me how to sign up as a judge and where to get power cables.",
                (
                    "badge",
                    "charge",
                ),
            ),
            (
                "chat",
                "When are demos and which slot do I want?",
                (
                    "time",
                    "demo",
                ),
            ),
            ("job", "how many judges are confirmed", ()),
            ("chat", "Who runs the welcome desk?", ()),
            ("chat", "What do I prefer for dinner?", ()),
        ),
    ),
    Workspace(
        "community_fridge",
        {
            "sheet": "List unopened packages on the intake sheet.",
            "shift": "Volunteers swap shifts by posting on the rota board.",
            "boxes": "Flatten empty cartons in the service yard.",
            "collection": "Partner shops leave donations at the side door.",
            "label": "Put a round label on each volunteer's storage bin.",
        },
        {"shift_choice": "I like to work the first shift on Sundays."},
        (
            ("job", "where do volunteers deal with empty boxes", ("boxes",)),
            ("chat", "Which Sunday shift do I like?", ("shift_choice",)),
            ("chat", "I can't make it tomorrow. How do I trade my shift", ("shift",)),
            ("job", "Where should shop donations be dropped off?", ("collection",)),
            (
                "job",
                "Give the intake record rule and the storage bin marking.",
                (
                    "sheet",
                    "label",
                ),
            ),
            ("chat", "how do we mark a volunteer's bin", ("label",)),
            ("job", "Which packages need an entry in the log?", ("sheet",)),
            ("job", "Who designed the intake sheet?", ()),
            ("chat", "what size cartons do we normally receive", ()),
            ("chat", "How many volunteers are on the rota?", ()),
        ),
    ),
    Workspace(
        "subtitle_review",
        {
            "export": "Deliver checked captions as a WebVTT file.",
            "line": "Limit captions to two lines on screen.",
            "speech": "Align each caption with the start of speech.",
            "review": "A new cut cancels the current subtitle sign-off.",
            "music": "Enclose descriptions of background sounds in square brackets.",
        },
        {"display": "I prefer ivory text on a charcoal background for subtitles."},
        (
            ("chat", "which subtitle colours do I prefer", ("display",)),
            ("job", "What is the final caption file format?", ("export",)),
            ("chat", "how long does approval last when the video changes", ("review",)),
            ("job", "When should a caption appear?", ("speech",)),
            ("job", "How many lines of subtitles can we show at once", ("line",)),
            (
                "job",
                "State the convention for sound descriptions and the delivery file format.",
                (
                    "music",
                    "export",
                ),
            ),
            ("chat", "How should I indicate a door slamming in the background?", ("music",)),
            ("chat", "Which font size do I want?", ()),
            ("job", "how many minutes long is this cut", ()),
            ("job", "Who approved the subtitles?", ()),
        ),
    ),
    Workspace(
        "postcard_club",
        {
            "theme": "This month's exchange is about railway stations.",
            "code": "Write the exchange code above the recipient's name.",
            "stamps": "Commemorative stamps go in the top right corner.",
            "date": "The swap list closes when the organiser prints the addresses.",
            "spares": "Unclaimed cards go in the community album.",
        },
        {"art": "I enjoy cards featuring hand drawn maps."},
        (
            ("chat", "What postcard illustration do I like?", ("art",)),
            ("job", "where do we put the exchange code", ("code",)),
            ("job", "When does registration for a swap end?", ("date",)),
            ("chat", "My card has no taker. Where will it end up", ("spares",)),
            ("job", "What is the topic of the current exchange?", ("theme",)),
            (
                "job",
                "Describe placement of commemorative stamps and the exchange code.",
                (
                    "stamps",
                    "code",
                ),
            ),
            (
                "chat",
                "What is the group theme and which illustration do I like personally?",
                (
                    "theme",
                    "art",
                ),
            ),
            ("chat", "how many cards are in the community album", ()),
            ("job", "What does a commemorative stamp cost?", ()),
            ("chat", "Where do I normally buy postcards?", ()),
        ),
    ),
    Workspace(
        "street_festival",
        {
            "stall": "Standholders collect a numbered sign from the information kiosk.",
            "poster": "Printed festival posters must include the accessible entrance.",
            "stage": "The children's storytelling is on the orchard stage.",
            "chairs": "Folded chairs go back to the equipment tent.",
            "gate": "The riverside entrance closes at sunset.",
        },
        {"route": "I like arriving by tram from Market Square."},
        (
            ("job", "when does the riverside gate close", ("gate",)),
            ("chat", "How do I prefer to travel to the festival?", ("route",)),
            ("chat", "Where are the stories for children?", ("stage",)),
            ("job", "I'm running a stall. Where do I get my sign", ("stall",)),
            ("job", "Where should the chairs be returned?", ("chairs",)),
            (
                "job",
                "Give the riverside closing time and the required entrance detail on posters.",
                (
                    "gate",
                    "poster",
                ),
            ),
            (
                "chat",
                "Tell me the storytelling venue and my usual transport.",
                (
                    "stage",
                    "route",
                ),
            ),
            ("chat", "who is telling the stories", ()),
            ("job", "How many chairs can the equipment tent hold?", ()),
            ("chat", "What time does the tram stop running?", ()),
        ),
    ),
    Workspace(
        "transit_survey",
        {
            "peak": "Morning counts run from seven until nine.",
            "record": "Enter each passenger count in the station log.",
            "null": "Use a dash for a stop where no observation was taken.",
            "split": "Separate boarding passengers from those leaving the bus.",
            "id": "Identify the vehicle by its fleet number.",
        },
        {"chart": "I like stacked bars for boarding and exit counts."},
        (
            ("job", "A stop was missed. What goes in the form", ("null",)),
            ("chat", "How do I want the chart for boardings and exits to look?", ("chart",)),
            ("job", "When do morning observations finish?", ("peak",)),
            ("job", "which number identifies a bus in the survey", ("id",)),
            (
                "job",
                "Describe the passenger categories and the place to record them.",
                (
                    "split",
                    "record",
                ),
            ),
            ("chat", "Where do I enter a passenger count?", ("record",)),
            (
                "job",
                "Give the morning counting window and the vehicle identifier.",
                (
                    "peak",
                    "id",
                ),
            ),
            ("chat", "how many people boarded at the last stop", ()),
            ("job", "Which stations had missing observations?", ()),
            ("chat", "How many buses belong to the fleet?", ()),
        ),
    ),
    Workspace(
        "roda_baca",
        {
            "stop": "Perpustakaan keliling singgah di halaman kantor desa.",
            "limit": "Setiap anak boleh membawa pulang tiga buku.",
            "exchange": "Buku pinjaman ditukar saat mobil datang kembali.",
            "card": "Kartu anggota disimpan oleh wali kelas.",
            "label": "Buku bergambar memakai stiker segitiga.",
        },
        {"story": "Saya lebih suka cerita tentang petualangan di laut."},
        (
            ("chat", "cerita apa yang saya sukai", ("story",)),
            ("job", "Di mana perpustakaan keliling berhenti?", ("stop",)),
            ("job", "berapa jumlah buku yang bisa dibawa seorang anak", ("limit",)),
            ("chat", "Kapan saya bisa menukar buku?", ("exchange",)),
            ("job", "Bagaimana cara mengenali buku bergambar?", ("label",)),
            (
                "job",
                "Sebutkan lokasi mobil perpustakaan dan siapa yang menyimpan kartu anggota.",
                (
                    "stop",
                    "card",
                ),
            ),
            (
                "chat",
                "Jelaskan batas pinjaman serta waktu penukaran buku.",
                (
                    "limit",
                    "exchange",
                ),
            ),
            ("chat", "siapa sopir perpustakaan keliling", ()),
            ("job", "Berapa harga satu kartu anggota?", ()),
            ("chat", "Apa judul buku terakhir yang saya pinjam?", ()),
        ),
    ),
    Workspace(
        "science_fair",
        {
            "size": "A display board must fit inside a square metre.",
            "round": "Judges visit exhibits in alphabetical order by school.",
            "access": "Rehearsal access ends when the public doors open.",
            "packet": "Put the abstract in the front pocket of the project folder.",
            "cert": "Certificates go to the teacher at the end of the fair.",
        },
        {"talk": "I prefer to begin my explanation with a question."},
        (
            ("chat", "how do I like to open my presentation", ("talk",)),
            ("job", "What is the maximum area of a display board?", ("size",)),
            ("job", "In what order do judges visit projects?", ("round",)),
            ("chat", "how long are rehearsals allowed to continue", ("access",)),
            ("job", "Where should we file the project summary?", ("packet",)),
            ("chat", "Who collects the certificates?", ("cert",)),
            (
                "job",
                "Summarize judging order and certificate distribution.",
                (
                    "round",
                    "cert",
                ),
            ),
            ("chat", "how many schools are presenting", ()),
            ("job", "What colour must the display board be?", ()),
            ("chat", "How long should a presentation take?", ()),
        ),
    ),
    Workspace(
        "dubbing_booth",
        {
            "sync": "Start each take with a clap for synchronisation.",
            "track": "Record each speaker on an individual track.",
            "pause": "Mark interruptions with a red flag in the session timeline.",
            "takes": "Keep alternate takes until the director accepts the mix.",
            "bounce": "Send the approved mix to the picture editor.",
        },
        {"signal": "I like a raised hand to signal a retake."},
        (
            ("chat", "How do I like people to request another take?", ("signal",)),
            ("job", "how do we line up sound at the start of a take", ("sync",)),
            ("job", "What do we put in the timeline when a session is interrupted?", ("pause",)),
            ("chat", "When can the alternative recordings be discarded", ("takes",)),
            ("job", "Can multiple voices share a track?", ("track",)),
            (
                "job",
                "Explain the starting cue and how to separate voices.",
                (
                    "sync",
                    "track",
                ),
            ),
            ("chat", "Who gets the final mix?", ("bounce",)),
            ("chat", "who is directing this session", ()),
            ("job", "How many tracks can the recorder handle?", ()),
            ("chat", "what headphones do I like in the booth", ()),
        ),
    ),
    Workspace(
        "training_cluster",
        {
            "checkpoint": "Write restart files to the run's checkpoint directory.",
            "assign": "Select the queue using the requested GPU memory.",
            "label": "A job name starts with the project abbreviation.",
            "idle": "Unused allocations end when the reservation expires.",
            "source": "Record the source revision in the training manifest.",
        },
        {"budget": "I like a warning halfway through my compute allowance."},
        (
            ("chat", "When do I prefer a compute budget warning?", ("budget",)),
            ("job", "where should the resume files go", ("checkpoint",)),
            ("chat", "What decides which queue to use?", ("assign",)),
            ("job", "how should a job name begin", ("label",)),
            ("job", "Which revision goes in the manifest?", ("source",)),
            (
                "job",
                "Explain when idle allocations end and where restart files belong.",
                (
                    "idle",
                    "checkpoint",
                ),
            ),
            (
                "chat",
                "Tell me my warning preference and the queue selection criterion.",
                (
                    "budget",
                    "assign",
                ),
            ),
            ("job", "how many GPUs are free", ()),
            ("chat", "How many checkpoint files did my last job write?", ()),
            ("job", "Which project used the most GPU memory?", ()),
        ),
    ),
    Workspace(
        "seed_bank",
        {
            "packet": "Mark each seed packet with its collection year.",
            "tray": "Keep returned seed samples on the sorting tray.",
            "borrow": "Seed loans are registered at the garden counter.",
            "list": "Publish a fresh inventory when the spring count finishes.",
            "limits": "Each member may borrow four packets at a time.",
        },
        {"plant": "Saya suka menanam tomat ceri di balkon."},
        (
            ("chat", "apa yang saya suka tanam di balkon", ("plant",)),
            ("job", "How many seed packets can one member borrow?", ("limits",)),
            ("job", "What date belongs on a seed packet?", ("packet",)),
            ("chat", "where do I sign out seeds", ("borrow",)),
            ("job", "Where do returned samples go?", ("tray",)),
            ("job", "When do we publish a new inventory?", ("list",)),
            (
                "job",
                "Describe the label on each packet and the return location.",
                (
                    "packet",
                    "tray",
                ),
            ),
            ("chat", "berapa harga benih tomat", ()),
            ("job", "How many samples were returned last year?", ()),
            ("chat", "who manages the garden counter", ()),
        ),
    ),
)
