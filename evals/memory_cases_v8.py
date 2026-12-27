"""Eighth trial. New bilingual challenges for implicit answers, missing attributes,
unanswered questions, mixed privacy scopes and multi-note requests.
"""

from evals.memory_cases import Workspace
from evals.memory_cases_v7 import HOLDOUT as RETIRED
from evals.memory_cases_v7 import TUNING as PREVIOUS

TUNING = PREVIOUS + RETIRED

HOLDOUT = (
    Workspace(
        "route_tiles",
        {
            "cache": "Regenerated map tiles replace the previous layer on publication.",
            "level": "City streets first appear at zoom level twelve.",
            "credit": "Put the map attribution along the lower edge.",
            "terrain": "Terrain overlays use a transparent PNG.",
            "cachekey": "Separate the tile cache by region and language.",
        },
        {
            "base": "I favour a pale background for route previews.",
            "device": "I check my route previews on a tablet.",
        },
        (
            ("chat", "What sort of background do I like for a route preview?", ("base",)),
            ("job", "When do city streets start showing up on the map?", ("level",)),
            ("chat", "What image format supports transparency in the terrain layer?", ("terrain",)),
            (
                "job",
                "How long does the old map layer stay visible once new tiles are published?",
                ("cache",),
            ),
            (
                "job",
                "Give the attribution position and the first street zoom level.",
                (
                    "credit",
                    "level",
                ),
            ),
            (
                "chat",
                "Tell me how I view route previews and my usual background choice.",
                (
                    "device",
                    "base",
                ),
            ),
            ("job", "How is the tile cache partitioned?", ("cachekey",)),
            ("chat", "How many map tiles were regenerated overnight?", ()),
            ("job", "Who publishes the terrain overlays?", ()),
            ("chat", "What is the size of a map tile in pixels?", ()),
            ("job", "What background do I prefer for route previews?", ()),
            ("chat", "Where does the map credit go?", ("credit",)),
        ),
    ),
    Workspace(
        "mentor_matching",
        {
            "close": "Enrollment shuts as soon as the last mentor is matched.",
            "rotation": "Partners switch roles halfway through a practice session.",
            "absence": "Send regrets to the pairing coordinator if a partner is absent.",
            "materials": "Give new mentors the orientation workbook before pairing.",
            "limit": "Mentors take up to three learners in a cohort.",
            "language": "Match partners who share a language.",
        },
        {"practice": "I like to observe the first exercise in silence."},
        (
            ("chat", "What would I rather do during the first exercise?", ("practice",)),
            ("job", "At what point should partners trade roles?", ("rotation",)),
            ("chat", "My partner didn't show up. Who needs to know?", ("absence",)),
            (
                "job",
                "Prepare the new mentor materials and explain our rule for choosing partners.",
                (
                    "materials",
                    "language",
                ),
            ),
            ("job", "How many learners can one mentor take on?", ("limit",)),
            ("chat", "How long can people sign up?", ("close",)),
            ("chat", "What do the two people in a pairing need in common?", ("language",)),
            (
                "chat",
                "What do I do at the start and when does the role swap happen?",
                (
                    "practice",
                    "rotation",
                ),
            ),
            ("job", "Who wrote the orientation workbook?", ()),
            ("chat", "How many mentors were absent this week?", ()),
            ("job", "What time does the practice session start?", ()),
            ("chat", "Where can I download my mentor certificate?", ()),
        ),
    ),
    Workspace(
        "pool_club",
        {
            "band": "Lane reservations are marked with a yellow wristband.",
            "desk": "Collect reserved wristbands from the kiosk by the lockers.",
            "gear": "Training fins are on the rack opposite lane four.",
            "session": "A training session ends at the sound of the second whistle.",
            "schedule": "The deep pool is reserved for lessons on Thursday evenings.",
        },
        {
            "fav": "I prefer to swim in an outside lane.",
            "bag": "I keep my spare goggles in a red mesh bag.",
        },
        (
            ("job", "What colour identifies a lane booking?", ("band",)),
            ("chat", "Where should I pick up my reserved band?", ("desk",)),
            ("job", "Locate the fins for practice.", ("gear",)),
            (
                "chat",
                "Is the deep pool available to the public on Thursday evening?",
                ("schedule",),
            ),
            ("chat", "Which lane do I usually want?", ("fav",)),
            ("job", "How do we know when practice is over?", ("session",)),
            (
                "job",
                "Explain the lane reservation marker and its pickup point.",
                (
                    "band",
                    "desk",
                ),
            ),
            (
                "chat",
                "Remind me where my spare goggles are and which lane I like.",
                (
                    "bag",
                    "fav",
                ),
            ),
            ("job", "How deep is the deep pool?", ()),
            ("chat", "How many lanes does the pool have?", ()),
            ("chat", "How much is a replacement wristband?", ()),
            ("job", "Who opens the lockers in the morning?", ()),
        ),
    ),
    Workspace(
        "community_radio",
        {
            "slot": "The weekly request show follows the local news.",
            "delivery": "Deliver finished station announcements in mono WAV.",
            "line": "The studio request line takes text messages only.",
            "overflow": "Unanswered requests roll over to the next broadcast.",
            "theme": "Open the breakfast programme with the station ident.",
        },
        {"monitor": "I monitor the live feed with closed headphones."},
        (
            ("chat", "What do I use to listen to the live feed?", ("monitor",)),
            ("job", "Can a listener call in a request?", ("line",)),
            ("chat", "When is the weekly request show on?", ("slot",)),
            ("job", "Specify the audio format for station announcements.", ("delivery",)),
            (
                "chat",
                "I didn't get through on the request show. Will my request carry over?",
                ("overflow",),
            ),
            ("job", "How should the morning programme begin?", ("theme",)),
            (
                "job",
                "Describe the request channel and what happens to requests left over.",
                (
                    "line",
                    "overflow",
                ),
            ),
            (
                "chat",
                "Remind me of the delivery format for announcements and the breakfast opener.",
                (
                    "delivery",
                    "theme",
                ),
            ),
            ("job", "Who hosts the weekly show?", ()),
            ("chat", "What is the studio request number?", ()),
            ("chat", "How many listeners tuned in last week?", ()),
            ("job", "Which headphones do we issue to presenters?", ()),
        ),
    ),
    Workspace(
        "table_tennis",
        {
            "ball": "Match balls are white during indoor play.",
            "draw": "Late entries go at the bottom of the draw.",
            "change": "Change ends after each game.",
            "warmup": "Warm-up time is limited to three minutes per table.",
            "log": "Keep the signed score sheet at the referee desk.",
        },
        {
            "colour": "I like a black handle on my paddle.",
            "side": "I prefer to start at the window end.",
        },
        (
            ("chat", "What paddle handle colour do I like?", ("colour",)),
            ("job", "How long can players warm up?", ("warmup",)),
            ("job", "When should players swap ends?", ("change",)),
            (
                "chat",
                "Registration had already closed. Where does my entry go in the draw?",
                ("draw",),
            ),
            ("job", "What colour ball is used indoors?", ("ball",)),
            ("chat", "Where do the signed results stay?", ("log",)),
            (
                "job",
                "Tell the players about switching ends and their warm-up allowance.",
                (
                    "change",
                    "warmup",
                ),
            ),
            (
                "chat",
                "Which end do I like to start at and what handle colour suits me?",
                (
                    "side",
                    "colour",
                ),
            ),
            ("chat", "How many games did we win yesterday?", ()),
            ("job", "What happens if a match ball breaks?", ()),
            ("chat", "What size paddle do I normally use?", ()),
            ("job", "What material are match balls made of?", ()),
        ),
    ),
    Workspace(
        "ruang_musik",
        {
            "room": "Latihan orkestra berlangsung di aula timur.",
            "booking": "Jadwal pemakaian studio ditempel di papan pengumuman.",
            "stands": "Kembalikan penyangga partitur ke lemari dekat jendela.",
            "loan": "Setiap peserta boleh meminjam dua alat musik.",
            "time": "Kunci studio harus dikembalikan seusai latihan.",
        },
        {"style": "Saya lebih suka berlatih dengan metronom pelan."},
        (
            ("chat", "Bagaimana saya suka menggunakan metronom?", ("style",)),
            ("job", "Di mana orkestra berlatih?", ("room",)),
            ("chat", "Saya mau memakai studio. Di mana jadwalnya?", ("booking",)),
            ("job", "Simpan kembali penyangga partitur di mana?", ("stands",)),
            ("chat", "Berapa jumlah alat musik yang boleh dipinjam seorang peserta?", ("loan",)),
            ("job", "Kapan kunci studio harus dikembalikan?", ("time",)),
            (
                "chat",
                "Ingatkan saya lokasi latihan orkestra dan waktu pengembalian kunci studio.",
                (
                    "room",
                    "time",
                ),
            ),
            (
                "job",
                "Jelaskan penyimpanan penyangga partitur dan batas pinjaman alat musik.",
                (
                    "stands",
                    "loan",
                ),
            ),
            ("chat", "Siapa pemimpin orkestra kita?", ()),
            ("job", "Berapa biaya pemakaian studio?", ()),
            ("chat", "Apa merek metronom favorit saya?", ()),
            ("job", "Kapan lemari baru akan datang?", ()),
        ),
    ),
    Workspace(
        "benchmark_registry",
        {
            "metric": "Report median latency in milliseconds for warm runs.",
            "freeze": "The registration form locks when the first score arrives.",
            "format": "Store raw per-request timings in latency.ndjson.",
            "abort": "Aborted runs are excluded from the leaderboard.",
            "winner": "Break equal scores in favour of the smaller model.",
            "warm": "Exclude the first five requests as warm-up.",
        },
        {"chart": "I prefer logarithmic axes for latency charts."},
        (
            ("job", "Which statistic summarizes warm latency?", ("metric",)),
            (
                "chat",
                "How long can I edit my registration after scores start coming in?",
                ("freeze",),
            ),
            ("chat", "What file contains the individual request timings?", ("format",)),
            ("job", "How many calls should I skip before measuring?", ("warm",)),
            ("chat", "Which scale do I like for a latency plot?", ("chart",)),
            ("job", "Can an interrupted run appear in the rankings?", ("abort",)),
            (
                "job",
                "Describe our warm latency metric and the warm-up cutoff.",
                (
                    "metric",
                    "warm",
                ),
            ),
            (
                "chat",
                "How are ties handled and what do we do about aborted runs?",
                (
                    "winner",
                    "abort",
                ),
            ),
            ("chat", "Who owns the leaderboard?", ()),
            ("job", "What was the median latency for yesterday's winner?", ()),
            ("chat", "How many models were tied last round?", ()),
            ("job", "How is a winner chosen on identical scores?", ("winner",)),
        ),
    ),
    Workspace(
        "key_cabinet",
        {
            "tag": "Each temporary key has a green plastic tag.",
            "checkout": "Write the key number in the paper register at checkout.",
            "drop": "Slip returned keys through the brass slot after closing.",
            "missing": "Tell the facilities desk when a key is missing.",
            "drawer": "The spare key for the annex lives in drawer C.",
        },
        {"reminder": "I prefer a reminder by text before my loan ends."},
        (
            ("chat", "How do I want to be reminded when my loan is nearly up?", ("reminder",)),
            ("job", "What should I record when signing out a key?", ("checkout",)),
            ("chat", "It's after hours. Where do I leave the keys?", ("drop",)),
            ("job", "Locate the backup key to the annex.", ("drawer",)),
            ("chat", "I can't find my key. Who should I contact?", ("missing",)),
            ("job", "What distinguishes a temporary key?", ("tag",)),
            (
                "job",
                "List the temporary key marker and the information required at checkout.",
                (
                    "tag",
                    "checkout",
                ),
            ),
            (
                "chat",
                "What's the lost key procedure and where is the annex spare?",
                (
                    "missing",
                    "drawer",
                ),
            ),
            ("job", "How many spare keys do we have for the annex?", ()),
            ("chat", "Which colour is my personal key tag?", ()),
            ("chat", "What time does the facilities desk close?", ()),
            ("job", "How long is a temporary key loan?", ()),
        ),
    ),
    Workspace(
        "bookbinding",
        {
            "fold": "Fold the pages parallel to the paper grain.",
            "trim": "Trim the fore edge only once the glue is dry.",
            "lining": "Reinforce the spine with linen.",
            "cover": "Guest books use a cloth cover.",
            "batch": "Each sewing frame holds six sections.",
        },
        {
            "ribbon": "I like a burnt orange bookmark ribbon.",
            "thread": "My favourite thread for exposed stitching is navy.",
        },
        (
            ("chat", "Which colour thread do I like for exposed stitches?", ("thread",)),
            ("job", "What supports the spine?", ("lining",)),
            ("job", "In which direction should we fold each sheet?", ("fold",)),
            ("chat", "How long do I wait before trimming the fore edge?", ("trim",)),
            ("chat", "How many sections fit on the sewing frame?", ("batch",)),
            ("job", "Specify the guest book cover material.", ("cover",)),
            (
                "job",
                "Explain the fold direction and when we can trim the fore edge.",
                (
                    "fold",
                    "trim",
                ),
            ),
            (
                "chat",
                "Give me my ribbon and thread colours.",
                (
                    "ribbon",
                    "thread",
                ),
            ),
            ("job", "How wide is a section?", ()),
            ("chat", "Which supplier makes the linen?", ()),
            ("chat", "How many guest books were bound last month?", ()),
            ("job", "Do we ship internationally?", ()),
        ),
    ),
    Workspace(
        "job_alerts",
        {
            "pause": "An approval request pauses the job until the reviewer responds.",
            "retry": "Retries reuse the original job's notification channel.",
            "limit": "Send at most one stalled-job alert per hour.",
            "owner": "Route failure reports to the job submitter.",
            "file": "Attach the run manifest to completion notices.",
        },
        {
            "mobile": "I want silent notifications on my phone during meetings.",
            "quiet": "I disable routine job alerts overnight.",
        },
        (
            ("job", "What wakes a job waiting for approval?", ("pause",)),
            ("chat", "I set a channel on the first run. Where will retry alerts go?", ("retry",)),
            ("job", "How often can a stalled job send an alert?", ("limit",)),
            ("chat", "How do I like my phone to notify me in meetings?", ("mobile",)),
            ("job", "Who gets a failure report?", ("owner",)),
            ("chat", "What arrives with a completion notice?", ("file",)),
            (
                "job",
                "Summarize the stalled alert limit and the recipient of failure reports.",
                (
                    "limit",
                    "owner",
                ),
            ),
            (
                "chat",
                "Explain my meeting and overnight notification preferences.",
                (
                    "mobile",
                    "quiet",
                ),
            ),
            ("job", "How many approval requests were sent yesterday?", ()),
            ("chat", "When was the last retry?", ()),
            ("job", "How large is a run manifest?", ()),
            ("chat", "What is my preferred email address for job alerts?", ()),
        ),
    ),
    Workspace(
        "puzzle_swap",
        {
            "missing": "Mark boxes with missing pieces using a purple dot.",
            "return": "Put completed swaps in the crate near the exit.",
            "session": "Swap tables close once the last token is redeemed.",
            "size": "Large puzzles go on the long table by the stairs.",
            "token": "Each donated puzzle earns a swap token.",
        },
        {"subject": "I enjoy landscape puzzles with rivers."},
        (
            ("chat", "What kind of picture do I like to piece together?", ("subject",)),
            ("job", "Where should the biggest puzzles go?", ("size",)),
            ("chat", "What does a purple dot on a box mean?", ("missing",)),
            ("job", "What signals the end of trading?", ("session",)),
            ("chat", "I've just finished an exchange. Where does it go?", ("return",)),
            ("job", "How does someone earn a swap token?", ("token",)),
            (
                "job",
                "Explain how to label an incomplete puzzle and where to display large ones.",
                (
                    "missing",
                    "size",
                ),
            ),
            (
                "chat",
                "Tell me how tokens are earned and when the tables close.",
                (
                    "token",
                    "session",
                ),
            ),
            ("job", "How many swap tokens were redeemed this afternoon?", ()),
            ("chat", "How many pieces are in my favourite puzzle?", ()),
            ("chat", "Where can I buy purple stickers?", ()),
            ("job", "What time do the swap tables open?", ()),
        ),
    ),
    Workspace(
        "kopi_keliling",
        {
            "location": "Gerobak kopi berhenti di sisi utara alun-alun.",
            "cup": "Pelanggan yang membawa gelas sendiri mendapat potongan harga.",
            "method": "Pesanan rombongan dicatat lewat pesan singkat.",
            "hours": "Gerobak tutup setelah persediaan susu habis.",
            "minimum": "Pesanan rombongan minimal lima gelas.",
        },
        {
            "choice": "Saya suka kopi susu tanpa es.",
            "receipt": "Saya ingin menerima struk digital.",
        },
        (
            ("chat", "Kopi susu seperti apa yang saya sukai?", ("choice",)),
            ("job", "Gerobak kopi biasanya ada di sebelah mana?", ("location",)),
            ("chat", "Saya bawa gelas dari rumah. Apakah ada diskon?", ("cup",)),
            ("job", "Bagaimana cara memesan untuk rombongan?", ("method",)),
            ("chat", "Kapan gerobak berhenti melayani pembeli?", ("hours",)),
            ("job", "Berapa gelas paling sedikit untuk pesanan rombongan?", ("minimum",)),
            (
                "job",
                "Jelaskan cara memesan dan jumlah minimum untuk rombongan.",
                (
                    "minimum",
                    "method",
                ),
            ),
            (
                "chat",
                "Apa pilihan kopi dan jenis struk yang saya inginkan?",
                (
                    "choice",
                    "receipt",
                ),
            ),
            ("chat", "Berapa harga kopi susu sekarang?", ()),
            ("job", "Apa nama merek susu yang dipakai?", ()),
            ("chat", "Berapa banyak gelas yang saya beli kemarin?", ()),
            ("job", "Siapa pemilik gerobak kopi?", ()),
        ),
    ),
)
