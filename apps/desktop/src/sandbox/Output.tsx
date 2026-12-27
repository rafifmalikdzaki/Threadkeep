import { memo, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChartNoAxesCombined,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  CodeXml,
  Download,
  LoaderCircle,
  SquareTerminal,
  Table2,
  TextCursorInput,
} from "lucide-react";
import { CopyButton, Tabs, TabsItem, TabsPanel } from "../ui";
import { asPlot, asTable, cellText, type ResultTable } from "./data";
import { type Outcome, type Phase, type Status } from "./contract";
import type { Save } from "./files";
import { Plot } from "./Plot";

export const statusText: Record<Status | Phase, string> = {
  completed: "Completed",
  failed: "Failed",
  stopped: "Stopped",
  timeout: "Timed out",
  limit: "Limit reached",
  running: "Running",
  starting: "Starting runtime",
};

function Table({ table }: { table: ResultTable }) {
  const [sort, setSort] = useState<{ column: number; desc: boolean }>();
  const [page, setPage] = useState(0);
  const perPage = 40;
  const rows = useMemo(() => {
    if (!sort) return table.rows;
    const { column, desc } = sort;
    return [...table.rows].sort((a, b) => {
      const left = a[column],
        right = b[column];
      const order =
        typeof left === "number" && typeof right === "number"
          ? left - right
          : cellText(left).localeCompare(cellText(right));
      return desc ? -order : order;
    });
  }, [sort, table]);
  return (
    <div className="sb-table">
      <div tabIndex={0} role="region" aria-label="Result rows">
        <table>
          <thead>
            <tr>
              {table.columns.map((k, c) => (
                <th
                  key={k}
                  scope="col"
                  aria-sort={
                    sort?.column !== c
                      ? "none"
                      : sort.desc
                        ? "descending"
                        : "ascending"
                  }
                >
                  <button
                    type="button"
                    onClick={() => {
                      setSort(
                        sort?.column !== c
                          ? { column: c, desc: false }
                          : sort.desc
                            ? undefined
                            : { column: c, desc: true },
                      );
                      setPage(0);
                    }}
                  >
                    {k}
                    {sort?.column === c &&
                      (sort.desc ? (
                        <ArrowDown size={13} />
                      ) : (
                        <ArrowUp size={13} />
                      ))}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(page * perPage, (page + 1) * perPage).map((row, i) => (
              <tr key={i}>
                {row.map((v, j) => (
                  <td key={j}>{cellText(v)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="sb-page">
        <span>
          {rows.length > perPage
            ? `${page * perPage + 1}–${Math.min((page + 1) * perPage, rows.length)} of `
            : ""}
          {rows.length} {rows.length === 1 ? "row" : "rows"}
        </span>
        {rows.length > perPage && (
          <>
            <button
              className="sb-icon"
              type="button"
              aria-label="Previous rows"
              disabled={page === 0}
              onClick={() => setPage(page - 1)}
            >
              <ChevronLeft />
            </button>
            <button
              className="sb-icon"
              type="button"
              aria-label="Next rows"
              disabled={(page + 1) * perPage >= rows.length}
              onClick={() => setPage(page + 1)}
            >
              <ChevronRight />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function Value({
  value,
  name,
  save,
}: {
  value: string;
  name: string;
  save: Save;
}) {
  const { pretty, table, plot } = useMemo(() => {
    const data: unknown = JSON.parse(value);
    const table = asTable(data);
    return {
      pretty: JSON.stringify(data, null, 2),
      table,
      plot: asPlot(table),
    };
  }, [value]);
  const [index, setIndex] = useState(0);
  const views = [
    ...(plot
      ? [
          {
            label: "Chart",
            icon: ChartNoAxesCombined,
            content: <Plot data={plot} />,
          },
        ]
      : []),
    ...(table
      ? [{ label: "Table", icon: Table2, content: <Table table={table} /> }]
      : []),
    {
      label: table ? "JSON" : "Result",
      icon: CodeXml,
      content: (
        <pre tabIndex={0} aria-label="Result value" className="sb-value">
          {pretty}
        </pre>
      ),
    },
  ];
  const prefix = "sandbox-output";
  return (
    <section className="sb-value-wrap" aria-label="Result">
      <div className="sb-pane-head">
        <Tabs
          size="compact"
          selectedIndex={index}
          onSelect={setIndex}
          idPrefix={prefix}
          aria-label="Result views"
        >
          {views.map(({ label, icon }, i) => (
            <TabsItem key={label} label={label} icon={icon} index={i} />
          ))}
        </Tabs>
        <div className="sb-end">
          <CopyButton label="Copy result" value={pretty} />
          <button
            type="button"
            title="Download result"
            aria-label="Download result"
            className="sb-icon"
            onClick={() => save(name + ".result.json", pretty)}
          >
            <Download />
          </button>
        </div>
      </div>
      {views.map(({ label, content }, i) => (
        <TabsPanel
          className="sb-result-panel"
          key={label}
          idPrefix={prefix}
          index={i}
          selectedIndex={index}
        >
          {content}
        </TabsPanel>
      ))}
    </section>
  );
}

type OutputProps = {
  name: string;
  outcome?: Outcome;
  phase?: Phase;
  progress?: string;
  stale: boolean;
  goToLine: (line: number) => void;
  save: Save;
};

export const Output = memo(function Output({
  name,
  outcome,
  phase,
  progress,
  stale,
  goToLine,
  save,
}: OutputProps) {
  const [collapsed, setCollapsed] = useState(false);
  const log = phase ? progress : outcome?.log;
  const showValue = !phase && outcome?.value !== undefined;
  const error = outcome?.error;
  const line = outcome?.line;
  const copy = [log, error].filter(Boolean).join("\n");
  return (
    <div className="sb-output">
      {stale && (
        <div className="sb-stale" role="status">
          {phase
            ? "Running the earlier version."
            : "Earlier output. Run to update."}
        </div>
      )}
      {showValue && <Value value={outcome.value!} name={name} save={save} />}
      <section
        className={`sb-console ${showValue ? "" : "sb-console-only"} ${showValue && collapsed ? "sb-console-small" : ""}`}
        aria-label="Console"
      >
        <div className="sb-pane-head">
          <h2>
            <SquareTerminal size={16} />
            Console
          </h2>
          <div className="sb-end">
            {copy && <CopyButton value={copy} label="Copy console" />}
            {showValue && (
              <button
                type="button"
                className="sb-icon"
                aria-label={collapsed ? "Expand console" : "Collapse console"}
                aria-expanded={!collapsed}
                onClick={() => setCollapsed(!collapsed)}
              >
                {collapsed ? <ChevronUp /> : <ChevronDown />}
              </button>
            )}
          </div>
        </div>
        <div
          className="sb-log"
          tabIndex={0}
          aria-label="Console output"
          role="region"
          hidden={collapsed && showValue}
        >
          {phase && (
            <div className="sb-running">
              <LoaderCircle className="spin" size={15} />
              {statusText[phase]}…
            </div>
          )}
          {log && <pre>{log}</pre>}
          {error && (
            <div className="sb-failure" role="alert">
              <pre>{error}</pre>
              {line !== undefined && !stale && (
                <button
                  type="button"
                  className="sb-quiet"
                  onClick={() => goToLine(line)}
                >
                  <TextCursorInput size={15} />
                  Go to line {line}
                </button>
              )}
            </div>
          )}
          {!phase && !outcome && (
            <div className="sb-await">
              <SquareTerminal size={25} />
              <h3>Ready to run</h3>
              <p>
                Print to the console or end with an expression. A list of
                records opens as a table.
              </p>
            </div>
          )}
          {!phase && outcome?.status === "stopped" && <p>Execution stopped.</p>}
          {!phase && outcome?.status === "completed" && !log && !error && (
            <p>
              {showValue
                ? "No console output."
                : "No output. Print a value or leave a final expression."}
            </p>
          )}
        </div>
      </section>
    </div>
  );
});
