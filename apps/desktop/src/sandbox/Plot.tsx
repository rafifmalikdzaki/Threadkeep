import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
} from "react";
import { ticks } from "d3-array";
import { ChartColumn, ChartSpline } from "lucide-react";
import { cellText, type PlotData } from "./data";

function scaleLabel(value: number) {
  if (value !== 0 && (Math.abs(value) >= 1e5 || Math.abs(value) < 0.001))
    return value.toExponential(1);
  return String(Number(value.toPrecision(5)));
}

export function Plot({ data }: { data: PlotData }) {
  const { x, axis, series } = data;
  const id = useId().replaceAll(":", "");
  const box = useRef<HTMLDivElement>(null);
  const [{ width, height }, setSize] = useState({ width: 400, height: 270 });
  const [hover, setHover] = useState<number>();
  const [off, setOff] = useState<number[]>([]);
  const [bars, setBars] = useState(
    () => x.some((v) => typeof v !== "number") || x.length <= 3,
  );
  useLayoutEffect(() => {
    const el = box.current!;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0) setSize({ width, height });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const visible = series
    .map((s, i) => ({ ...s, i }))
    .filter((s) => !off.includes(s.i));
  const ys = visible.flatMap((s) => s.values);
  const min = Math.min(...ys),
    max = Math.max(...ys);
  const buffer = (max - min) * 0.08 || Math.abs(max) * 0.1 || 1;
  const low = bars ? Math.min(0, min) : min - buffer;
  const high = bars ? Math.max(0, max) || (min === 0 ? 1 : 0) : max + buffer;
  const ty = (v: number) => top + ((high - v) / (high - low)) * h;
  // A valid result can contain subnormal values. D3's reciprocal tick
  // increment can overflow for these, or round adjacent ticks together.
  const marks =
    high - low < 1e-300
      ? [low, high]
      : Array.from(
          new Set(ticks(low, high, Math.max(2, Math.floor(height / 58)))),
        );
  const distinct = new Set(marks.map(scaleLabel)).size === marks.length;
  const labelsY = distinct ? marks : [low, high];
  const tickText = distinct ? scaleLabel : String;
  const left = Math.max(30, ...labelsY.map((t) => tickText(t).length * 7 + 10));
  const top = 10,
    w = Math.max(5, width - left - 18),
    h = Math.max(5, height - top - 31);
  const col = w / x.length;
  const center = (i: number) =>
    left + (bars ? col * (i + 0.5) : (w * i) / (x.length - 1));
  const barWidth = (col * 0.7) / visible.length;
  const points = (v: number[]) =>
    v.map((y, i) => `${center(i)},${ty(y)}`).join(" ");
  const longest = Math.max(...x.map((n) => cellText(n).length));
  const labelWidth = longest > 6 ? 100 : 58;
  const labels = Math.max(
    2,
    Math.min(x.length, Math.floor(w / labelWidth) + 1),
  );
  const indices = Array.from({ length: labels }, (_, i) =>
    Math.round((i * (x.length - 1)) / (labels - 1)),
  );
  const index = hover ?? x.length - 1;
  function inspect(e: PointerEvent<HTMLDivElement>) {
    const fraction =
      (e.clientX - e.currentTarget.getBoundingClientRect().left - left) / w;
    const next = bars
      ? Math.floor(fraction * x.length)
      : Math.round(fraction * (x.length - 1));
    setHover(Math.min(x.length - 1, Math.max(0, next)));
  }
  const describe = `${axis} ${cellText(x[index])}, ${visible.map((s) => `${s.name} ${s.values[index]}`).join(", ")}`;
  return (
    <div className={series.length === 1 ? "sb-plot single" : "sb-plot"}>
      <div className="sb-plot-header">
        <div className="sb-key">
          {series.map(({ name, values }, i) => (
            <button
              type="button"
              key={name}
              title={name}
              className={`sb-series sb-color-${i}`}
              aria-pressed={!off.includes(i)}
              aria-disabled={visible.length === 1 && !off.includes(i)}
              onClick={() =>
                setOff((prev) =>
                  prev.includes(i)
                    ? prev.filter((v) => v !== i)
                    : visible.length > 1
                      ? [...prev, i]
                      : prev,
                )
              }
            >
              <i />
              <span>{name}</span>
              <b>{scaleLabel(values[index])}</b>
            </button>
          ))}
        </div>
        <div className="sb-type" role="group" aria-label="Chart type">
          <button
            type="button"
            title="Line chart"
            aria-label="Line chart"
            aria-pressed={!bars}
            onClick={() => setBars(false)}
          >
            <ChartSpline size={15} />
          </button>
          <button
            type="button"
            title="Bar chart"
            aria-label="Bar chart"
            aria-pressed={bars}
            onClick={() => setBars(true)}
          >
            <ChartColumn size={15} />
          </button>
        </div>
      </div>
      <div
        className="sb-graph"
        ref={box}
        tabIndex={0}
        role="slider"
        aria-label={`Explore by ${axis} in row order`}
        aria-valuetext={describe}
        aria-valuemin={1}
        aria-valuemax={x.length}
        aria-valuenow={index + 1}
        onPointerMove={inspect}
        onPointerDown={inspect}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") setHover(undefined);
        }}
        onBlur={() => setHover(undefined)}
        onKeyDown={(e) => {
          const keys: Record<string, number> = {
            ArrowLeft: index - 1,
            ArrowDown: index - 1,
            ArrowRight: index + 1,
            ArrowUp: index + 1,
            Home: 0,
            End: x.length - 1,
          };
          if (Object.hasOwn(keys, e.key)) {
            e.preventDefault();
            setHover(Math.max(0, Math.min(x.length - 1, keys[e.key])));
          }
          if (e.key === "Escape") setHover(undefined);
        }}
      >
        <svg width="100%" height="100%" aria-hidden="true">
          {labelsY.map((y) => (
            <g key={y}>
              <line
                x1={left}
                x2={left + w}
                y1={ty(y)}
                y2={ty(y)}
                stroke={y === 0 ? "var(--edge)" : "var(--line)"}
                strokeDasharray={y === 0 ? "" : "3 4"}
              />
              <text x={left - 9} y={ty(y)} dy="0.34em" textAnchor="end">
                {tickText(y)}
              </text>
            </g>
          ))}
          {indices.map((i) => {
            const label = cellText(x[i]);
            return (
              <text
                key={i}
                x={center(i)}
                y={top + h + 21}
                textAnchor={
                  label.length > 4 && i === 0
                    ? "start"
                    : label.length > 4 && i === x.length - 1
                      ? "end"
                      : "middle"
                }
              >
                {label.length > 13 ? label.slice(0, 11) + "…" : label}
              </text>
            );
          })}
          {visible.map(({ values, i }, j) => (
            <g key={i} className={`sb-color-${i}`}>
              {bars ? (
                values.map((value, k) => (
                  <rect
                    key={k}
                    x={center(k) - 0.35 * col + barWidth * j}
                    y={ty(Math.max(0, value))}
                    width={Math.max(0.2, barWidth * 0.92)}
                    height={Math.abs(ty(value) - ty(0))}
                    rx={Math.min(barWidth / 6, 4)}
                    fill="var(--plot-ink)"
                    opacity={hover !== undefined && k !== hover ? 0.52 : 0.92}
                  />
                ))
              ) : (
                <>
                  {j === visible.length - 1 && (
                    <>
                      <defs>
                        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
                          <stop
                            offset="0%"
                            stopColor="var(--plot-ink)"
                            stopOpacity=".17"
                          />
                          <stop
                            offset="100%"
                            stopColor="var(--plot-ink)"
                            stopOpacity=".008"
                          />
                        </linearGradient>
                      </defs>
                      <polygon
                        points={`${left},${top + h} ${points(values)} ${left + w},${top + h}`}
                        fill={`url(#${id})`}
                      />
                    </>
                  )}
                  <polyline
                    points={points(values)}
                    fill="none"
                    stroke="var(--plot-ink)"
                    strokeLinejoin="round"
                    strokeLinecap="round"
                    strokeWidth={j === visible.length - 1 ? 2.5 : 1.6}
                  />
                  {values.length <= 18 &&
                    values.map((val, k) => (
                      <circle
                        key={k}
                        cx={center(k)}
                        cy={ty(val)}
                        r={3.5}
                        stroke="var(--panel)"
                        strokeWidth={1.6}
                        fill="var(--plot-ink)"
                      />
                    ))}
                </>
              )}
            </g>
          ))}
          <g>
            {hover !== undefined && (
              <line
                x1={center(index)}
                x2={center(index)}
                y1={top}
                y2={top + h}
                stroke="var(--soft)"
                strokeDasharray="3 3"
              />
            )}
            {!bars &&
              visible.map(({ values, i }) => (
                <circle
                  key={i}
                  cx={center(index)}
                  cy={ty(values[index])}
                  r={4.6}
                  className={`sb-color-${i}`}
                  fill="var(--plot-ink)"
                  stroke="var(--panel)"
                  strokeWidth={2}
                />
              ))}
          </g>
        </svg>
      </div>
      <div className="sb-axis">
        {axis} · {cellText(x[index])}
      </div>
    </div>
  );
}
