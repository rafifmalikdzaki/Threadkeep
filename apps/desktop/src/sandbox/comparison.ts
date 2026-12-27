import type { Draft } from "./contract";

export function scoreDraft(
  baseline: string,
  candidate: string,
  threshold: string,
): Draft {
  return {
    name: "comparison",
    language: "python",
    input: JSON.stringify({ baseline, candidate, threshold }, null, 2),
    source: `from decimal import Decimal

# This copy is independent of the reviewed job.
before = Decimal(data["baseline"])
after = Decimal(data["candidate"])
limit = Decimal(data["threshold"])
drop = before - after

print(f"Macro-F1 drop  {drop}")
print(f"Threshold      {limit}")
print("Threshold reached" if drop >= limit
      else "Below threshold")

[
    {"Run": "Baseline", "Macro-F1": float(before)},
    {"Run": "Candidate", "Macro-F1": float(after)},
]`,
  };
}
