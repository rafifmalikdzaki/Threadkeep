(() => {
  document.documentElement.classList.add("js");
  const byId = (id) => document.getElementById(id);
  const menu = byId("menu");
  const expanded = () => menu.getAttribute("aria-expanded") === "true";
  const closeMenu = () => menu.setAttribute("aria-expanded", "false");
  menu.addEventListener("click", () => menu.setAttribute("aria-expanded", String(!expanded())));
  document.addEventListener("click", (event) => {
    if (!menu.contains(event.target)) closeMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && expanded()) {
      closeMenu();
      menu.focus();
    }
  });
  document.addEventListener("focusin", (event) => {
    if (!event.target.closest("#menu, #navigation")) closeMenu();
  });
  matchMedia("(min-width: 981px)").addEventListener("change", closeMenu);

  const approval = byId("approve");
  function setApproved(sent) {
    byId("review-step").className = sent ? "done" : "waiting";
    byId("receipt-step").className = sent ? "done" : "pending";
    byId("review-title").textContent = sent ? "Report approved" : "Waiting for approval";
    byId("receipt-title").textContent = sent ? "Delivered once" : "Confirm delivery";
    approval.querySelector("span").textContent = sent ? "Replay" : "Approve";
    approval
      .querySelector("use")
      .setAttribute("href", sent ? "assets/icons.svg#reset" : "assets/icons.svg#check");
    byId("job-outcome").textContent = sent
      ? "Mock receipt · rcpt_bd2ddf6c"
      : "Simulation only. Nothing is sent.";
  }
  approval.addEventListener("click", () =>
    setApproved(byId("review-step").classList.contains("waiting")),
  );
  byId("demo-reset").addEventListener("click", () => setApproved(false));

  function buttonGroup(attribute, select) {
    const options = [...document.querySelectorAll(`[data-${attribute}]`)];
    function choose(value) {
      const chosen = options.find((button) => button.getAttribute("data-" + attribute) === value);
      if (!chosen) return;
      for (const button of options) button.setAttribute("aria-pressed", String(button === chosen));
      select(value, chosen);
    }
    for (const button of options)
      button.addEventListener("click", () => choose(button.getAttribute("data-" + attribute)));
    return choose;
  }

  const screen = byId("screen");
  const link = byId("screen-link");
  const zoom = byId("zoom");
  let view = "desktop";
  let theme = "light";
  function showScreen() {
    const path = `assets/${view}-${theme}.png`;
    screen.src = path;
    byId("zoom-source").href = link.href = path;
  }
  buttonGroup("preview", (name, button) => {
    view = name;
    screen.alt = button.dataset.alt;
    byId("screen-caption").textContent = button.dataset.caption;
    byId("zoom-title").textContent = button.textContent.trim();
    showScreen();
  });
  const setTheme = buttonGroup("theme", (value) => {
    theme = value;
    showScreen();
  });
  if (matchMedia("(prefers-color-scheme: dark)").matches) setTheme("dark");
  function openPreview(event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const image = zoom.querySelector("img");
    image.src = screen.src;
    image.alt = screen.alt;
    zoom.showModal();
    zoom.querySelector(".zoom-scroll").scrollTo(0, 0);
  }
  link.addEventListener("click", openPreview);
  document.querySelector(".enlarge").addEventListener("click", openPreview);
  zoom.querySelector("button").addEventListener("click", () => zoom.close());
  zoom.addEventListener("click", (event) => {
    if (event.target === zoom) zoom.close();
  });

  // Keep this preview in plain JS. The editors and interpreters load only in
  // the sandbox, where the same inputs can be inspected and run independently.
  const arrivals = [3, 4, 8, 5, 3, 2, 7, 10, 6, 2, 1, 1, 0, 3, 1, 0];
  const workers = byId("workers");
  function svg(tag, attrs, label = "") {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, value);
    el.textContent = label;
    return el;
  }
  function drawQueue() {
    const count = workers.valueAsNumber;
    let total = 0;
    const waiting = arrivals.map((jobs) => {
      total = Math.max(0, total + jobs - count);
      return total;
    });
    const peak = Math.max(...waiting);
    byId("worker-count").value = count;
    byId("queue-peak").textContent = `Peak queue · ${peak}`;
    byId("queue-link").href = `sandbox/#queue/${count}`;
    byId("queue-plot").setAttribute(
      "aria-label",
      `Jobs per tick with ${count} workers. New jobs: ${arrivals.join(", ")}. Waiting: ${waiting.join(", ")}.`,
    );

    const grid = byId("plot-grid");
    const bars = byId("plot-bars");
    const dots = byId("plot-dots");
    grid.replaceChildren();
    bars.replaceChildren();
    dots.replaceChildren();
    const max = Math.ceil(Math.max(peak, ...arrivals) / 4) * 4;
    const y = (value) => 165 - (150 * value) / max;
    for (let i = 0; i <= 4; i++) {
      const value = (i * max) / 4;
      grid.append(
        svg("line", { x1: 32, x2: 538, y1: y(value), y2: y(value) }),
        svg("text", { x: 0, y: y(value) + 5 }, value),
      );
    }
    const points = waiting.map((jobs, i) => {
      const x = 45 + 32 * i;
      const bar = svg("rect", {
        x: x - 8,
        y: y(arrivals[i]),
        width: 16,
        height: y(0) - y(arrivals[i]),
        rx: 3,
      });
      const dot = svg("circle", { cx: x, cy: y(jobs), r: 4.4 });
      const label = `Tick ${i + 1} · ${arrivals[i]} new · ${jobs} waiting`;
      bar.append(svg("title", {}, label));
      dot.append(svg("title", {}, label));
      bars.append(bar);
      dots.append(dot);
      if (i === 0 || (i + 1) % 4 === 0)
        grid.append(svg("text", { x, y: 192, "text-anchor": "middle" }, i + 1));
      return `${x},${y(jobs)}`;
    });
    byId("plot-line").setAttribute("points", points.join(" "));
  }
  workers.addEventListener("input", drawQueue);
  drawQueue();

  const SCENARIOS = {
    idempotent: {
      steps: [
        {
          event: "job_queued",
          status: "queued",
          inboxCount: 0,
          receipt: "none",
          title: "Queue the comparison",
          summary:
            "PostgreSQL records the request and the event that will wake the worker in one transaction. The two model runs are ready to compare.",
          payload: {
            baseline_macro_f1: "0.792",
            candidate_macro_f1: "0.765",
            threshold: "0.020",
            provider_mode: "idempotent",
          },
        },
        {
          event: "job_running",
          status: "running",
          inboxCount: 0,
          receipt: "none",
          title: "Check the threshold",
          summary:
            "Macro-F1 fell by 0.027. The drop crosses the 0.020 threshold, so Threadkeep stores a report and its digest.",
          payload: {
            macro_f1_drop: "0.027",
            should_report: true,
            draft_ref: "draft_job_demo",
          },
        },
        {
          event: "waiting_approval",
          status: "waiting_approval",
          inboxCount: 0,
          receipt: "none",
          title: "Wait for approval",
          summary:
            "The report is addressed to local-review. Threadkeep releases the worker while the reviewer decides whether to approve this exact draft.",
          payload: {
            approval_id: "appr_demo_01",
            destination: "local-review",
            wake_condition: "Approval decision or 24h expiry",
          },
        },
        {
          event: "worker_restart",
          status: "waiting_approval",
          inboxCount: 0,
          receipt: "none",
          title: "Restart the worker",
          summary:
            "The worker stops and starts again. Temporal replays the job history and PostgreSQL still holds the original approval request.",
          payload: {
            worker_restarts: 1,
            state_preserved: true,
            active_slots_held: 0,
          },
        },
        {
          event: "approval_approved",
          status: "running",
          inboxCount: 1,
          receipt: "lost_in_transit",
          title: "Lose the response",
          summary:
            "The reviewer approves once. The mock inbox saves the report, but its reply gets lost. A missing reply leaves delivery uncertain.",
          payload: {
            operation_id: "op_824f67dde0eb5b50",
            remote_committed: true,
            response_received: false,
          },
        },
        {
          event: "receipt_recovered",
          status: "running",
          inboxCount: 1,
          receipt: "rcpt_bd2ddf6c",
          title: "Look up the receipt",
          summary:
            "The inbox can look up a receipt by operation ID. Threadkeep recovers the original receipt without sending the report again.",
          payload: {
            operation_id: "op_824f67dde0eb5b50",
            provider_receipt_id: "rcpt_bd2ddf6c",
            duplicate_writes: 0,
          },
        },
        {
          event: "job_completed",
          status: "completed",
          inboxCount: 1,
          receipt: "rcpt_bd2ddf6c",
          title: "Verify delivery",
          summary:
            "The same submission arrives again. Threadkeep recognizes it, checks the receipt locally and completes the job with one inbox item.",
          payload: {
            inbox_items: 1,
            provider_receipt_id: "rcpt_bd2ddf6c",
            tier0_fast_path_cost_usd: "0.000000",
          },
        },
      ],
    },
    non_idempotent: {
      steps: [
        {
          event: "job_queued",
          status: "queued",
          inboxCount: 0,
          receipt: "none",
          title: "Queue the comparison",
          summary:
            "This inbox has no receipt lookup or duplicate protection. The same two model runs enter the review process.",
          payload: {
            baseline_macro_f1: "0.792",
            candidate_macro_f1: "0.765",
            provider_mode: "non_idempotent",
          },
        },
        {
          event: "waiting_approval",
          status: "waiting_approval",
          inboxCount: 0,
          receipt: "none",
          title: "Wait for approval",
          summary:
            "Macro-F1 fell by 0.027. The reviewer checks the report and approves sending it to local-review.",
          payload: {
            macro_f1_drop: "0.027",
            destination: "local-review",
          },
        },
        {
          event: "dispatch_lost",
          status: "reconciling",
          inboxCount: 1,
          receipt: "unknown",
          title: "Lose the response",
          summary:
            "The inbox stores the report, but its reply gets lost. Threadkeep records the outcome as unknown and pauses. Retrying could create a duplicate.",
          payload: {
            operation_status: "unknown",
            blind_retry_blocked: true,
            wake_condition: "Restricted operator reconciliation",
          },
        },
        {
          event: "operator_reconcile",
          status: "running",
          inboxCount: 1,
          receipt: "rcpt_verified_manual",
          title: "Check the inbox",
          summary:
            "An authorized operator verifies the delivery in the provider logs and records the matching receipt. The reconciliation event wakes the job.",
          payload: {
            audit_action: "operation.reconcile",
            provider_receipt_id: "rcpt_verified_manual",
          },
        },
        {
          event: "job_completed",
          status: "completed",
          inboxCount: 1,
          receipt: "rcpt_verified_manual",
          title: "Verify delivery",
          summary:
            "The job finishes with one confirmed receipt and one inbox item. The audit trail includes the operator’s decision.",
          payload: {
            inbox_items: 1,
            provider_receipt_id: "rcpt_verified_manual",
            duplicate_writes: 0,
          },
        },
      ],
    },
  };

  const timeline = byId("sim-timeline");
  const back = byId("sim-previous");
  const next = byId("sim-next");
  let steps = [];
  let stepIndex = 0;
  function moveTo(index) {
    stepIndex = index;
    const step = steps[index];
    const last = index === steps.length - 1;
    for (const [i, button] of timeline.querySelectorAll("button").entries()) {
      button.setAttribute("aria-current", i === index ? "step" : "false");
      button.classList.toggle("past", i < index);
    }
    byId("sim-step-counter").textContent = `Step ${index + 1} of ${steps.length}`;
    byId("sim-heading").textContent = step.title;
    byId("sim-summary").textContent = step.summary;
    byId("sim-inbox").textContent = step.inboxCount;
    byId("sim-status").textContent = step.status.replaceAll("_", " ");
    byId("sim-receipt").textContent = step.receipt.replace("lost_in_transit", "response lost");
    byId("sim-payload").textContent = JSON.stringify({ event: step.event, ...step.payload }, null, 2);
    back.disabled = index === 0;
    next.querySelector("span").textContent = last ? "Replay" : "Next step";
    next
      .querySelector("use")
      .setAttribute("href", last ? "assets/icons.svg#reset" : "assets/icons.svg#arrow");
  }
  const scenario = buttonGroup("sim-mode", (mode) => {
    steps = SCENARIOS[mode].steps;
    timeline.replaceChildren(
      ...steps.map((step, i) => {
        const item = document.createElement("li");
        const button = document.createElement("button");
        const label = document.createElement("span");
        button.type = "button";
        button.textContent = `${i + 1} `;
        label.textContent = step.title;
        button.append(label);
        button.addEventListener("click", () => moveTo(i));
        item.append(button);
        return item;
      }),
    );
    moveTo(0);
  });
  back.addEventListener("click", () => moveTo(stepIndex - 1));
  next.addEventListener("click", () => moveTo((stepIndex + 1) % steps.length));
  byId("sim-reset").addEventListener("click", () => moveTo(0));
  scenario("idempotent");

  function panelGroup(name) {
    const panels = document.querySelectorAll(`[data-${name}-panel]`);
    buttonGroup(name + "-tab", (value) => {
      for (const panel of panels) panel.hidden = panel.getAttribute(`data-${name}-panel`) !== value;
    });
  }
  panelGroup("arch");

  panelGroup("setup");
  for (const button of document.querySelectorAll("[data-copy-target]")) {
    const label = button.querySelector("span");
    const snippet = byId(button.dataset.copyTarget);
    const status = byId("copy-status");
    let timeout;
    button.addEventListener("click", async () => {
      clearTimeout(timeout);
      try {
        await navigator.clipboard.writeText(snippet.textContent);
        label.textContent = "Copied";
        status.textContent = "Commands copied.";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(snippet);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        label.textContent = "Copy manually";
        status.textContent = "Clipboard unavailable. The commands are selected for manual copying.";
      }
      timeout = setTimeout(() => {
        label.textContent = "Copy";
        status.textContent = "";
      }, 3000);
    });
  }
})();
