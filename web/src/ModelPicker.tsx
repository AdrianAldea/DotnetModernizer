import { useCallback, useEffect, useState } from "react";
import { api, type ModelChoice } from "./api";

const nameOf = (model: string) => (model === "replay" ? "None" : model.replace(/^ollama:/, ""));

/** Connects a model from the user's own Ollama. The server refuses every other model. */
export function ModelPicker({ onChosen }: { onChosen: () => void }) {
  const [choice, setChoice] = useState<ModelChoice | null>(null);
  const [problem, setProblem] = useState("");
  const [isBusy, setBusy] = useState(false);

  const look = useCallback(async () => {
    setBusy(true);
    try {
      setChoice(await api.models());
      setProblem("");
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => void look(), [look]);

  const choose = async (name: string) => {
    setBusy(true);
    try {
      await api.chooseModel(name);
      setChoice((known) => known && { ...known, current: name });
      setProblem("");
      onChosen();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // The current model stays visible when Ollama is not running.
  const models = choice ? [...new Set([choice.default, choice.current, ...choice.installed])] : [];
  const isLocal = choice?.current.startsWith("ollama:");
  return (
    <section className="model">
      <h2>AI model</h2>
      <div className="choice">
        <label>
          Fix problems with{" "}
          <select value={choice?.current} disabled={isBusy} onChange={(event) => void choose(event.target.value)}>
            {models.map((model) => (
              <option key={model} value={model}>
                {nameOf(model)}
              </option>
            ))}
          </select>
        </label>
        <button disabled={isBusy} onClick={() => void look()}>
          Look for local models
        </button>
      </div>
      {isBusy && !choice && <p role="status">Asking Ollama for its models…</p>}
      {isLocal && (
        <p className="quiet">
          New runs use this model from your Ollama. Small models make mistakes, so check what each run reports.
        </p>
      )}
      {choice?.problem && <p className="notice">{choice.problem}</p>}
      {choice && !choice.problem && choice.installed.length === 0 && (
        <p className="notice">
          Ollama is running, but has no local model. Get one with <code>ollama pull</code>, then look again.
        </p>
      )}
      {problem && (
        <p className="notice notice-bad" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
