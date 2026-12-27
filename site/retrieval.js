"use strict";
function renderReview(report) {
  const $ = (id) => document.getElementById(id);
  function add(parent, tag, message, style) {
    const el = document.createElement(tag);
    if (message !== undefined) el.textContent = message;
    if (style) el.className = style;
    parent.append(el);
    return el;
  }
  const baseline = report.old,
    filteredTotals = report.now,
    removed = baseline.irrelevant_selected - filteredTotals.irrelevant_selected,
    spaces = [...new Set(report.rows.map((x) => x.space))].sort();
  const pretty = (x) => x.toLocaleString("en-US");
  $("chart").setAttribute(
    "aria-label",
    `Hybrid returned ${baseline.relevant_selected} relevant and ${baseline.irrelevant_selected} irrelevant notes. ` +
      `${report.policy} returned ${filteredTotals.relevant_selected} relevant and ${filteredTotals.irrelevant_selected} irrelevant notes.`,
  );
  $("lead").textContent =
    `On ${filteredTotals.queries} fresh synthetic questions, ${report.policy} removed ${removed} of ${baseline.irrelevant_selected} irrelevant notes ` +
    `and kept all ${baseline.relevant_selected} useful matches. Both methods found ${filteredTotals.relevant_selected} of ${filteredTotals.relevant_notes} ` +
    `relevant notes across ${spaces.length} workspaces. `;
  add(
    $("lead"),
    "strong",
    `The filter still returned notes for ${filteredTotals.no_match_queries - filteredTotals.correct_abstentions} of ${filteredTotals.no_match_queries} questions with no answer.`,
  );
  $("policy").textContent = report.policy;
  for (const [name, x] of [
    ["Hybrid", baseline],
    [report.policy, filteredTotals],
  ]) {
    const group = add($("chart"), "div", undefined, "barrow");
    add(group, "span", name);
    const bar = add(group, "div", undefined, "bar");
    for (const [v, css] of [
      [x.relevant_selected, "good"],
      [x.irrelevant_selected, "bad"],
    ]) {
      const block = add(bar, "b", pretty(v), css);
      block.style.width =
        (v * 100) /
          (baseline.relevant_selected + baseline.irrelevant_selected) +
        "%";
    }
  }
  for (const [label, value] of [
    ["Precision", (x) => x.pct],
    [
      "Correctly empty",
      (x) => x.correct_abstentions + " / " + x.no_match_queries,
    ],
    ["Exact matches", (x) => x.correct_sets + " / " + x.queries],
    ["Snippet bytes", (x) => pretty(x.snippet_bytes)],
  ]) {
    const row = add(document.querySelector("tbody"), "tr");
    add(row, "th", label).scope = "row";
    for (const x of [baseline, filteredTotals]) add(row, "td", value(x));
  }
  const languages = [
    ...new Set(report.rows.map((x) => x.language).filter(Boolean)),
  ];
  if (languages.length > 1) {
    const group = add($("space"), "optgroup");
    group.label = "Language";
    for (const n of languages) add(group, "option", n).value = "lang-" + n;
  }
  const list = add($("space"), "optgroup");
  list.label = "Workspace";
  for (const n of spaces) add(list, "option", n).value = n;
  $("foot").textContent =
    "The totals above cover the complete held-out set. Filter the list to see the totals for a subset. " +
    report.variants +
    " additional wording variations were checked separately. Snippet bytes measure the text of the returned notes. No live chats or provider billing data were used.";
  $("stamp").textContent = report.suite + " · " + report.digest.slice(0, 12);
  function refresh() {
    const needle = $("query").value.toLowerCase().trim(),
      type = $("task").value,
      place = $("space").value,
      issue = $("issue").value;
    const results = $("records");
    results.replaceChildren();
    let n = 0,
      before = 0,
      after = 0,
      retained = 0,
      possible = 0;
    for (const row of report.rows) {
      const { task, space, id, q: question, old, now, goal, text } = row;
      const extra = now.filter((k) => !goal.includes(k)),
        missing = goal.filter((k) => !now.includes(k)),
        less = old.length - now.length;
      const exact = !extra.length && !missing.length;
      if (
        needle &&
        ![id, space, question, ...Object.values(text)]
          .join(" ")
          .toLowerCase()
          .includes(needle)
      )
        continue;
      if (
        (type && task !== type) ||
        (place && place !== space && place !== "lang-" + row.language)
      )
        continue;
      if (
        issue &&
        !{
          extra: extra.length,
          false: !goal.length && now.length,
          miss: missing.length,
          less,
          exact,
        }[issue]
      )
        continue;
      n++;
      before += extra.length + less;
      after += extra.length;
      retained += goal.length - missing.length;
      possible += goal.length;
      const entry = add(results, "details");
      entry.open = n === 1;
      const top = add(entry, "summary");
      add(
        top,
        "span",
        `${space} · ${task === "chat" ? "Chat" : "Job"}`,
        "meta",
      );
      const heading = add(top, "span", question, "question");
      if (row.language === "Indonesian") heading.lang = "id";
      const message = missing.length
        ? "Missing " + missing.length
        : extra.length
          ? extra.length + " irrelevant"
          : !goal.length
            ? "Correctly empty"
            : "Exact match";
      add(top, "span", message, "status" + (exact ? "" : " warn"));
      add(top, "span", "›", "arrow").setAttribute("aria-hidden", "true");
      const panels = add(entry, "div", undefined, "panels");
      for (const [title, values] of [
        ["Hybrid", old],
        [report.policy, now],
      ]) {
        const col = add(panels, "div");
        add(col, "h3", title + " · " + values.length);
        if (!values.length)
          add(col, "div", "No notes returned.", "item-empty meta");
        for (const key of values) {
          const item = add(col, "div", undefined, "item");
          const good = goal.includes(key),
            dropped = !now.includes(key);
          add(
            item,
            "span",
            good ? "Relevant" : dropped ? "Removed" : "Irrelevant",
            "tag " + (good ? "hit" : dropped ? "" : "left"),
          );
          const note = add(item, "span", text[key]);
          if (row.language === "Indonesian") note.lang = "id";
        }
      }
      if (missing.length)
        for (const key of missing)
          add(
            entry,
            "p",
            (old.includes(key)
              ? "Lost in filtering. "
              : "Absent from both shortlists. ") + text[key],
            "legend warn",
          );
      if (!goal.length)
        add(entry, "p", "No saved note answers this question.", "legend");
      add(
        entry,
        "p",
        id + " · " + less + (less === 1 ? " note removed" : " notes removed"),
        "legend",
      );
    }
    if (!n) add(results, "div", "No questions match these filters.", "empty");
    $("count").textContent = `${n} of ${report.rows.length} questions`;
    const filtered = $("filtered");
    filtered.hidden = !n || n === report.rows.length;
    if (!filtered.hidden) {
      const hits = possible
        ? `Both methods found ${retained} of ${possible} relevant notes.`
        : "No relevant notes expected.";
      filtered.textContent = `Selected questions · ${hits} Irrelevant notes · ${before} before, ${after} after.`;
    }
  }
  for (const id of ["task", "space", "issue", "query"])
    $(id).addEventListener("input", refresh);
  $("reset").onclick = () => {
    for (const id of ["task", "space", "issue", "query"]) $(id).value = "";
    refresh();
  };
  refresh();
  $("loaded").hidden = false;
}

async function loadReview() {
  document.getElementById("lead").textContent =
    "Loading the synthetic questions…";
  try {
    const response = await fetch("assets/retrieval-v18.json");
    if (!response.ok) throw new Error("Review unavailable");
    renderReview(await response.json());
  } catch {
    document.getElementById("lead").hidden = true;
    const warning = document.getElementById("warning");
    warning.textContent =
      "The comparison could not load. Refresh the page or open the evaluation method to see the results.";
    warning.hidden = false;
  }
}
loadReview();
