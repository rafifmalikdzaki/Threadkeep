import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, GitBranch, Leaf } from "lucide-react";
import type {
  DecisionModel,
  DecisionRoute,
  JobDetail,
  JobSummary,
  ThreadkeepClient,
} from "./api";
import { Busy, Button, Modal, Notice, useAction, words } from "./ui";

export function targetLabel(model: DecisionModel) {
  if (model.provider === "fixture") return "Offline";
  const title =
    (
      {
        "gemini-3-flash-preview": "Gemini 3 Flash",
        "mistral-5-nano": "Mistral 5 Nano",
        "mistral-5-flash": "Mistral 5 Flash",
      } as Record<string, string>
    )[model.name] ?? model.name;
  return model.thinking ? title + " · " + words(model.thinking) : title;
}

export function canChange(job: JobSummary) {
  return ["queued", "waiting_user", "sleeping"].includes(job.status);
}

function choiceOf(job?: JobSummary): DecisionRoute | undefined {
  const pin = job?.decision_route;
  return pin
    ? { ...pin, primary: pin.primary.id, fallback: pin.fallback?.id ?? null }
    : undefined;
}

export function useRouteChoice(
  client: ThreadkeepClient,
  job?: JobSummary,
  enabled = true,
) {
  const catalog = useQuery({
    queryKey: ["decision-models"],
    queryFn: () => client.decisionCatalog(),
    enabled,
  });
  const [custom, setCustom] = useState<DecisionRoute | undefined>(() =>
    choiceOf(job),
  );
  const [consent, setConsent] = useState("");
  const selection = custom ?? catalog.data?.default;
  const value =
    selection && catalog.data
      ? {
          ...selection,
          economy:
            selection.primary === "fixture" ||
            (selection.economy && catalog.data.economy_available),
          use_memory: selection.use_memory && catalog.data.memory_available,
        }
      : selection;
  const models = catalog.data?.models ?? [];
  const primary = models.find((m) => m.id === value?.primary);
  const fallback = models.find((m) => m.id === value?.fallback);
  const live = !!primary && primary.provider !== "fixture";
  const fingerprint = JSON.stringify([primary, fallback, value]);
  const available = !!(primary && value && (!value.fallback || fallback));
  const valid =
    available && !catalog.isError && (!live || consent === fingerprint);
  function choose(next: DecisionRoute) {
    setConsent("");
    setCustom(next);
  }
  return {
    catalog,
    models,
    primary,
    fallback,
    live,
    value,
    available,
    valid,
    choose,
    confirmed: consent === fingerprint,
    confirm: (on: boolean) => setConsent(on ? fingerprint : ""),
  };
}

export function rates(model: DecisionModel) {
  return model.input_per_million && model.output_per_million
    ? "$" +
        model.input_per_million +
        " in / $" +
        model.output_per_million +
        " out"
    : "Custom rate";
}

