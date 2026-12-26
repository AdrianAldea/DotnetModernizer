import { type FormEvent, type KeyboardEvent, useState } from "react";
import type { HistoryEntry, UpgradeRun } from "./api";
import { Attempt } from "./Attempt";

/** The message that is being written. The page keeps it, so it survives a look at a file. */
export interface Draft {
  draft: string;
  onDraft: (text: string) => void;
  /** Sends a message to the AI. Returns whether it was accepted */
  onWrite: (text: string, onlyAnswer: boolean) => Promise<boolean>;
}

const hasResult = (run: UpgradeRun) => run.status === "finished" && run.outcome !== "baseline_failed";
const hasModel = (run: UpgradeRun) => run.model !== "none" && run.model !== "replay";
export const canWrite = (run: UpgradeRun) => hasResult(run) && hasModel(run);

/** Everything the AI tried, with the messages of the person in between. */
export function Conversation({
  run,
  progress,
  ...draft
}: {
  run: UpgradeRun;
  progress: string;
} & Draft) {
  const hasMessage = run.history.some((entry) => entry.event === "asked");
  return (
    <>
      {run.history.map((entry, index) => (
        <Entry key={index} entry={entry} history={run.history} />
      ))}
      {hasMessage && run.status === "running" && <p className="proof proof-live">{progress}</p>}
      {hasResult(run) && <Composer run={run} {...draft} />}
    </>
  );
}

function Entry({ entry, history }: { entry: HistoryEntry; history: HistoryEntry[] }) {
  if (entry.event === "asked") {
    return (
      <section className="message">
        <h3>You</h3>
        <p className="multiline">{entry.message}</p>
      </section>
    );
  }
  if (entry.event === "answered") {
    return (
      <section className="answer">
        <h3>AI</h3>
        <p className="multiline">{entry.explanation}</p>
        <p className="quiet">Nothing was changed.</p>
      </section>
    );
  }
  return entry.explanation === undefined ? null : <Attempt entry={entry} history={history} />;
}

function Composer({ run, draft, onDraft, onWrite }: { run: UpgradeRun } & Draft) {
  const [isSending, setSending] = useState(false);
  if (!hasModel(run)) {
    return (
      <p className="quiet">
        This run did not use an AI model, so you cannot write to one here. Choose a model on the{" "}
        <a href="#">start page</a> and start a new run.
      </p>
    );
  }

  const send = async (onlyAnswer: boolean) => {
    if (!draft.trim() || isSending) return;
    setSending(true);
    if (await onWrite(draft, onlyAnswer)) onDraft(""); // a message that was refused stays, so it can be sent again
    setSending(false);
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send(false);
  };
  const sendWithEnter = (event: KeyboardEvent) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send(false);
  };
  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="message">
        <strong>Write to the AI</strong>
      </label>
      <textarea
        id="message"
        rows={3}
        maxLength={4000}
        placeholder="This does not work. Fix it in another way."
        value={draft}
        onChange={(event) => onDraft(event.target.value)}
        onKeyDown={sendWithEnter}
      />
      <div className="choice">
        <button className="primary" disabled={!draft.trim() || isSending}>
          Ask for a fix
        </button>
        <button type="button" disabled={!draft.trim() || isSending} onClick={() => void send(true)}>
          Only ask a question
        </button>
        <span className="quiet">
          It remembers this conversation. Name a file, such as Startup.cs, to talk about it. For a fix, it continues from the current files and tries up to 3 times. Every change is built and compared again.
        </span>
      </div>
    </form>
  );
}
