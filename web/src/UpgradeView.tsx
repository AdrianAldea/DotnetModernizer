import { type ReactNode, useState } from "react";
import { flushSync } from "react-dom";
import type { Finding, Step, UpgradeRun } from "./api";
import { Conversation, canWrite, type Draft } from "./Conversation";
import { Diff } from "./Diff";
import { Place, Problems } from "./Problems";
import { Decision, RunPage, Stopped, type RunActions } from "./RunPage";
import { count } from "./text";

interface Props extends RunActions {
  run: UpgradeRun;
  onWrite: Draft["onWrite"];
}

const progress = (run: UpgradeRun) => (run.step ? activity(run.step.step, run.step.attempt, run) : "Starting…");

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
    case "probing":
      return `Calling the methods that attempt ${attempt} changed with edge cases, in both versions…`;
    case "fixing":
      return `Looking for a fix, attempt ${attempt}…`;
    case "finishing":
      return "Checking what remains…";
  }
}

function Summary({ run, onDecide, onContinue, onOpenConversation }: Props & { onOpenConversation: () => void }) {
  const plan = run.assessment;
  switch (run.status) {
    case "waiting":
      return (
        <Decision approve="Approve and upgrade" onDecide={onDecide}>
          <strong>
            {plan?.findings.length
              ? `${count(plan.findings.length, "place")} in your code can behave differently on ${version(run.target)}.`
              : `No code was found that is known to behave differently on ${version(run.target)}.`}
          </strong>{" "}
          Project files are updated first, then the old and the new version run side by side.
        </Decision>
      );
    case "running":
      return <p role="status">{progress(run)}</p>;
    case "failed":
    case "paused":
      return <Stopped error={run.error} onContinue={onContinue} />;
    case "rejected":
      return <p>You rejected this plan. Nothing was changed.</p>;
    case "finished": {
      // Tests and output are right, but a changed method is not. That needs a look before it counts as good.
      const isDoubtful = run.problems.some((problem) => problem.kind === "edge");
      const verdict = run.outcome !== "upgraded" ? " result-bad" : isDoubtful ? "" : " result-good";
      return (
        <div className={`result${verdict}`}>
          <p>
            <strong>{run.evidence}</strong>
          </p>
          {run.baseline_note && <p>{run.baseline_note}</p>}
          {run.outcome !== "baseline_failed" && (
            <p>
              {run.outcome === "upgraded" ? "To use it" : "To finish it by hand"}, run <code>git apply "{run.out}/upgrade.patch"</code> on a new branch.
            </p>
          )}
          {canWrite(run) && (
            <button className="link" onClick={onOpenConversation}>
              Write to the AI to change something
            </button>
          )}
        </div>
      );
    }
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

function OverviewPage({ run, ...conversation }: { run: UpgradeRun } & Draft) {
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
      <Conversation run={run} progress={progress(run)} {...conversation} />
      {isFinished
        ? run.remaining.length > 0 && (
            <Section title="Check these places yourself">
              <p>They can still behave differently in cases that your tests and checks do not cover.</p>
              <Findings items={run.remaining} />
            </Section>
          )
        : plan.findings.length > 0 && (
            <Section title={`Code that can behave differently on ${version(run.target)}`}>
              <Findings items={plan.findings} />
            </Section>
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
        {run.failing_before.length > 0 && (
          <p className="quiet">Failed before the upgrade, so not compared: {run.failing_before.join("; ")}.</p>
        )}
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

  const [draft, setDraft] = useState("");
  const openConversation = (about = "") => {
    // The text field must be on the page before it can get the focus.
    flushSync(() => {
      setSelected("");
      if (about && !draft.includes(about)) setDraft(draft ? `${draft} ${about}: ` : `${about}: `);
    });
    document.getElementById("message")?.focus();
  };

  const plan = run.assessment;
  const title = plan ? `${run.project}: ${version(plan.source)} to ${version(run.target)}` : run.project;
  return (
    <RunPage run={run} title={title} summary={<Summary {...props} onOpenConversation={() => openConversation()} />}>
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
              {canWrite(run) && (
                <p>
                  <button onClick={() => openConversation(file.path)}>Write to the AI about this file</button>
                </p>
              )}
              <Diff before={file.before} after={file.after} />
            </article>
          ) : (
            <OverviewPage run={run} draft={draft} onDraft={setDraft} onWrite={props.onWrite} />
          )}
        </div>
      )}
    </RunPage>
  );
}
