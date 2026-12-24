import { type ReactNode, useState } from "react";
import type { Finding, HistoryEntry, Problem, Step, UpgradeRun } from "./api";
import { Diff } from "./Diff";
import { RUN_STATUS } from "./StartView";
import { count } from "./text";

interface Props {
  run: UpgradeRun;
  onDecide: (approved: boolean) => void;
  onContinue: () => void;
}

// 0 is .NET Framework, 1.0 to 3.1 are .NET Core, and later versions are whole numbers.
const version = (value: number) =>
  value === 0 ? ".NET Framework" : value < 5 ? `.NET Core ${value.toFixed(1)}` : `.NET ${value}`;

const since = (value: number) => (value === 1 ? "in .NET, unlike .NET Framework" : `since ${version(value)}`);

function activity(step: Step, attempt: number, run: UpgradeRun): string {
  const target = version(run.target);
  switch (step) {
    case "assessing":
      return "Reading the solution…";
    case "baseline":
      return `Running the ${version(run.assessment?.source ?? 0)} version twice, to learn what it does…`;
    case "verifying":
      return attempt
        ? `Building on ${target} and comparing again, after attempt ${attempt}…`
        : `Building on ${target} and comparing…`;
    case "fixing":
      return `Looking for a fix, attempt ${attempt}…`;
    case "finishing":
      return "Checking what remains…";
  }
}

function Summary({ run, onDecide, onContinue }: Props) {
  const plan = run.assessment;
  switch (run.status) {
    case "waiting":
      return (
        <div className="decision">
          <p>
            <strong>
              {plan?.findings.length
                ? `${count(plan.findings.length, "place")} in your code can behave differently on ${version(run.target)}.`
                : `No code was found that is known to behave differently on ${version(run.target)}.`}
            </strong>{" "}
            Project files are updated first, then the old and the new version run side by side.
          </p>
          <button className="primary" onClick={() => onDecide(true)}>
            Approve and upgrade
          </button>
          <button onClick={() => onDecide(false)}>Reject plan</button>
        </div>
      );
    case "running":
      return <p role="status">{run.step ? activity(run.step.step, run.step.attempt, run) : "Starting…"}</p>;
    case "failed":
    case "paused":
      return (
        <div className="decision">
          <p>
            <strong className="multiline">{run.error || "This run stopped before it was finished."}</strong> Completed
            work is saved.
          </p>
          <button className="primary" onClick={onContinue}>
            Continue run
          </button>
        </div>
      );
    case "rejected":
      return <p>You rejected this plan. Nothing was changed.</p>;
    case "finished":
      return (
        <div className={run.outcome === "upgraded" ? "result result-good" : "result result-bad"}>
          <p>
            <strong>{run.evidence}</strong>
          </p>
          {run.baseline_note && <p>{run.baseline_note}</p>}
          {run.outcome !== "baseline_failed" && (
            <p>
              To use it, run <code>git apply {run.out}/upgrade.patch</code> on a new branch.
            </p>
          )}
        </div>
      );
  }
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3>{title}</h3>
      {children}
    </section>
  );
}

const Place = ({ file, line }: { file: string; line?: number }) =>
  file ? (
    <span className="file quiet">
      {file}
      {line ? `:${line}` : ""}
    </span>
  ) : null;

/** One entry per kind of change, because old code can print numbers in hundreds of places. */
function Findings({ items }: { items: Finding[] }) {
  const groups = new Map<string, Finding[]>();
  for (const item of items) {
    const text = `${item.description} (${since(item.since)})`;
    groups.set(text, [...(groups.get(text) ?? []), item]);
  }
  return (
    <ul className="entries">
      {[...groups].map(([text, places]) => (
        <li key={text}>
          {text}
          {places.map((item) => (
            <Place key={`${item.file}:${item.line}`} file={item.file} line={item.line} />
          ))}
        </li>
      ))}
    </ul>
  );
}

function Problems({ items }: { items: Problem[] }) {
  return (
    <ul className="entries">
      {items.map((item, index) => (
        <li key={index}>
          <pre className="wrapped">{[item.code, item.message].filter(Boolean).join(" ")}</pre>
          <Place file={item.file} line={item.line} />
        </li>
      ))}
    </ul>
  );
}

function Attempts({ history }: { history: HistoryEntry[] }) {
  const attempts = history.filter((entry) => entry.explanation !== undefined);
  return attempts.map((entry) => {
    const result = history.find((other) => other.attempt === entry.attempt && other.problems);
    const left = result?.problems?.length ?? 0;
    const isGood = result?.event === "kept";
    const verdict = entry.reasons?.length
      ? `Rejected before it was tried. ${entry.reasons.join(". ")}`
      : result?.event === "undone"
        ? "Undone, because it did not improve the result"
        : result
          ? left
            ? `Kept, with ${count(left, "problem")} left`
            : "Kept, and no problems are left"
          : "Being checked";
    return (
      <section className={isGood ? "attempt attempt-kept" : "attempt"} key={entry.attempt}>
        <h3>Attempt {entry.attempt}</h3>
        <p>{entry.explanation}</p>
        <p className="quiet">{verdict}.</p>
        {left > 0 && (
          <details>
            <summary>Show what was still wrong</summary>
            <Problems items={result!.problems!} />
          </details>
        )}
      </section>
    );
  });
}

