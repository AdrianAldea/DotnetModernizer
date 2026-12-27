import type { HistoryEntry } from "./api";
import { Problems } from "./Problems";
import { count } from "./text";

/** One answer of the AI, and what became of it. */
export function Attempt({ entry, history }: { entry: HistoryEntry; history: HistoryEntry[] }) {
  const result = history.find((other) => other.attempt === entry.attempt && other.problems);
  const left = result?.problems?.length ?? 0;
  const isGood = result?.event === "kept";
  const dropped = result?.dropped?.join(", ");
  const kept = dropped ? `Kept without the change in ${dropped}, which did not build` : "Kept";
  const verdict = entry.reasons?.length
    ? `Rejected before it was tried. ${entry.reasons.join(". ")}`
    : result?.event === "undone"
      ? result.problems!.some((problem) => problem.kind === "error")
        ? "Undone, because it did not build"
        : "Undone, because it did not improve the result"
      : result
        ? left
          ? `${kept}, with ${count(left, "problem")} left`
          : `${kept}, and no problems are left`
        : "Being checked";
  return (
    <section className={isGood ? "attempt attempt-kept" : "attempt"}>
      <h3>Attempt {entry.attempt}</h3>
      <p>{entry.explanation}</p>
      <p className="quiet">{verdict}.</p>
      {entry.skipped && entry.skipped.length > 0 && (
        <p className="quiet">Not used: {entry.skipped.join(". ")}.</p>
      )}
      {result?.errors && (
        <details>
          <summary>Show the build errors</summary>
          <Problems items={result.errors} />
        </details>
      )}
      {left > 0 && (
        <details>
          <summary>Show what was still wrong</summary>
          <Problems items={result!.problems!} />
        </details>
      )}
    </section>
  );
}
