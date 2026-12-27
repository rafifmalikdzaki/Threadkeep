export type Cell = string | number | boolean | null;
export type ResultTable = { columns: string[]; rows: Cell[][] };
export type PlotData = {
  axis: string;
  x: Cell[];
  series: { name: string; values: number[] }[];
};

function isCell(value: unknown): value is Cell {
  return (
    value === null ||
    typeof value === "string" ||
    typeof value === "number" ||
    typeof value === "boolean"
  );
}

export function asTable(value: unknown): ResultTable | undefined {
  if (!Array.isArray(value) || !value.length) return;
  if (value.every(isCell)) {
    return { columns: ["Index", "Value"], rows: value.map((v, i) => [i, v]) };
  }
  const first: unknown = value[0];
  if (!first || typeof first !== "object" || Array.isArray(first)) return;
  const columns = Object.keys(first);
  if (!columns.length || columns.length > 32 || columns.some((k) => !k.trim()))
    return;
  const rows: Cell[][] = [];
  for (const entry of value) {
    if (
      !entry ||
      typeof entry !== "object" ||
      Array.isArray(entry) ||
      Object.keys(entry).length !== columns.length ||
      !columns.every((k) => Object.hasOwn(entry, k) && isCell(entry[k]))
    )
      return;
    rows.push(columns.map((k) => entry[k]));
  }
  return { columns, rows };
}

// Use the first column as a label. Never drop, fill in or downsample values.
export function asPlot(table: ResultTable | undefined): PlotData | undefined {
  if (!table || table.rows.length > 512 || table.rows.length < 2) return;
  const { rows, columns } = table;
  const single = columns.length === 1;
  const series = [];
  for (let i = single ? 0 : 1; i < columns.length; i++) {
    const values = rows.map((row) => row[i]);
    if (
      values.every(
        (x): x is number => typeof x === "number" && Number.isFinite(x),
      )
    ) {
      series.push({ name: columns[i], values });
    }
  }
  if (!series.length || series.length > 4) return;
  return {
    axis: single ? "Index" : columns[0],
    x: rows.map((row, i) => (single ? i : row[0])),
    series,
  };
}

export function cellText(value: Cell) {
  return value === null ? "null" : String(value);
}
