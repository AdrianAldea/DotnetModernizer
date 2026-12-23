import { useState } from "react";
import type { MigrationRun } from "./api";
import { count } from "./text";
import { Proof } from "./Proof";
import { RUN_STATUS } from "./StartView";
import { UnitView } from "./UnitView";

interface Props {
  run: MigrationRun;
  onDecide: (approved: boolean) => void;
  onContinue: () => void;
}


function Summary({ run, onDecide, onContinue }: Props) {
  const risks = run.units.reduce((sum, unit) => sum + unit.risks.length, 0);
  switch (run.status) {
    case "waiting":
      return (
        <div className="decision">
          <p>
            <strong>
              The plan covers {count(run.units.length, "file")} and found {count(risks, "risk")}.
            </strong>{" "}
            Select a file to see its risks. Nothing has been migrated yet.
          </p>
          <button className="primary" onClick={() => onDecide(true)}>
            Approve and migrate
          </button>
          <button onClick={() => onDecide(false)}>Reject plan</button>
        </div>
      );
    case "running": {
      const done = run.units.filter((unit) => unit.status !== "pending" && unit.status !== "running").length;
      return (
        <p role="status">
          {run.units.length === 0 ? "Analyzing the source files…" : `${done} of ${count(run.units.length, "file")} done`}
        </p>
      );
    }
    case "failed":
    case "paused":
      return (
        <div className="decision">
          <p>
            <strong>{run.error || "This run stopped before it was finished."}</strong> Completed work is saved.
          </p>
          <button className="primary" onClick={onContinue}>
            Continue run
          </button>
        </div>
      );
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
    <div className="run">
      <header>
        <a href="#">All projects</a>
        <h1>{run.project}</h1>
        <span className="quiet">{RUN_STATUS[run.status]}</span>
      </header>
      <section className="summary">
        <Summary {...props} />
        {run.warning && <p className="notice">{run.warning}</p>}
      </section>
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
    </div>
  );
}
