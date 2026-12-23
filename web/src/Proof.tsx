import type { Unit } from "./api";

const STRENGTH: Record<string, number> = { compiled: 1, applied: 2, executed: 3, behavior: 3 };
const STEP = { writing: "Writing", verifying: "Checking", reflecting: "Finding the cause" };

/** Shows how strongly a file is proven: it compiles, it runs, or it gives the expected results. */
export function Proof({ unit }: { unit: Unit }) {
  if (unit.step) {
    return (
      <span className="proof proof-live">
        {STEP[unit.step.step]}
        {unit.step.attempt > 1 && `, attempt ${unit.step.attempt}`}
      </span>
    );
  }
  if (unit.status === "pending") return <span className="proof quiet">Not started</span>;

  const isRejected = unit.status === "escalated" || unit.status === "blocked";
  const strength = isRejected ? 0 : (STRENGTH[unit.level] ?? 0);
  const label = isRejected
    ? unit.status === "blocked"
      ? "Blocked"
      : "Rejected"
    : (["Not checked", "Compiles", "Runs", "Verified"][strength] ?? "");
  return (
    <span className={`proof ${isRejected ? "proof-bad" : `proof-${strength}`}`} title={unit.evidence}>
      <span className="bar" aria-hidden="true">
        {[1, 2, 3].map((step) => (
          <i key={step} className={step <= strength ? "on" : ""} />
        ))}
      </span>
      {label}
    </span>
  );
}
