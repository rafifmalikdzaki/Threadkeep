import type { Draft } from "./contract";

export const signal: Draft = {
  name: "signal",
  language: "python",
  input: JSON.stringify({ samples: 96, window: 6 }, null, 2),
  source: `from math import sin, cos
from statistics import mean

# Smooth a synthetic sensor signal.
window = data["window"]
readings = []
series = []

for t in range(data["samples"]):
    wave = 32 + 9 * sin(t / 9) + 5 * cos(t / 4)
    noise = 4 * sin(t * 2.3) + 3 * cos(t * 1.7)
    readings.append(wave + noise)
    avg = mean(readings[-window:])
    series.append({
        "Step": t,
        "Raw": round(readings[-1], 2),
        "Smoothed": round(avg, 2),
    })

print(f"Processed {len(series)} samples")
print(f"Moving average over {window} steps")
series`,
};

// Public synthetic v18 totals from site/assets/retrieval-v18.json. The
// sandbox does not read the user's saved notes or the application database.
const memory: Draft = {
  name: "retrieval",
  language: "python",
  input: JSON.stringify(
    [
      { task: "Chat", hits: 46, before: 163, after: 92 },
      { task: "Job", hits: 76, before: 140, after: 93 },
    ],
    null,
    2,
  ),
  source: `from decimal import Decimal

# Synthetic Threadkeep retrieval study, v18.
def precision(hits, extra):
    total = Decimal(hits + extra)
    return (100 * Decimal(hits) / total).quantize(
        Decimal("0.01")
    )

results = []
for row in data:
    hits = row["hits"]
    before = precision(hits, row["before"])
    after = precision(hits, row["after"])
    print(f"{row['task']} · {before}% to {after}%")
    results.append({
        "Task": row["task"],
        "Before": float(before),
        "After": float(after),
    })

results`,
};

const backoff: Draft = {
  name: "backoff",
  language: "javascript",
  input: JSON.stringify({ attempts: 8, base: 2, ceiling: 45 }, null, 2),
  source: `// Compare two retry schedules in seconds.
// This calculates delays without scheduling a job.
const { attempts, base, ceiling } = data;
const delays = [];

for (let i = 0; i < attempts; i++) {
  delays.push({
    Attempt: i + 1,
    Linear: Math.min(ceiling, base * (i + 1)),
    Exponential: Math.min(ceiling, base * 2 ** i),
  });
}

console.log(attempts, "attempts");
console.log("Maximum delay", ceiling, "seconds");
delays;`,
};

export const queueDraft = (workers: number): Draft => ({
  name: "queue",
  language: "javascript",
  input: JSON.stringify(
    { workers, arrivals: [3, 4, 8, 5, 3, 2, 7, 10, 6, 2, 1, 1, 0, 3, 1, 0] },
    null,
    2,
  ),
  source: `// Count the jobs still waiting after each tick.
const { workers, arrivals } = data;
let waiting = 0;
const rows = arrivals.map((count, i) => {
  waiting = Math.max(0, waiting + count - workers);
  return {
    Tick: i + 1,
    Arrivals: count,
    Waiting: waiting,
  };
});

console.log("Peak queue", Math.max(
  ...rows.map(row => row.Waiting)
));
rows;`,
});

export const examples = [
  { title: "Signal smoothing", draft: signal },
  { title: "Memory precision", draft: memory },
  { title: "Retry schedules", draft: backoff },
  { title: "Queue simulation", draft: queueDraft(4) },
];
