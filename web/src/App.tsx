import { useCallback, useEffect, useState } from "react";
import { api, type Overview, type Run } from "./api";
import { RunView } from "./RunView";
import { StartView } from "./StartView";
import { UpgradeView } from "./UpgradeView";

const runInAddress = () => window.location.hash.slice(1);

/** The address holds the run id, so a reload or the back button returns to the same run. */
export function App() {
  const [runId, setRunId] = useState(runInAddress);
  const [loaded, setRun] = useState<Run | null>(null);
  const run = loaded?.id === runId ? loaded : null; // never show the previous run under a new address
  const [overview, setOverview] = useState<Overview | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    const follow = () => setRunId(runInAddress());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  const refresh = useCallback(async () => {
    try {
      if (runId) setRun(await api.run(runId));
      else setOverview(await api.overview());
      setProblem("");
    } catch (error) {
      setProblem((error as Error).message);
    }
  }, [runId]);

  useEffect(() => void refresh(), [refresh]);

  const isRunning = run?.status === "running";
  useEffect(() => {
    if (!isRunning) return;
    const timer = setInterval(refresh, 1000);
    return () => clearInterval(timer);
  }, [isRunning, refresh]);

  /** Returns whether it worked. */
  const attempt = async (action: () => Promise<void>) => {
    try {
      setProblem("");
      await action();
      return true;
    } catch (error) {
      setProblem((error as Error).message);
      return false;
    }
  };

  /** Runs an action that returns a run, and shows that run. */
  const act = (action: () => Promise<{ id: string }>) =>
    attempt(async () => {
      const { id } = await action();
      if (id === runId) await refresh();
      else window.location.hash = id;
    });

  const remove = (project: string) =>
    attempt(async () => {
      await api.remove(project);
      await refresh();
    });

  const actions = run && {
    onDecide: (approved: boolean) => act(() => api.decide(run.id, approved)),
    onContinue: () => act(() => api.resume(run.id)),
  };
  return (
    <>
      {problem && (
        <p className="notice notice-bad" role="alert">
          {problem}
        </p>
      )}
      {run?.kind === "migration" && <RunView run={run} {...actions!} />}
      {run?.kind === "upgrade" && (
        <UpgradeView run={run} {...actions!} onWrite={(text, onlyAnswer) => act(() => api.write(run.id, text, onlyAnswer))} />
      )}
      {!runId && overview && (
        <StartView
          overview={overview}
          onStart={(project, target) => act(() => api.start(project, target))}
          onChanged={refresh}
          onRemove={remove}
        />
      )}
    </>
  );
}
