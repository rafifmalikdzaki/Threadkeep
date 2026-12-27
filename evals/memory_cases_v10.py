"""Tenth trial. New realistic workspaces for mixed English and Indonesian questions,
keyword-only answers, unrelated attributes, unmarked requests and multiple notes.
"""

from evals.memory_cases import Workspace
from evals.memory_cases_v9 import HOLDOUT as RETIRED
from evals.memory_cases_v9 import TUNING as PREVIOUS

TUNING = PREVIOUS + RETIRED

HOLDOUT = (
    Workspace(
        "rental_studio",
        {
            "extension": "Studio extensions require written confirmation from the coordinator.",
            "finish": "Leave the studio before the next booking begins.",
            "tape": "Store floor marking tape on the lighting cart.",
            "locker": "Spare microphone clips are inside locker D.",
            "checkin": "The first person to arrive signs the room sheet.",
        },
        {
            "light": "I like the softest setting on the overhead lamps.",
            "arrival": "I prefer to pick up equipment in the afternoon.",
        },
        (
            ("chat", "what overhead lighting do I like", ("light",)),
            ("job", "When do we have to clear the studio?", ("finish",)),
            ("chat", "Where should I put the tape for marking the floor", ("tape",)),
            ("job", "What approval do I need to stay longer?", ("extension",)),
            ("job", "Where are the extra clips for the microphones?", ("locker",)),
            (
                "job",
                "Explain the extension process and who signs in.",
                (
                    "extension",
                    "checkin",
                ),
            ),
            (
                "chat",
                "Give me my lighting and equipment pickup preferences.",
                (
                    "light",
                    "arrival",
                ),
            ),
            ("job", "how much is another hour in the studio", ()),
            ("chat", "Who built the lighting cart?", ()),
            ("chat", "How many lockers do we have?", ()),
        ),
    ),
    Workspace(
        "document_ingest",
        {
            "parse": "Strip running page headers before indexing a PDF.",
            "limit": "A scanned upload can contain at most fifty pages.",
            "manual": "Queue handwritten forms for human transcription.",
            "unknown": "Pages without a visible number keep their original position.",
            "expire": "A replacement upload invalidates the old preview link on submission.",
        },
        {"export": "I want extracted tables in separate CSV files."},
        (
            ("job", "what happens to handwritten forms", ("manual",)),
            ("chat", "Which file type do I prefer for extracted tables?", ("export",)),
            ("job", "What should come off each page before adding a PDF to the index?", ("parse",)),
            ("job", "how many pages can a scanned document include", ("limit",)),
            (
                "chat",
                "How long does the preview link last after a replacement file arrives?",
                ("expire",),
            ),
            ("job", "Where do unnumbered pages go?", ("unknown",)),
            (
                "job",
                "Explain the page limit and how we handle handwritten forms.",
                (
                    "limit",
                    "manual",
                ),
            ),
            ("chat", "What is my preferred scan resolution?", ()),
            ("job", "how many PDF uploads failed today", ()),
            ("chat", "Who designed the preview page?", ()),
        ),
    ),
    Workspace(
        "concert_hall",
        {
            "stand": "Music stands are stored in the corridor outside the green room.",
            "late": "Visitors arriving late are seated at the first interval.",
            "ticket": "Show the booking confirmation at the box office to get tickets.",
            "programme": "Printed programmes cost five pounds.",
            "doors": "The main doors open once the sound check ends.",
        },
        {"seat": "I like an aisle seat in the upper circle."},
        (
            ("chat", "where do I prefer to sit", ("seat",)),
            ("job", "Can someone who missed the beginning get a seat?", ("late",)),
            ("chat", "I booked online. What do I have to show to collect my ticket", ("ticket",)),
            ("job", "When can people enter the hall?", ("doors",)),
            ("chat", "How much does a programme cost?", ("programme",)),
            ("job", "Where will the players find the stands?", ("stand",)),
            (
                "job",
                "Tell guests when the doors open and how late seating works.",
                (
                    "doors",
                    "late",
                ),
            ),
            ("chat", "how many seats are in the upper circle", ()),
            ("job", "Who is conducting tonight?", ()),
            ("chat", "When was the box office renovated?", ()),
        ),
    ),
    Workspace(
        "drum_school",
        {
            "arrival": "Leave shoes on the shelf below the class notice board.",
            "sticks": "Practice sticks are kept in a canvas bag by the door.",
            "rhythm": "A new class starts with a call and response exercise.",
            "group": "Rehearsal groups are limited to eight players.",
            "cancel": "A cancelled class is replaced during the following week.",
        },
        {"tempo": "I prefer to practise slowly with a drum pad."},
        (
            ("chat", "I forgot my sticks. Where are the spares?", ("sticks",)),
            ("chat", "how do I like to practise", ("tempo",)),
            ("job", "Where do learners leave their shoes?", ("arrival",)),
            ("job", "how many players can rehearse together", ("group",)),
            ("job", "What exercise opens the lesson?", ("rhythm",)),
            ("chat", "Our class was called off. When is the replacement?", ("cancel",)),
            (
                "job",
                "Describe storage locations for shoes and practice sticks.",
                (
                    "arrival",
                    "sticks",
                ),
            ),
            ("chat", "What brand of sticks do I normally buy?", ()),
            ("job", "how many people enrolled last term", ()),
            ("chat", "Who teaches the advanced class?", ()),
        ),
    ),
    Workspace(
        "mobile_library_app",
        {
            "cache": "Downloaded titles remain accessible while a loan is active.",
            "sync": "Page position is synced when the reader reconnects.",
            "colour": "The sepia theme uses dark brown text.",
            "share": "Shared reading lists omit private annotations.",
            "font": "Save font overrides separately for each device.",
        },
        {
            "font_choice": "I choose a serif face for reading short stories.",
            "theme": "I prefer a black background when reading after dark.",
        },
        (
            ("job", "Does sharing a reading list disclose my private notes?", ("share",)),
            ("chat", "which background do I like at night", ("theme",)),
            ("job", "My tablet was offline. When will my reading position update", ("sync",)),
            ("job", "How long can I open a downloaded title?", ("cache",)),
            ("job", "Where are custom font settings saved?", ("font",)),
            (
                "chat",
                "Tell me my short story font and night background preferences.",
                (
                    "font_choice",
                    "theme",
                ),
            ),
            (
                "job",
                "Describe offline access and when the app syncs progress.",
                (
                    "cache",
                    "sync",
                ),
            ),
            ("chat", "how many books did I finish last year", ()),
            ("job", "Who owns the shared reading list?", ()),
            ("chat", "How many devices can I register?", ()),
        ),
    ),
    Workspace(
        "produce_coop",
        {
            "time": "Orders for Friday pickup close on Wednesday at noon.",
            "place": "Collect packed vegetable boxes from the loading bay.",
            "credit": "Missing produce is credited to the next order.",
            "size": "A family share contains six seasonal items.",
            "return": "Return empty crates to the driver on the next visit.",
        },
        {"choice": "I usually ask for spinach instead of kale."},
        (
            ("chat", "what do I like in place of kale", ("choice",)),
            ("job", "Where do members pick up packed boxes?", ("place",)),
            ("chat", "One vegetable was missing. How will I be reimbursed?", ("credit",)),
            ("job", "how many items come in the family share", ("size",)),
            ("job", "To whom should members give back the crates?", ("return",)),
            ("job", "When is the cutoff for Friday collection?", ("time",)),
            (
                "chat",
                "Give me the Friday order deadline and pickup point.",
                (
                    "time",
                    "place",
                ),
            ),
            ("job", "How much does a family share cost?", ()),
            ("chat", "who packed my vegetable box", ()),
            ("job", "How many crates went out yesterday?", ()),
        ),
    ),
    Workspace(
        "support_rotations",
        {
            "handoff": "Send a shift summary to the next person on call.",
            "overlap": "Each handover includes a fifteen minute overlap.",
            "swap": "Notify the rota owner before exchanging weekend shifts.",
            "channel": "Post coverage changes in the staffing channel.",
            "urgent": "The current shift keeps urgent tickets until someone accepts them.",
        },
        {
            "reminder": "I like a calendar alert the evening before my shift.",
            "format": "My preferred handover format is a short checklist.",
        },
        (
            ("chat", "when do I want to be reminded about my shift", ("reminder",)),
            ("job", "How long does an urgent ticket stay with the current shift?", ("urgent",)),
            ("job", "Who must be told about swapping Saturday duty?", ("swap",)),
            ("job", "how long is the overlap", ("overlap",)),
            ("job", "Where do we announce a change to coverage?", ("channel",)),
            ("chat", "What do I like a handover to look like?", ("format",)),
            (
                "job",
                "Give the summary recipient and the handover overlap duration.",
                (
                    "handoff",
                    "overlap",
                ),
            ),
            ("chat", "how many urgent tickets are still open", ()),
            ("job", "What is the staffing channel called?", ()),
            ("chat", "Which weekend am I on call next?", ()),
        ),
    ),
    Workspace(
        "kebun_bibit",
        {
            "room": "Simpan pot kosong di bawah meja pembibitan.",
            "time": "Penyiraman dilakukan sesudah matahari terbit.",
            "list": "Tempel daftar bibit baru di pintu gudang.",
            "colour": "Tanda kuning dipakai untuk tanaman yang akan dibagikan.",
            "limit": "Setiap keluarga mendapat dua bibit gratis.",
        },
        {"plant": "Saya paling suka menanam pohon jambu."},
        (
            ("chat", "pohon apa yang paling saya suka tanam", ("plant",)),
            ("job", "Kapan waktu penyiraman?", ("time",)),
            ("job", "berapa jumlah bibit gratis untuk satu keluarga", ("limit",)),
            (
                "chat",
                "Saya sudah memindahkan tanaman. Di mana pot kosong harus disimpan?",
                ("room",),
            ),
            ("job", "Apa arti penanda berwarna kuning?", ("colour",)),
            ("job", "Di mana daftar bibit baru dipasang?", ("list",)),
            (
                "chat",
                "Sebutkan letak daftar bibit dan tempat pot kosong.",
                (
                    "list",
                    "room",
                ),
            ),
            ("job", "siapa yang membawa pot kemarin", ()),
            ("chat", "Berapa harga bibit mangga?", ()),
            ("job", "Ada berapa keluarga yang datang bulan lalu?", ()),
        ),
    ),
    Workspace(
        "search_logs",
        {
            "mask": "Remove email addresses before exporting query logs.",
            "date": "Group queries by the UTC date of submission.",
            "sample": "Sample one request in twenty for manual review.",
            "session": "Rotate the session label at sign out.",
            "schema": "Each record contains a query length and a result count.",
        },
        {"plot": "I like a moving average on the search traffic chart."},
        (
            ("chat", "what smoothing do I prefer for the traffic graph", ("plot",)),
            ("job", "What should be stripped from a log export?", ("mask",)),
            ("job", "How often do we pick a request for review?", ("sample",)),
            ("job", "When does a session label change", ("session",)),
            ("job", "Which date determines a query's group?", ("date",)),
            ("job", "What measurements are included in a record?", ("schema",)),
            (
                "job",
                "Explain date grouping and the export redaction rule.",
                (
                    "date",
                    "mask",
                ),
            ),
            ("chat", "how many queries were submitted this morning", ()),
            ("job", "Who performs the manual review?", ()),
            ("chat", "Which browser do I use for search testing?", ()),
        ),
    ),
    Workspace(
        "portrait_orders",
        {
            "deadline": "Retouch requests close once a client approves the proof.",
            "file": "Deliver final portraits as high resolution JPEG files.",
            "crop": "Leave room above the head for framing.",
            "number": "Include the sitting number on the envelope.",
            "pick": "Finished prints are available from the foyer desk.",
        },
        {"look": "I prefer a matte finish for family portraits."},
        (
            ("chat", "which finish do I want on family prints", ("look",)),
            ("job", "What is the delivery format for final portraits?", ("file",)),
            ("chat", "I approved the proof. Can I still request edits?", ("deadline",)),
            ("job", "Which reference belongs on the envelope?", ("number",)),
            ("job", "where do clients collect prints", ("pick",)),
            ("job", "How should we allow for a frame?", ("crop",)),
            (
                "job",
                "Explain the framing allowance and final file format.",
                (
                    "crop",
                    "file",
                ),
            ),
            ("chat", "How many prints come with a sitting?", ()),
            ("job", "how much does retouching cost", ()),
            ("chat", "What colour background do I like for portraits?", ()),
        ),
    ),
    Workspace(
        "conference_proposals",
        {
            "length": "The session abstract is limited to 250 words.",
            "blind": "Omit speaker names from the blind review copy.",
            "notify": "Contact the lead presenter when a proposal is accepted.",
            "draft": "The submission link stops working at the close of the call.",
            "language": "Write the public programme description in plain English.",
        },
        {
            "slot": "I prefer to present before the lunch break.",
            "subject": "I enjoy sessions about open source maintenance.",
        },
        (
            ("chat", "what conference topics do I enjoy", ("subject",)),
            ("job", "What details must be absent from the review copy?", ("blind",)),
            ("job", "Who gets an acceptance message?", ("notify",)),
            ("job", "how long does the submission link stay valid", ("draft",)),
            ("job", "How many words may an abstract have?", ("length",)),
            (
                "chat",
                "Give my talk time preference and favourite session topic.",
                (
                    "slot",
                    "subject",
                ),
            ),
            (
                "job",
                "Describe the programme writing style and the abstract length limit.",
                (
                    "language",
                    "length",
                ),
            ),
            ("chat", "How many abstracts did I submit?", ()),
            ("job", "when does the call for proposals open", ()),
            ("chat", "Who is the lead presenter for the keynote?", ()),
        ),
    ),
    Workspace(
        "perpustakaan_audio",
        {
            "file": "Rekaman cerita disimpan sebagai berkas MP3.",
            "length": "Satu rekaman berdurasi paling lama sepuluh menit.",
            "tag": "Nama narator ditulis pada kolom pengisi suara.",
            "publish": "Cerita baru tersedia setelah editor menyetujui rekaman.",
            "room": "Gunakan bilik depan untuk merekam cerita anak.",
        },
        {"speed": "Saya lebih suka mendengarkan cerita dengan kecepatan normal."},
        (
            ("chat", "kecepatan seperti apa yang saya suka saat mendengar cerita", ("speed",)),
            ("job", "Di mana tempat merekam cerita untuk anak?", ("room",)),
            ("job", "berapa lama batas durasi setiap rekaman", ("length",)),
            ("job", "Format apa yang dipakai untuk berkas cerita?", ("file",)),
            ("chat", "Kapan cerita baru dapat didengarkan?", ("publish",)),
            ("job", "Di kolom mana kita menulis nama narator?", ("tag",)),
            (
                "job",
                "Jelaskan format berkas dan panjang rekaman yang diizinkan.",
                (
                    "file",
                    "length",
                ),
            ),
            ("chat", "siapa editor cerita terakhir saya", ()),
            ("job", "Berapa banyak cerita yang sudah tersedia?", ()),
            ("chat", "Apa judul cerita favorit saya?", ()),
        ),
    ),
)