export function RoutePicker({
  state,
}: {
  state: ReturnType<typeof useRouteChoice>;
}) {
  const { catalog, models, primary, fallback, live, value, available, choose } =
    state;
  if (catalog.error)
    return (
      <Notice error={catalog.error} retry={() => void catalog.refetch()} />
    );
  if (!catalog.data || !value) return <Busy>Loading decision models…</Busy>;
  const backups = models.filter(
    (m) => m.provider !== "fixture" && m.id !== primary?.id,
  );
  const recipients = Array.from(
    new Set(
      [primary, fallback]
        .filter((m): m is DecisionModel => !!m)
        .map((m) =>
          m.provider === "gemini"
            ? "Google"
            : m.provider === "mistral"
              ? "Mistral"
              : m.name,
        ),
    ),
  ).join(" and ");
  return (
    <fieldset className="route-picker">
      <legend className="sr-only">Job routing</legend>
      <div className="fields">
        <label>
          Decision model
          <select
            value={value.primary}
            onChange={(event) => {
              const id = event.target.value;
              choose({
                ...value,
                primary: id,
                fallback: null,
                use_memory: id !== "fixture" && value.use_memory,
              });
            }}
          >
            {!primary && (
              <option disabled value={value.primary}>
                Unavailable · {value.primary}
              </option>
            )}
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {targetLabel(m)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Fallback model
          <select
            value={value.fallback ?? ""}
            disabled={!live || (!backups.length && !value.fallback)}
            onChange={(event) =>
              choose({ ...value, fallback: event.target.value || null })
            }
          >
            <option value="">None</option>
            {value.fallback && !fallback && (
              <option disabled value={value.fallback}>
                Unavailable
              </option>
            )}
            {backups.map((m) => (
              <option key={m.id} value={m.id}>
                {targetLabel(m)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!available && (
        <p className="inline-hint">
          A previous model is unavailable. Choose a new route.
        </p>
      )}
      {live && primary ? (
        <>
          <p className="caption route-rate">
            <GitBranch size={14} />
            <span>
              {rates(primary)}
              {fallback && (
                <>
                  {" "}
                  <ArrowRight size={13} /> {rates(fallback)}
                </>
              )}{" "}
              per million tokens
            </span>
          </p>
          <div className="route-options">
            {catalog.data.economy_available && (
              <label className="choice">
                <input
                  type="checkbox"
                  checked={value.economy}
                  onChange={(e) =>
                    choose({ ...value, economy: e.target.checked })
                  }
                />
                Economy <Leaf size={14} />
              </label>
            )}
            {catalog.data.memory_available && (
              <label className="choice">
                <input
                  type="checkbox"
                  checked={value.use_memory}
                  onChange={(e) =>
                    choose({ ...value, use_memory: e.target.checked })
                  }
                />
                Use shared memory
              </label>
            )}
          </div>
          <p className="caption">
            {value.economy && catalog.data.economy_available
              ? "Clear outcomes stay local. Only flagged reports need a short model review."
              : "Send the comparison for model review."}
            {fallback &&
              " The fallback runs once if the first model rejects the request or gives an unusable response."}
          </p>
          <label className="choice route-consent">
            <input
              type="checkbox"
              checked={state.confirmed}
              onChange={(e) => state.confirm(e.target.checked)}
            />
            <span>
              Allow paid requests to {recipients} with job context
              {value.use_memory ? " and relevant shared notes" : ""}.
            </span>
          </label>
        </>
      ) : (
        <p className="caption">
          {models.length === 1
            ? "Offline only. Enable live decisions and configure a provider on the API and worker."
            : "Offline decisions use local rules and incur no model fees."}
        </p>
      )}
    </fieldset>
  );
}

export function RouteDialog({
  detail,
  client,
  close,
  changed,
}: {
  detail: JobDetail;
  client: ThreadkeepClient;
  close: () => void;
  changed: () => void;
}) {
  const [job] = useState(detail.job);
  const state = useRouteChoice(client, job);
  const action = useAction();
  const stale =
    job.revision !== detail.job.revision ||
    job.route_revision !== detail.job.route_revision;
  return (
    <Modal title="Change decision model" close={close} busy={action.pending}>
      <div className="form-stack">
        <p className="subtle">
          Applies to the next decision on this job. Earlier decisions and
          receipts stay recorded.
        </p>
        <RoutePicker state={state} />
        <Notice
          error={
            stale
              ? "This job changed. Close and reopen to see its latest route."
              : action.error
          }
        />
        <footer className="actions">
          <Button variant="ghost" onClick={close}>
            Cancel
          </Button>
          <Button
            disabled={action.pending || !state.valid || stale}
            onClick={() =>
              void action.run(async () => {
                if (!state.value || !state.valid || stale) return;
                await client.changeRoute(job, state.value);
                changed();
              })
            }
          >
            Save route
          </Button>
        </footer>
      </div>
    </Modal>
  );
}
