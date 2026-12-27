(() => {
  const SCENARIOS = {
    idempotent: {
      label: "Idempotent Provider (Receipt Recovery)",
      steps: [
        {
          event: "job_queued",
          status: "queued",
          inboxCount: 0,
          receipt: "none",
          summary:
            "POST /v1/jobs commits inbox_events + thread_seq=1 + outbox_events in 1 SQL transaction and emits pg_notify('threadkeep_outbox').",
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
          summary:
            "Temporal ThreadWorkflow runs deterministic Decimal math (0.792 - 0.765 = 0.027 >= 0.020) and stores immutable draft + SHA-256 digest.",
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
          summary:
            "Job pauses in waiting_approval bound to payload digest. All worker slots are released while waiting for a human reviewer.",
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
          summary:
            "Worker process is killed and restarted during the approval pause. Temporal replays history and PostgreSQL keeps the exact approval binding.",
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
          summary:
            "Reviewer approves once. Privileged worker dispatches inbox.post with stable idempotency_key=op_824f... The mock inbox commits, then the HTTP response is dropped.",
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
          summary:
            "Before resending, Threadkeep queries query_receipt(idempotency_key=op_824f...) and recovers the original receipt with zero duplicate write.",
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
          summary:
            "Duplicate submission event is replayed safely (replayed=true). Tier 0 fast-path confirms postcondition ($0.00 LLM cost). Final count: 1 inbox item.",
          payload: {
            inbox_items: 1,
            provider_receipt_id: "rcpt_bd2ddf6c",
            tier0_fast_path_cost_usd: "0.000000",
          },
        },
      ],
    },
    non_idempotent: {
      label: "Non-Idempotent Provider (Safe Reconcile)",
      steps: [
        {
          event: "job_queued",
          status: "queued",
          inboxCount: 0,
          receipt: "none",
          summary:
            "POST /v1/jobs queues the experiment comparison atomically in PostgreSQL and wakes threadkeep-relay via LISTEN/NOTIFY.",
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
          summary:
            "Exact Decimal drop 0.027 triggers an immutable draft report and pauses in waiting_approval for digest-bound human sign-off.",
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
          summary:
            "Approved write commits remotely, then the network drops. Because the provider has no idempotency key or receipt API, Threadkeep refuses blind resend and enters reconciling.",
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
          summary:
            "Admin/reconciler inspects provider logs, confirms delivery, and calls POST /v1/operations/{id}/reconcile. Outbox emits operation_reconciled and wakes Temporal.",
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
          summary:
            "Workflow transitions reconciled_confirmed -> completed with full audit trail. Zero blind resends, exactly 1 inbox item.",
          payload: {
            inbox_items: 1,
            provider_receipt_id: "rcpt_verified_manual",
            duplicate_writes: 0,
          },
        },
      ],
    },
  };

  let mode = "idempotent";
  let stepIdx = 0;

  const timelineEl = document.getElementById("sim-timeline");
  const payloadEl = document.getElementById("sim-payload");
  const statusEl = document.getElementById("sim-status");
  const inboxEl = document.getElementById("sim-inbox");
  const receiptEl = document.getElementById("sim-receipt");
  const stepCounterEl = document.getElementById("sim-step-counter");
  const nextBtn = document.getElementById("sim-next");
  const resetBtn = document.getElementById("sim-reset");
  const modeBtns = document.querySelectorAll("[data-sim-mode]");

  function renderSim() {
    if (!timelineEl || !payloadEl || !statusEl || !inboxEl || !receiptEl || !stepCounterEl) return;
    const scenario = SCENARIOS[mode];
    const current = scenario.steps[stepIdx];

    statusEl.textContent = current.status;
    statusEl.className =
      current.status === "completed"
        ? "status-ok"
        : current.status === "reconciling" || current.status === "waiting_approval"
          ? "status-warn"
          : "";
    inboxEl.textContent = String(current.inboxCount);
    receiptEl.textContent = current.receipt;
    stepCounterEl.textContent = `${stepIdx + 1} / ${scenario.steps.length}`;
    payloadEl.textContent = JSON.stringify(current.payload, null, 2);

    timelineEl.innerHTML = "";
    scenario.steps.slice(0, stepIdx + 1).forEach((s, i) => {
      const li = document.createElement("li");
      if (i === stepIdx) li.className = "active";
      const ev = document.createElement("span");
      ev.className = "ev";
      ev.textContent = s.event;
      const msg = document.createElement("span");
      msg.textContent = s.summary;
      li.appendChild(ev);
      li.appendChild(msg);
      timelineEl.appendChild(li);
    });

    if (nextBtn) {
      nextBtn.disabled = stepIdx >= scenario.steps.length - 1;
      nextBtn.textContent =
        stepIdx >= scenario.steps.length - 1 ? "Scenario Complete" : "Next Step";
    }
  }

  modeBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      mode = btn.getAttribute("data-sim-mode") || "idempotent";
      stepIdx = 0;
      modeBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderSim();
    });
  });

  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      if (stepIdx < SCENARIOS[mode].steps.length - 1) {
        stepIdx += 1;
        renderSim();
      }
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      stepIdx = 0;
      renderSim();
    });
  }

  const screens = {
    desktop: {
      alt: document.getElementById("screen").alt,
      caption: document.getElementById("screen-caption").textContent,
    },
    routing: {
      alt: "Change decision model dialog with Gemini 3 Flash, Mistral 5 Flash fallback, reference rates and consent for both providers.",
      caption: "Change the next decision on a paused job. Choose a fallback and check both rates.",
    },
    memory: {
      alt: "A shared report instruction is hidden for one reader, and a private note remains available for relevant prompts.",
      caption: "Save preferences for your chats. Jobs can only use shared notes.",
    },
    feedback: {
      alt: "Two saved notes used for a reply, with controls to prefer, hide or restore each note.",
      caption: "Inspect the exact excerpts and decide which notes to use next time.",
    },
    evaluation: {
      alt: "The recall evaluation compares 87 relevant notes retrieved by Hybrid with 84 by Guarded. The candidate was rejected.",
      caption: "Review a candidate’s missed notes and the effect of reader feedback.",
    },
  };
  const themes = document.querySelectorAll("[data-theme]");
  const views = document.querySelectorAll("[data-preview]");
  let view = "desktop";
  let theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";

  function preview() {
    const path = "assets/" + view + "-" + theme + ".png";
    const screen = document.getElementById("screen");
    screen.src = path;
    screen.alt = screens[view].alt;
    document.getElementById("screen-link").href = path;
    document.getElementById("screen-caption").textContent = screens[view].caption;
    themes.forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.theme === theme)));
    views.forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.preview === view)));
  }
  themes.forEach((item) => item.addEventListener("click", () => {
    theme = item.dataset.theme;
    preview();
  }));
  views.forEach((item) => item.addEventListener("click", () => {
    view = item.dataset.preview;
    preview();
  }));
  preview();

  // Architecture tabs
  const archTabs = document.querySelectorAll("[data-arch-tab]");
  const archPanels = document.querySelectorAll("[data-arch-panel]");
  archTabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-arch-tab");
      archTabs.forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-pressed", String(b === btn));
      });
      archPanels.forEach((p) => {
        p.classList.toggle("active", p.getAttribute("data-arch-panel") === target);
      });
    });
  });

  // Copy buttons for code snippets
  document.querySelectorAll("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetId = btn.getAttribute("data-copy-target");
      const el = targetId ? document.getElementById(targetId) : null;
      if (!el) return;
      try {
        await navigator.clipboard.writeText(el.innerText.trim());
        const prev = btn.textContent;
        btn.textContent = "Copied";
        window.setTimeout(() => {
          btn.textContent = prev;
        }, 1500);
      } catch {
        btn.textContent = "Copy manually";
      }
    });
  });

  renderSim();
})();