function OverviewPage({ run }: { run: UpgradeRun }) {
  const plan = run.assessment!;
  const manual = [...plan.manual, ...run.review];
  const isFinished = run.status === "finished";
  return (
    <article>
      {plan.warning && <p className="notice">{plan.warning}</p>}
      {run.problems.length > 0 && (
        <Section title="Open problems">
          <Problems items={run.problems} />
        </Section>
      )}
      <Attempts history={run.history} />
      {isFinished ? (
        run.remaining.length > 0 && (
          <Section title="Check these places yourself">
            <p>They can still behave differently in cases that your tests and checks do not cover.</p>
            <Findings items={run.remaining} />
          </Section>
        )
      ) : (
        plan.findings.length > 0 && (
          <Section title={`Code that can behave differently on ${version(run.target)}`}>
            <Findings items={plan.findings} />
          </Section>
        )
      )}
      <Section title="Compared before and after">
        {plan.tests.length + plan.programs.length === 0 ? (
          <p>Nothing. Without tests or checks, changed behavior goes unnoticed. Add checks to upgrade.json.</p>
        ) : (
          <ul className="entries">
            {plan.tests.map((path) => (
              <li key={path}>
                Results of all tests that pass today
                <Place file={path} />
              </li>
            ))}
            {plan.programs.map((program, index) => (
              <li key={index}>
                {program.requests.length
                  ? `Responses to ${program.requests.map((request) => request.path).join(", ")}`
                  : "Everything it prints"}
                <Place file={[program.project, ...program.args].join(" ")} />
              </li>
            ))}
          </ul>
        )}
        {run.unstable.length > 0 && <p className="quiet">Left out: {run.unstable.join("; ")}.</p>}
      </Section>
      <Section title="Updated without AI">
        <ul className="entries">
          {plan.changes.map((change, index) => (
            <li key={index}>
              {change.text}
              <Place file={change.file} />
            </li>
          ))}
          {Object.entries(plan.packages).map(([name, change]) => (
            <li key={name}>
              {name} {change.from} becomes {change.to}
            </li>
          ))}
        </ul>
      </Section>
      {manual.length > 0 && (
        <Section title="Decide yourself">
          <ul className="entries">
            {manual.map((note, index) => (
              <li key={index}>
                {note.text}
                <Place file={note.file} />
              </li>
            ))}
          </ul>
        </Section>
      )}
    </article>
  );
}

export function UpgradeView(props: Props) {
  const { run } = props;
  const [selected, setSelected] = useState("");
  const file = run.files.find((candidate) => candidate.path === selected);
  const groups = [
    { title: "Changed by rules", files: run.files.filter((candidate) => !candidate.by_ai) },
    { title: "Changed by AI", files: run.files.filter((candidate) => candidate.by_ai) },
  ];

  return (
    <div className="run">
      <header>
        <a href="#">All projects</a>
        <h1>
          {run.project}
          {run.assessment && `: ${version(run.assessment.source)} to ${version(run.target)}`}
        </h1>
        <span className="quiet">{RUN_STATUS[run.status]}</span>
      </header>
      <section className="summary">
        <Summary {...props} />
        {run.warning && <p className="notice">{run.warning}</p>}
      </section>
      {run.assessment && (
        <div className="workspace">
          <nav aria-label="Changed files">
            <div className="sticky">
              <button className="unit" aria-current={!file} onClick={() => setSelected("")}>
                {run.status === "waiting" ? "Plan" : "Overview"}
              </button>
              {groups.map(
                (group) =>
                  group.files.length > 0 && (
                    <div key={group.title}>
                      <h2 className="group">{group.title}</h2>
                      {group.files.map((candidate) => (
                        <button
                          key={candidate.path}
                          className="unit"
                          aria-current={candidate === file}
                          onClick={() => setSelected(candidate.path)}
                        >
                          <span className="file">{candidate.path.split("/").at(-1)}</span>
                          <span className="folder quiet">{candidate.path.split("/").slice(0, -1).join("/")}</span>
                        </button>
                      ))}
                    </div>
                  ),
              )}
            </div>
          </nav>
          {file ? (
            <article>
              <h2 className="file">{file.path}</h2>
              <Diff before={file.before} after={file.after} />
            </article>
          ) : (
            <OverviewPage run={run} />
          )}
        </div>
      )}
    </div>
  );
}
