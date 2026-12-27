import { useState } from "react";
import { RoutePicker, useRouteChoice } from "./Routing";
import { ArrowRight, FlaskConical } from "lucide-react";
import {
  digest,
  type JobDraft,
  type RuntimeInfo,
  type ThreadkeepClient,
} from "./api";
import {
  Button,
  Input,
  Modal,
  Notice,
  Textarea,
  useAction,
  useRequestKey,
} from "./ui";

export type Suggestion = { objective: string; draft: JobDraft };
type Props = {
  client: ThreadkeepClient;
  runtime: RuntimeInfo;
  close: () => void;
  started: (id: string) => void;
  suggestion?: Suggestion;
};

const dataset = "ds-rev-2026-12";
const examples = [
  ["Regression", "0.765", "Check for a macro-F1 regression"],
  ["At threshold", "0.772", "Threshold check"],
  ["Below threshold", "0.773", "Nightly comparison"],
  ["Missing metric", "", "Candidate score"],
  ["Dataset mismatch", "0.740", "Dataset validation"],
] as const;

function example(i: number) {
  const [, candidate, objective] = examples[i];
  return {
    objective: objective as string,
    baseline: "0.792",
    candidate: candidate as string,
    threshold: "0.020",
    baselineSet: i === 4 ? "ds-rev-1" : dataset,
    candidateSet: i === 4 ? "ds-rev-2" : dataset,
  };
}
function fromDraft(s: Suggestion) {
  const d = s.draft;
  return {
    objective: s.objective.slice(0, 2000),
    baseline: d.baseline_macro_f1 ?? "",
    candidate: d.candidate_macro_f1 ?? "",
    threshold: d.threshold ?? "",
    baselineSet: d.dataset_revision ?? "",
    candidateSet: d.dataset_revision ?? "",
  };
}
export const scorePattern = "(?:0(?:[.][0-9]+)?|1(?:[.]0+)?|[.][0-9]+)";

export function JobForm({
  client,
  runtime,
  close,
  started,
  suggestion,
}: Props) {
  const route = useRouteChoice(client);
  const [preset, setPreset] = useState(suggestion ? -1 : 0);
  const [values, setValues] = useState(() =>
    suggestion ? fromDraft(suggestion) : example(0),
  );
  const [thread, setThread] = useState(
    () => `experiment-${crypto.randomUUID().slice(0, 8)}`,
  );
  const [destination, setDestination] = useState(
    runtime.allowed_destinations[0] ?? "",
  );
  const [mode, setMode] = useState("idempotent");
  const [now] = useState(() => new Date().toISOString());
  const action = useAction(),
    request = useRequestKey();
  function field(name: keyof ReturnType<typeof example>) {
    return {
      value: values[name],
      onChange: (event: { target: { value: string } }) => {
        setPreset(-1);
        setValues({ ...values, [name]: event.target.value });
      },
    };
  }
  async function submit() {
    if (!route.valid || !route.value) return;
    const run = async (role: "baseline" | "candidate") => {
      const snapshot = {
        run_id: `${thread.trim()}-${role}`,
        model_name: `classifier-${role}`,
        role,
        dataset_revision:
          values[role === "baseline" ? "baselineSet" : "candidateSet"].trim(),
        macro_f1: values[role].trim() || null,
        recorded_at: now,
      };
      return {
        ...snapshot,
        artifact_digest: await digest(JSON.stringify(snapshot)),
      };
    };
    const payload = {
      thread_id: thread.trim(),
      objective: values.objective.trim(),
      decision_route: route.value,
      input_payload: {
        threshold: values.threshold.trim(),
        destination,
        provider_mode: mode,
        runs: await Promise.all([run("baseline"), run("candidate")]),
      },
    };
    const result = await client.submitJob({
      ...payload,
      idempotency_key: request.forValue(payload),
    });
    started(result.job_id);
  }
  const valid = !!(
    thread.trim() &&
    values.objective.trim() &&
    values.baselineSet.trim() &&
    values.candidateSet.trim() &&
    destination
  );
  return (
    <Modal
      title={suggestion ? "Review job draft" : "New job"}
      close={close}
      busy={action.pending}
      wide
    >
      <form
        className="job-form form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(submit);
        }}
      >
        {suggestion ? (
          <p className="subtle">
            Confirm the values suggested by chat. Only start the comparison when
            the inputs match your runs.
          </p>
        ) : (
          <div className="examples">
            <p className="eyebrow">
              <FlaskConical size={15} />
              Examples
            </p>
            <div className="chip-row">
              {examples.map(([label], i) => (
                <button
                  key={label}
                  className="chip"
                  type="button"
                  aria-pressed={preset === i}
                  onClick={() => {
                    setPreset(i);
                    setValues(example(i));
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        )}
        <label>
          Objective
          <Textarea
            rows={2}
            required
            maxLength={2000}
            {...field("objective")}
          />
        </label>
        <div className="run-grid">
          <span aria-hidden="true" />
          <span className="caption">Dataset revision</span>
          <span className="caption">Macro-F1</span>
          {(["baseline", "candidate"] as const).map((role, i) => (
            <div className="run-row" key={role}>
              <strong>{i ? "Candidate" : "Baseline"}</strong>
              <Input
                aria-label={`${role} dataset revision`}
                required
                maxLength={120}
                placeholder="Revision"
                {...field(i ? "candidateSet" : "baselineSet")}
              />
              <Input
                aria-label={`${role} score`}
                inputMode="decimal"
                pattern={scorePattern}
                required={!!suggestion}
                title="Use a value from 0 to 1"
                placeholder={suggestion ? "0 to 1" : "Ask later"}
                {...field(role)}
              />
            </div>
          ))}
        </div>
        {!suggestion && (!values.baseline || !values.candidate) && (
          <p className="inline-hint">
            The job will pause and ask for the missing score.
          </p>
        )}
        <div className="fields">
          <label>
            Report when the drop reaches
            <Input
              inputMode="decimal"
              pattern={scorePattern}
              title="Use a value from 0 to 1"
              required
              placeholder="Threshold"
              {...field("threshold")}
            />
          </label>
          <label>
            Mock inbox
            <select
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
              required
            >
              {runtime.allowed_destinations.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </select>
          </label>
        </div>
        <RoutePicker state={route} />
        <details className="advanced">
          <summary>Thread and delivery settings</summary>
          <div className="fields">
            <label>
              Thread ID
              <Input
                maxLength={128}
                required
                pattern="(?!chat_)[^:]+"
                value={thread}
                onChange={(e) => setThread(e.target.value)}
              />
            </label>
            <label>
              Delivery mode
              <select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="idempotent">Idempotent</option>
                <option value="non_idempotent">Non-idempotent</option>
              </select>
            </label>
          </div>
          <p className="caption">
            Each run is an input record. The digest covers the values entered
            here.
          </p>
        </details>
        <Notice error={action.error} />
        <footer className="actions">
          <span className="caption">
            {runtime.writes_disabled
              ? "Writes disabled"
              : "Approval required to send"}
          </span>
          <Button
            type="button"
            variant="ghost"
            onClick={close}
            disabled={action.pending}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            loading={action.pending}
            disabled={!valid || !route.valid || action.pending}
          >
            Start job <ArrowRight size={15} />
          </Button>
        </footer>
      </form>
    </Modal>
  );
}
