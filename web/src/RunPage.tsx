import type { ReactNode } from "react";
import type { Run, RunStatus } from "./api";

export const RUN_STATUS: Record<RunStatus, string> = {
  running: "Running",
  waiting: "Waiting for your approval",
  paused: "Paused",
  failed: "Stopped by an error",
  rejected: "Plan rejected",
  finished: "Finished",
};

export interface RunActions {
  onDecide: (approved: boolean) => void;
  onContinue: () => void;
}

/** The frame around every run: its title, a summary, and the details below. */
export function RunPage({
  run,
  title,
  summary,
  children,
}: {
  run: Run;
  title: string;
  summary: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="run">
      <header>
        <a href="#">All projects</a>
        <h1>{title}</h1>
        <span className="quiet">{RUN_STATUS[run.status]}</span>
      </header>
      <section className="summary">
        {summary}
        {run.warning && <p className="notice">{run.warning}</p>}
      </section>
      {children}
    </div>
  );
}

/** Asks for the approval of a plan. The children say what the plan contains. */
export function Decision({
  approve,
  onDecide,
  children,
}: {
  approve: string;
  onDecide: RunActions["onDecide"];
  children: ReactNode;
}) {
  return (
    <div className="decision">
      <p>{children}</p>
      <button className="primary" onClick={() => onDecide(true)}>
        {approve}
      </button>
      <button onClick={() => onDecide(false)}>Reject plan</button>
    </div>
  );
}

export function Stopped({ error, onContinue }: { error: string; onContinue: RunActions["onContinue"] }) {
  return (
    <div className="decision">
      <p>
        <strong className="multiline">{error || "This run stopped before it was finished."}</strong> Completed work is
        saved.
      </p>
      <button className="primary" onClick={onContinue}>
        Continue run
      </button>
    </div>
  );
}
