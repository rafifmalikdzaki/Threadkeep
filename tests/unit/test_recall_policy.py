"""The learning surface is ranking and a smaller context budget only."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import (
    BALANCED,
    BASELINE,
    CAREFUL,
    COMBINED,
    CONSERVATIVE,
    CONTEXTUAL,
    EVIDENCE,
    FOCUSED,
    GROUNDED,
    INTENT,
    PAIRED,
    POLICIES,
    POSITIVE,
    PRECISE,
    SELECTIVE,
    SPECIFIC,
    STEADY,
    RankedNotes,
    Support,
    assessable,
    reader_question,
    support_queries,
)

NOW = datetime(2026, 12, 27, tzinfo=UTC)


def record(key: str) -> MemoryRecord:
    return MemoryRecord(
        memory_id=key,
        tenant_id="one",
        owner_principal_id="owner",
        kind=MemoryKind.SEMANTIC,
        scope="private",
        content=f"{key} Authorization: Bearer dont-include-this " + ("context " * 120),
        source_event_id="manual",
        valid_from=NOW,
        created_at=NOW,
        confidence=Decimal(1),
        corroborated=True,
    )


@pytest.mark.parametrize("policy", POLICIES.values(), ids=lambda p: p.name)
def test_profiles_respect_scope_bounds_and_feedback(policy):
    notes = {key: record(key) for key in ("a", "b", "c", "d", "missing")}
    pool = RankedNotes(notes, ["a", "b", "c"], ["b", "d", "a"], "mem0")
    selected = pool.select(policy, {"a": "prefer", "b": "hide", "missing": "prefer"})
    assert selected[0].memory_id == "a"
    assert not {n.memory_id for n in selected}.intersection({"b", "missing"})
    assert len(selected) <= policy.limit <= 3
    assert all(len(n.content) <= 320 and "dont-include" not in n.content for n in selected)
    degraded = RankedNotes(notes, pool.lexical, [], "postgres-fallback")
    assert [m.memory_id for m in degraded.select(policy)] == ["a", "b", "c"]


def test_duplicate_and_removed_notes_are_excluded():
    first = record("one")
    second = first.model_copy(update={"memory_id": "two"})
    matches = RankedNotes({"one": first, "two": second}, ["one", "two", "gone"], [], "postgres")
    assert [m.memory_id for m in matches.select(POLICIES["hybrid-3"])] == ["one"]


def test_anchor_requires_an_unambiguous_independent_first_hit():
    policy = POLICIES["anchored-3"]
    pool = RankedNotes({}, ["a"], ["a", "b"], "mem0")
    assert pool.order(policy) == ["a"]
    for lexical in ([], ["b"], ["a", "b"]):
        uncertain = RankedNotes({}, lexical, ["a", "b"], "mem0")
        assert uncertain.order(policy) == uncertain.order()


def test_guarded_retains_leaders_and_any_third_lexical_match():
    policy = POLICIES["guarded-3"]
    semantic = ["a", "b", "c"]
    for lexical in (["a"], ["a", "b"]):
        assert RankedNotes({}, lexical, semantic, "mem0").order(policy) == ["a", "b"]
    for lexical in ([], ["b"], ["a", "b", "c"]):
        pool = RankedNotes({}, lexical, semantic, "mem0")
        assert pool.order(policy) == pool.order()


def test_focused_filters_after_the_budget_and_never_fills_empty_slots():
    notes = {key: record(key) for key in ("a", "b", "c", "d")}
    support = Support(
        "Who should receive the itinerary?", ({"a": 800, "b": 700, "c": 590, "d": 790},)
    )
    pool = RankedNotes(notes, [], ["a", "b", "c", "d"], "mem0", support)
    assert [m.memory_id for m in pool.select(BASELINE)] == ["a", "b", "c"]
    assert [m.memory_id for m in pool.select(FOCUSED)] == ["a"]
    preferred = pool.select(FOCUSED, {"b": "prefer", "a": "hide"})
    assert [m.memory_id for m in preferred] == ["b", "d"]
    assert replace(pool, support=None).select(FOCUSED) == pool.select(BASELINE)
    sql = replace(pool, backend="postgres-fallback", lexical=["b", "c"])
    assert sql.select(FOCUSED) == sql.select(BASELINE)


def test_focused_can_abstain_without_losing_agreement_or_a_sole_paraphrase():
    notes = {key: record(key) for key in ("a", "b")}
    query = "What is the department address?"
    weak = Support(query, ({"b": 639, "a": 594},))
    pool = RankedNotes(notes, ["a"], ["b", "a"], "mem0", weak)
    assert not pool.select(FOCUSED)
    agree = replace(pool, lexical=["b", "a"])
    assert [m.memory_id for m in agree.select(FOCUSED)] == ["b"]
    solo = replace(pool, lexical=[], semantic=["b"], support=Support(query, ({"b": 580},)))
    assert solo.select(FOCUSED) == solo.select(BASELINE)
    assert weak.keeps(record("b"), ["b"])
    assert Support(query, ({"a": 739, "b": 640},)).keeps(record("b"), [])


def test_focused_preserves_compound_questions_identifiers_and_direct_lookups():
    note = record("x").model_copy(update={"content": "Unit AB-17 is in the west wing."})
    for query in (
        "west wing",
        "in the west wing",
        "What is AB-17?",
        "Who orders parts and who pays?",
        "Compare rooms A, B, C",
        "One. Two. Three. Four.",
    ):
        assert Support(query, ({},)).keeps(note, ["x"])
    assert not Support("Which unit is AB-170?", ({},)).keeps(note, ["x"])


def test_additional_sentences_can_rescue_but_never_introduce_a_note():
    notes = {key: record(key) for key in ("a", "b", "c")}
    q = "One more thing. Who orders parts?"
    assert support_queries(q) == ("One more thing.", "Who orders parts?")
    assert support_queries("One. Two. Three. Four.") == ()
    assert support_queries("Which date and time?") == ()
    views = ({"a": 604, "b": 580}, {}, {"b": 740, "c": 800})
    pool = RankedNotes(notes, [], ["a", "b"], "mem0", Support(q, views))
    assert [m.memory_id for m in pool.select(FOCUSED)] == ["b"]


def test_precise_preserves_weak_semantic_leader_and_strong_answer_without_refill():
    q = "I am running behind. Is there another train?"
    assert assessable(q)
    notes = {key: record(key) for key in ("a", "b", "c", "d")}
    views = ({"a": 585, "b": 575, "c": 572, "d": 571}, {}, {})
    support = Support(q, views, {"a": -500, "b": -3200, "c": 5000})
    pool = RankedNotes(notes, [], list(notes), "mem0", support)
    assert [n.memory_id for n in pool.select(PRECISE)] == ["a", "c"]
    assert not pool.select(FOCUSED)
    unavailable = replace(pool, support=replace(support, answers=None))
    assert unavailable.effective_policy(PRECISE) == BASELINE
    assert unavailable.select(PRECISE) == pool.select(BASELINE)


def test_precise_can_veto_a_topical_match_but_preserves_a_readers_override():
    q = "How long does the ferry crossing take?"
    note = record("ferry").model_copy(update={"content": "The ferry arrives at the west pier."})
    match = Support(q, ({"ferry": 800},), {"ferry": -10001})
    pool = RankedNotes({"ferry": note}, ["ferry"], ["ferry"], "mem0", match)
    assert not pool.select(PRECISE)
    assert pool.select(PRECISE, {"ferry": "prefer"}) == [note]
    assert not pool.select(PRECISE, {"ferry": "hide"})
    assert replace(pool, support=replace(match, answers={"ferry": -10000})).select(PRECISE)
    assert not assessable("ferry timetable")
    assert not assessable("Which pier and what time?")
    assert not assessable("What?")


@pytest.mark.parametrize(
    ("question", "text", "keep"),
    [
        ("How many days are left?", "Find the calendar in the lounge.", False),
        ("How much is a pass?", "Buy a pass at reception.", False),
        ("How much does entry cost?", "Tickets are free for visitors.", True),
        ("How often do inspections happen?", "Inspect the gate twice a week.", True),
        ("How long is the break?", "The break lasts fifteen minutes.", True),
        ("How many chairs are available?", "There are 12 folding chairs.", True),
        ("How much is admission?", "Rates depend on the venue.", True),
        ("Berapa harga tiket?", "Tiket masuk dibeli di loket.", False),
        ("Berapa harga tiket?", "Tiket anak gratis.", True),
        ("Which tea do I prefer?", "Tea is served in the lobby.", False),
        ("Which tea do I prefer?", "The owner prefers white tea.", True),
        ("I prefer tea. Where is it served?", "Tea is served in the lobby.", True),
        ("How much is admission and where is it?", "Look for the east gate.", True),
        ("How much is it? Where do visitors pay?", "Look for the east gate.", True),
    ],
)
def test_grounded_checks_the_requested_fact_without_overruling_preferences(question, text, keep):
    note = record("a").model_copy(update={"scope": "tenant", "content": text})
    evidence = Support(question, ({"a": 780},), {"a": -3200})
    pool = RankedNotes({"a": note}, ["a"], ["a"], "mem0", evidence)
    assert bool(pool.select(GROUNDED)) == keep
    assert bool(pool.select(SELECTIVE)) == keep
    assert pool.select(GROUNDED, {"a": "prefer"}) == [note]
    assert not pool.select(GROUNDED, {"a": "hide"})
    assert pool.select(PRECISE) == [note]
    assert replace(pool, support=replace(evidence, answers=None)).select(GROUNDED) == [note]


def test_grounded_keeps_terse_private_preferences_and_explicit_references():
    tea = record("a").model_copy(update={"content": "White tea."})
    ticket = record("b").model_copy(update={"scope": "tenant", "content": "Order A-39 is ready."})
    assert Support("Which tea do I like?", ({"a": 750},), {"a": -5100}).keeps(tea, [], GROUNDED)
    assert Support("What is A-39?", ({"b": 750},), {"b": -11000}).keeps(ticket, ["b"], GROUNDED)


def test_grounded_preserves_contextual_matches_including_a_weak_near_tie():
    # All three were returned by the whole prompt. Fragments alone miss both
    # the strongest positive answer and an almost tied paraphrase.
    support = Support(
        "I have a suitcase. Where does it go?",
        ({"a": 609, "b": 590, "c": 573}, {}, {"a": 669}),
        {"a": -3100, "b": 800, "c": 2450},
    )
    for key in ("b", "c"):
        assert not support.keeps(record(key), [], PRECISE)
        assert support.keeps(record(key), [], GROUNDED)


def test_grounded_can_discard_a_competing_topic_only_with_strong_contrary_evidence():
    topic = record("a")
    evidence = Support(
        "Where are invoices archived?",
        ({"a": 763, "b": 750},),
        {"a": -1200, "b": 9000},
    )
    assert not evidence.keeps(topic, ["a"], GROUNDED)
    assert replace(evidence, answers={"a": -1200, "b": 8999}).keeps(topic, ["a"], GROUNDED)
    assert replace(evidence, answers={"a": -1200}).keeps(topic, ["a"], GROUNDED)


def test_selective_preserves_implicit_answers_that_both_searches_put_first():
    q = "How long do we keep prediction inputs?"
    note = record("keep").model_copy(
        update={"content": "The service discards prediction inputs immediately."}
    )
    support = Support(q, ({"keep": 633, "other": 620},), {"keep": -11771, "other": -8571})
    assert not support.keeps(note, ["keep"], GROUNDED)
    assert support.keeps(note, ["keep"], SELECTIVE)
    assert not support.keeps(note, ["other"], SELECTIVE)
    strong = replace(support, views=({"keep": 726, "other": 650},))
    assert strong.keeps(note, [], SELECTIVE)
    # Both rankings can agree on the topic of a question with no answer.
    missing = note.model_copy(update={"content": "Prediction inputs are compressed."})
    assert not strong.keeps(missing, ["keep"], SELECTIVE)


def test_selective_protects_file_references_and_tied_positive_evidence():
    note = record("a").model_copy(update={"content": "Load the list from contacts.tsv."})
    ref = Support("What reads contacts.tsv?", ({"b": 760},), {"a": -11500})
    assert ref.keeps(note, ["a"], SELECTIVE)
    assert not replace(ref, query="What reads contacts.txt?").keeps(note, ["a"], SELECTIVE)
    close = Support(
        "Where are names stored?",
        ({"b": 605, "a": 589},),
        {"a": 880, "b": 920},
    )
    assert close.keeps(note, [], SELECTIVE)
    assert not close.keeps(note, [], GROUNDED)


@pytest.mark.parametrize(
    ("question", "text", "keep"),
    [
        ("How long is a reservation valid?", "The pass expires on entry.", True),
        ("How often is the roster renewed?", "Registration triggers renewal.", True),
        ("How many visitors are booked?", "The club welcomes visitors.", False),
        ("How many visitors are admitted?", "We accept everyone.", True),
        ("How many entrances are open?", "There are two staffed entrances.", True),
        ("Berapa jumlah tim?", "Peserta harus mendaftar.", False),
        ("Which snack do I prefer?", "Snacks are served at reception.", False),
    ],
)
def test_careful_distinguishes_a_missing_count_from_an_implicit_answer(question, text, keep):
    note = record("n").model_copy(update={"scope": "tenant", "content": text})
    support = Support(question, ({"n": 631, "t": 615},), {"n": -15100})
    pool = RankedNotes({"n": note}, ["n"], ["n"], "mem0", support)
    assert bool(pool.select(CAREFUL)) == keep
    assert pool.select(CAREFUL, {"n": "prefer"}) == [note]
    assert not pool.select(CAREFUL, {"n": "hide"})
    assert replace(pool, support=replace(support, answers=None)).select(CAREFUL) == [note]


def test_careful_protects_an_implicit_paraphrase_without_rescuing_every_match():
    query = "How long is the original valid?"
    support = Support(query, ({"first": 640, "other": 611},), {"first": -15000, "other": -13200})
    first = record("first").model_copy(
        update={"content": "A replacement voids the original on receipt."}
    )
    unrelated = record("other").model_copy(update={"content": "The original was hand written."})
    assert support.keeps(first, [], CAREFUL)
    assert not support.keeps(unrelated, [], CAREFUL)
    assert not support.keeps(first, ["first"], SELECTIVE)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("where is the archive", "where is the archive?"),
        ("Something came up. Can I reschedule", "Something came up. Can I reschedule?"),
        ("berapa harga tiket", "berapa harga tiket?"),
        ("Which token is valid?", "Which token is valid?"),
        ("Which file? Keep it", "Which file? Keep it"),
        ("Do this now.", "Do this now."),
        ("campus lane", "campus lane"),
        ("What " + "a" * 507, "What " + "a" * 507),
    ],
)
def test_only_the_reader_can_infer_unmarked_questions(query, expected):
    assert reader_question(query) == expected
    assert reader_question(expected) == expected
    assert not assessable("where is the desk and what is the fee")


def test_balanced_protects_the_best_weak_answer_after_a_punctuation_rank_swap():
    evidence = Support(
        "I missed the start. Can I still get in",
        ({"stub": 603, "entry": 594}, {}, {"stub": 602, "entry": 583}),
        {"stub": -1778, "entry": -683},
    )
    entrance = record("entry").model_copy(
        update={"content": "Late entry is allowed only during the trailers."}
    )
    assert not evidence.keeps(entrance, [], CAREFUL)
    assert evidence.keeps(entrance, [], BALANCED)
    assert replace(evidence, answers={}).keeps(entrance, [], BALANCED)
    unrelated = replace(evidence, answers={"stub": 12000, "entry": -3000})
    assert not unrelated.keeps(entrance, [], BALANCED)


@pytest.mark.parametrize(
    ("question", "statement", "margin", "expected"),
    [
        ("Who delivers the mail?", "Mail goes in the blue tray.", -15000, False),
        ("Who delivers the mail?", "Mail is delivered by a courier.", 6500, True),
        ("how much is admission", "Pay at the ticket window before entry.", -1500, False),
        ("how much is admission", "Admission is free.", -1500, True),
        ("how many tickets were sold", "Sales closed at noon.", -1800, False),
        ("how many tickets were sold", "Sales exceeded a hundred.", -1800, True),
        ("berapa harga teh", "Teh panas disajikan setiap hari.", -2700, False),
        ("berapa harga teh", "Teh panas gratis.", -2700, True),
        ("when does practice end", "Practice ends on the whistle.", -14000, True),
    ],
)
def test_balanced_filters_absent_facts_but_honours_reader_choices(
    question, statement, margin, expected
):
    note = record("a").model_copy(update={"content": statement})
    evidence = Support(question, ({"a": 800},), {"a": margin})
    pool = RankedNotes({"a": note}, ["a"], ["a"], "mem0", evidence)
    assert bool(pool.select(BALANCED)) == expected
    assert not pool.select(BALANCED, {"a": "hide"})
    assert pool.select(BALANCED, {"a": "prefer"}) == [note]


@pytest.mark.parametrize("semantic", [{}, {"other": 570}])
def test_steady_preserves_an_independent_keyword_answer(semantic):
    note = record("event").model_copy(update={"content": "The showcase follows dinner."})
    evidence = Support("When are the demos?", (semantic,), {"event": -2751})
    assert not evidence.keeps(note, ["event"], BALANCED)
    assert evidence.keeps(note, ["event"], STEADY)
    assert not replace(evidence, query="How many demos are scheduled?").keeps(
        note, ["event"], STEADY
    )


def test_steady_leaves_unscored_prompts_alone_and_does_not_refill():
    notes = {
        key: record(key).model_copy(update={"content": f"Hall {key} is open."}) for key in "abcd"
    }
    support = Support("Find the plan", ({"a": 604, "b": 572, "d": 571},), {})
    pool = RankedNotes(notes, ["a", "c"], ["a", "b", "d"], "mem0", support)
    assert pool.select(STEADY) == pool.select(BASELINE)
    assert len(pool.select(STEADY)) == 3
    rated = replace(
        support, query="How many tickets remain", answers={"a": -9000, "b": -4000, "c": -3000}
    )
    checked = replace(pool, support=rated)
    assert not checked.select(STEADY)
    assert checked.select(STEADY, {"b": "prefer"}) == [notes["b"]]
    assert replace(pool, support=replace(rated, answers=None)).effective_policy(STEADY) == BASELINE


@pytest.mark.parametrize(
    ("question", "statement", "margin", "expected"),
    [
        ("How many lockers are there?", "Clipboards go in locker D.", 76, False),
        ("How many rooms can we hire?", "Room hire ends at 9 pm.", -20, False),
        ("How many people may attend?", "A radio check lasts forty minutes.", -20, False),
        ("How many minutes may I park?", "The meter allows forty minutes.", -20, True),
        ("How many guides will attend?", "Anya and Luca are our guides.", 990, True),
        ("How many copies do we get?", "A pair of copies is included.", -300, True),
        ("How many people fit?", "There is no limit.", -700, True),
        ("How many days can I book?", "You can book up to 14 days.", -2000, True),
        ("How much does parking cost?", "Parking opens at 6:30 am.", -50, False),
        ("How much does parking cost?", "Parking is free until 9 am.", -50, True),
        ("How much does parking cost?", "Bring £3 for two hours.", -50, True),
        ("How much does parking cost?", "Pay 25 at the desk.", -50, True),
        ("berapa biaya masuk", "Pintu masuk ditutup dua jam setelah acara dimulai.", -20, False),
        ("berapa biaya masuk", "Masuk gratis sampai jam 9 pagi.", -20, True),
        ("berapa banyak meja", "Ada enam meja di sini.", -20, True),
        ("When was the centre built?", "Pick up a map from the centre.", -14000, False),
        ("When was the centre built?", "Construction finished in June.", -14000, True),
        ("When can I get in?", "Doors open with the first bell.", -14000, True),
        ("When will I get a warning?", "Warn me halfway through my allowance.", -8300, True),
        ("How many copies?", "The store has a back room.", 1000, True),
    ],
)
def test_specific_requires_evidence_of_the_requested_fact(question, statement, margin, expected):
    note = record("doc").model_copy(update={"content": statement})
    evidence = Support(question, ({"doc": 818},), {"doc": margin})
    pool = RankedNotes({"doc": note}, ["doc"], ["doc"], "mem0", evidence)
    assert bool(pool.select(SPECIFIC)) == expected
    assert pool.select(SPECIFIC, {"doc": "prefer"}) == [note]
    assert pool.select(SPECIFIC, {"doc": "hide"}) == []


def test_competing_answers_do_not_displace_independent_agreement_or_a_second_question():
    source = record("x").model_copy(update={"content": "Bring a spare badge."})
    support = Support("Where do I park?", ({"lot": 730, "x": 711},), {"lot": 6100, "x": -4100})
    assert support.keeps(source, ["x"], STEADY)
    assert not support.keeps(source, ["x"], SPECIFIC)
    assert replace(support, views=({"x": 759, "lot": 755},)).keeps(source, ["x"], SPECIFIC)
    assert replace(support, query="Where do I park? What do I bring?").keeps(
        source, ["x"], SPECIFIC
    )
    assert replace(support, answers=None).keeps(source, ["x"], SPECIFIC)


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("how much will the crossing cost me", "Passengers pay nothing on a Sunday."),
        ("How much is the course?", "Tuition is covered by a sponsorship."),
        ("berapa biaya parkir", "Parkir tidak dipungut biaya."),
        ("How many guides are on duty?", "Carl and Mira run today's visit."),
        ("Di mana tempat berkumpul?", "Semua berkumpul di aula."),
        ("Which entrance do I take?", "Take the one alongside the clock tower."),
    ],
)
@pytest.mark.parametrize(
    "policy", [EVIDENCE, CONTEXTUAL, PAIRED, INTENT, POSITIVE, CONSERVATIVE, COMBINED]
)
def test_agreement_and_implicit_amounts_can_survive_low_reader_scores(question, text, policy):
    note = record("answer").model_copy(update={"content": text})
    evidence = Support(question, ({"answer": 720},), {"answer": -12600})
    assert evidence.keeps(note, ["answer"], policy)
    pool = RankedNotes({"answer": note}, ["answer"], ["answer"], "mem0", evidence)
    assert pool.select(policy) == [note]
    assert not pool.select(policy, {"answer": "hide"})


def test_supported_profiles_still_use_only_the_original_rankings():
    assert len(POLICIES) == len(set(POLICIES.values()))
    for n in (1, 2, 3):
        policy = POLICIES[f"supported-{n}"]
        assert not policy.uses_scores
        assert RankedNotes({}, ["one", "two"], ["two", "three"], "mem0").order(policy) == ["two"]


@pytest.mark.parametrize("policy", [PAIRED, INTENT, POSITIVE, CONSERVATIVE, COMBINED])
def test_weak_tie_from_conversational_framing_needs_independent_support(policy):
    answer = record("entry").model_copy(update={"content": "Enter during the trailers."})
    extra = record("stubs").model_copy(update={"content": "Keep ticket stubs until the end."})
    frame = Support(
        "I missed the start. Can I still get in?",
        ({"entry": 585, "stubs": 575}, {}, {}),
        {"entry": -683, "stubs": -1778},
    )
    assert frame.keeps(answer, [], policy)
    assert not frame.keeps(extra, [], policy)
    assert frame.keeps(extra, ["other", "stubs"], policy)
    echoed = replace(frame, views=(frame.views[0], {}, {"stubs": 590}))
    assert echoed.keeps(extra, [], policy)


def test_paired_protects_close_paraphrases_and_discards_a_distant_semantic_follower():
    answer = record("answer").model_copy(update={"content": "The queue ends near the statue."})
    question = "Where can I join the line?"
    close = Support(question, ({"one": 607, "answer": 591},), {"one": -600, "answer": -1200})
    assert not close.keeps(answer, [], CONTEXTUAL)
    assert close.keeps(answer, [], PAIRED)
    assert not replace(close, answers={"one": 4500, "answer": -1200}).keeps(answer, [], PAIRED)

    # A weak semantic-only follower trails on both measures. Additional
    # support from SQL or the relevant sentence changes that conclusion.
    distant = Support(question, ({"one": 738, "answer": 655},), {"one": 1800, "answer": -1500})
    assert distant.keeps(answer, [], CONTEXTUAL)
    assert not distant.keeps(answer, [], PAIRED)
    assert distant.keeps(answer, ["other", "answer"], PAIRED)
    assert replace(distant, views=(*distant.views, {"answer": 655})).keeps(answer, [], PAIRED)


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("How much should we pay for lunch?", "Our host covers the cost of lunch."),
        ("How much is the lesson?", "Lessons are sponsored by a local association."),
        ("Berapa biaya pinjam buku?", "Peminjaman buku termasuk dalam iuran tahunan."),
        ("Berapa harga makan siang?", "Makan siang disubsidi oleh panitia."),
    ],
)
def test_paired_recognizes_costs_without_explicit_prices(question, text):
    note = record("a").model_copy(update={"content": text})
    evidence = Support(question, ({"a": 804},), {"a": -6200})
    pool = RankedNotes({"a": note}, ["a"], ["a"], "mem0", evidence)
    assert pool.select(PAIRED) == [note]
    assert not pool.select(PAIRED, {"a": "hide"})
    unrelated = note.model_copy(update={"content": "The doors open in the morning."})
    assert not evidence.keeps(unrelated, ["a"], PAIRED)


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("Where should I wait? Can you check?", "Stay beside the second entrance."),
        ("Di mana saya bisa mengambil paket?", "Bungkusan ada di samping tangga."),
        ("I lost the map. Where is the pier?", "Follow the path behind the cafe."),
    ],
)
def test_location_evidence_protects_existing_matches_only(question, answer):
    place = record("place").model_copy(update={"content": answer})
    different = record("d").model_copy(update={"content": "Our doors close in May."})
    evidence = Support(
        question, ({"x": 705, "place": 580, "d": 579},), {"x": 4200, "place": -7600, "d": -7580}
    )
    assert not evidence.keeps(place, [], PAIRED)
    assert evidence.keeps(place, [], INTENT)
    assert not evidence.keeps(different, [], INTENT)
    unranked = RankedNotes({"place": place}, [], [], "mem0", evidence)
    assert not unranked.select(INTENT, {"place": "prefer"})


def test_an_independent_answer_can_beat_a_weak_topical_match():
    answer = record("d").model_copy(update={"content": "The extension ends in June."})
    support = Support(
        "When does extra time run out?", ({"x": 784, "d": 592},), {"x": -7200, "d": -1400}
    )
    assert not support.keeps(answer, [], PAIRED)
    assert support.keeps(answer, [], INTENT)
    # Without a plausible answer, a relative lead is not enough.
    assert not replace(support, answers={"x": -7200, "d": -6600}).keeps(answer, [], INTENT)


def test_replay_reuses_only_the_unpersonalized_shortlist(monkeypatch):
    from threadkeep_runtime import memory

    notes = {k: record(k) for k in ("a", "b", "c", "d")}
    ranks = RankedNotes(
        notes,
        list(notes),
        list(notes),
        "mem0",
        Support("reference", ({"a": 775, "b": 726, "c": 700},), {}),
    )
    called = []
    original = memory.snippet

    def track(note):
        called.append(note.memory_id)
        return original(note)

    monkeypatch.setattr(memory, "snippet", track)
    selector = memory.NoteSelector(ranks)
    initial = selector.select(BASELINE)
    assert [n.memory_id for n in initial] == ["a", "b", "c"]
    initial.clear()
    for policy in (INTENT, PAIRED, BASELINE):
        assert [n.memory_id for n in selector.select(policy)] == ["a", "b", "c"]
    assert called == ["a", "b", "c"]
    assert [n.memory_id for n in selector.select(INTENT, {"a": "hide", "d": "prefer"})] == [
        "d",
        "b",
        "c",
    ]
    assert called[-3:] == ["d", "b", "c"]
    assert len(selector.select(POLICIES["hybrid-1"])) == 1
    assert [n.memory_id for n in selector.select(INTENT)] == ["a", "b", "c"]
    # A new live call must not share a previously prepared set of excerpts.
    called.clear()
    assert ranks.select(INTENT)
    assert ranks.select(INTENT)
    assert called == ["a", "b", "c"] * 2


@pytest.mark.parametrize("margin", [1, 2400, 4999, 5000])
@pytest.mark.parametrize("policy", [POSITIVE, CONSERVATIVE, COMBINED])
def test_positive_answers_survive_a_stronger_competitor_even_without_embedding_support(
    margin, policy
):
    answer = record("line").model_copy(update={"content": "Your notice arrives on Friday."})
    support = Support("When will I hear back?", ({"other": 750},), {"other": 8400, "line": margin})
    ranks = RankedNotes({"line": answer}, ["other", "line"], ["other"], "mem0", support)
    assert support.keeps(answer, ranks.lexical, policy)
    assert ranks.select(policy) == [answer]
    assert ranks.select(policy, {"line": "hide"}) == []
    assert not replace(support, answers={"other": 8400, "line": -4400}).keeps(
        answer, ranks.lexical, policy
    )


@pytest.mark.parametrize(
    ("question", "text", "scope", "lexical", "dense", "margin"),
    [
        (
            "How do I prefer to read invoices?",
            "I like paper copies.",
            "private",
            [],
            {"x": 603, "a": 580},
            -4800,
        ),
        (
            "How much ink is required?",
            "Leave the cartridge full.",
            "tenant",
            ["a"],
            {"a": 780},
            -3500,
        ),
        (
            "Siapa yang menangani pesanan?",
            "Pesanan ditangani oleh pemilik toko.",
            "tenant",
            ["x", "a"],
            {"a": 730, "x": 725},
            -9500,
        ),
    ],
)
@pytest.mark.parametrize("policy", [CONSERVATIVE, COMBINED])
def test_independent_support_retains_implicit_matches(
    question, text, scope, lexical, dense, margin, policy
):
    note = record("a").model_copy(update={"content": text, "scope": scope})
    evidence = Support(question, (dense,), {"a": margin, "x": -400})
    pool = RankedNotes({"a": note}, lexical, list(dense), "mem0", evidence)
    assert not pool.select(POSITIVE)
    assert pool.select(policy) == [note]
    assert not pool.select(policy, {"a": "hide"})
    assert not replace(pool, notes={}).select(policy)


@pytest.mark.parametrize("policy", [CONSERVATIVE, COMBINED])
def test_agreement_on_topic_does_not_establish_a_count_or_preference(policy):
    location = record("gate").model_copy(
        update={"scope": "tenant", "content": "The turnstile is next to the elevators."}
    )
    for question in ("How many turnstiles are there?", "Which turnstile do I prefer?"):
        support = Support(question, ({"gate": 865},), {"gate": -8660})
        assert not support.keeps(location, ["gate"], policy)


@pytest.mark.parametrize(
    ("question", "constraint"),
    [
        ("Can I charge my phone at my table?", "There are no electrical sockets in the cafe."),
        ("May we leave the courtyard?", "Visitors must remain inside the gates until noon."),
        ("Apakah ada layanan malam?", "Kami tidak melayani penumpang setelah pukul tujuh."),
    ],
)
def test_permission_questions_allow_an_indirect_answer(question, constraint):
    answer = record("rule").model_copy(update={"content": constraint, "scope": "tenant"})
    unrelated = record("other").model_copy(update={"content": "Tables are numbered."})
    evidence = Support(
        question,
        ({"leader": 650, "rule": 577, "other": 572},),
        {"leader": -3100, "rule": -7500, "other": -7500},
    )
    assert evidence.keeps(answer, ["leader"], COMBINED)
    assert not evidence.keeps(unrelated, ["leader"], COMBINED)
    assert not RankedNotes({}, [], [], "mem0", evidence).select(COMBINED, {"rule": "prefer"})


@pytest.mark.parametrize(
    "question", ["Berapa kursus bisa saya pilih?", "berapa kursus bisa saya pilih"]
)
def test_first_person_count_is_not_a_shared_preference(question):
    note = record("courses").model_copy(
        update={"content": "Setiap peserta mendapat dua kursus.", "scope": "tenant"}
    )
    support = Support(question, ({"courses": 806, "x": 750},), {"courses": -860, "x": -548})
    pool = RankedNotes({"courses": note}, ["courses", "x"], ["courses", "x"], "mem0", support)
    assert not pool.select(CONSERVATIVE)
    assert pool.select(COMBINED) == [note]
    assert not pool.select(COMBINED, {"courses": "hide"})
