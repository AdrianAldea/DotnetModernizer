import { useState } from "react";
import type { MigrationRun } from "./api";
import { count } from "./text";
import { Proof } from "./Proof";
import { Decision, RunPage, Stopped, type RunActions } from "./RunPage";
import { UnitView } from "./UnitView";

interface Props extends RunActions {
  run: MigrationRun;
}

function Summary({ run, onDecide, onContinue }: Props) {
  const risks = run.units.reduce((sum, unit) => sum + unit.risks.length, 0);
  switch (run.status) {
    case "waiting":
      return (
        <Decision approve="Approve and migrate" onDecide={onDecide}>
          <strong>
            The plan covers {count(run.units.length, "file")} and found {count(risks, "risk")}.
          </strong>{" "}
          Select a file to see its risks. Nothing has been migrated yet.
        </Decision>
      );
    case "running": {
      const done = run.units.filter((unit) => unit.status !== "pending" && unit.status !== "running").length;
      return (
        <p role="status">
          {run.units.length === 0
            ? "Analyzing the source files…"
            : `${done} of ${count(run.units.length, "file")} done`}
        </p>
      );
    }
    case "failed":
    case "paused":
      return <Stopped error={run.error} onContinue={onContinue} />;
    case "rejected":
      return <p>You rejected this plan. Nothing was migrated.</p>;
    case "finished": {
      const { metrics } = run;
      return (
        <div>
          <p>
            <strong>
              {metrics.passed} of {count(metrics.units, "file")} passed.
            </strong>{" "}
            {metrics.passed_first_attempt} on the first attempt, {metrics.passed_after_reflection} after a correction.
            {metrics.input_tokens > 0 &&
              ` ${(metrics.input_tokens + metrics.output_tokens).toLocaleString("en")} tokens used.`}
          </p>
          <p>
            Saved to <span className="file">{run.out}</span>
          </p>
          {run.integration && !run.integration.ok && (
            <div className="notice notice-bad">
              <p>The accepted files do not work together:</p>
              <pre>{run.integration.details.join("\n")}</pre>
            </div>
          )}
        </div>
      );
    }
  }
}

export function RunView(props: Props) {
  const { run } = props;
  const [selected, setSelected] = useState("");
  const unit = run.units.find((candidate) => candidate.id === selected) ?? run.units[0];

  return (
    <RunPage run={run} title={run.project} summary={<Summary {...props} />}>
      {unit && (
        <div className="workspace">
          <nav aria-label="Files in migration order">
            <ol>
              {run.units.map((candidate) => (
                <li key={candidate.id}>
                  <button
                    className="unit"
                    aria-current={candidate.id === unit.id}
                    onClick={() => setSelected(candidate.id)}
                  >
                    <span className="file">{candidate.id}</span>
                    {run.status === "waiting" ? (
                      <span className="proof quiet">{count(candidate.risks.length, "risk")}</span>
                    ) : (
                      <Proof unit={candidate} />
                    )}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
          <UnitView key={unit.id} unit={unit} />
        </div>
      )}
    </RunPage>
  );
}
