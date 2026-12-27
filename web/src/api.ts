export type RunStatus = "running" | "waiting" | "paused" | "failed" | "rejected" | "finished";
export type UnitStatus = "pending" | "running" | "passed" | "needs_review" | "escalated" | "blocked";

export interface Attempt {
  attempt: number;
  level: string;
  failure: string;
  lesson: string;
  code: string;
}

export interface Unit {
  id: string;
  kind: "csharp" | "sql";
  sources: string[];
  target: string;
  depends_on: string[];
  risks: { id: string; description: string; line: number; file: string }[];
  status: UnitStatus;
  step: { step: "writing" | "verifying" | "reflecting"; attempt: number } | null;
  evidence: string;
  level: string;
  legacy: string;
  code: string;
  attempts: number;
  history: Attempt[];
}

export interface Metrics {
  units: number;
  passed: number;
  passed_first_attempt: number;
  passed_after_reflection: number;
  input_tokens: number;
  output_tokens: number;
}

interface CommonRun {
  id: string;
  project: string;
  model: string;
  sandbox: string;
  out: string;
  status: RunStatus;
  error: string;
  warning: string;
  summary: string;
}

/** Rewrites legacy files one by one. */
export interface MigrationRun extends CommonRun {
  kind: "migration";
  units: Unit[];
  metrics: Metrics;
  integration: { ok: boolean; details: string[] } | null;
}

export interface Note {
  file: string;
  text: string;
}

export interface Finding {
  id: string;
  since: number;
  description: string;
  file: string;
  line: number;
}

export interface Problem {
  /** `edge`: a method that the AI changed gives another result for an unusual value */
  kind: "error" | "behavior" | "edge" | "obsolete";
  message: string;
  file: string;
  line: number;
  code: string;
}

export interface Assessment {
  /** 0 for .NET Framework, 2.1 for .NET Core 2.1, 8 for .NET 8 */
  source: number;
  target: number;
  tests: string[];
  programs: { project: string; args: string[]; requests: { path: string }[] }[];
  changes: Note[];
  manual: Note[];
  packages: Record<string, { from: string; to: string }>;
  findings: Finding[];
  warning: string;
}

export type Step = "assessing" | "baseline" | "verifying" | "probing" | "fixing" | "finishing";

export interface HistoryEntry {
  attempt: number;
  /** `asked`: a person wrote to the AI. `answered`: it replied without changing anything */
  event: "proposed" | "rejected" | "kept" | "undone" | "asked" | "answered";
  message?: string;
  explanation?: string;
  edited?: string[];
  reasons?: string[];
  /** Why single edits or packages were not used, while the rest was tried */
  skipped?: string[];
  problems?: Problem[];
  /** Files whose change was undone because of `errors`, while the rest of the attempt was kept */
  dropped?: string[];
  errors?: Problem[];
}

export interface ChangedFile {
  path: string;
  before: string;
  after: string;
  by_ai: boolean;
}

/** Moves a whole solution to a newer .NET version. */
export interface UpgradeRun extends CommonRun {
  kind: "upgrade";
  target: number;
  step: { step: Step; attempt: number } | null;
  assessment: Assessment | null;
  outcome: "" | "upgraded" | "incomplete" | "baseline_failed";
  evidence: string;
  problems: Problem[];
  history: HistoryEntry[];
  review: Note[];
  remaining: Finding[];
  unstable: string[];
  /** Tests that failed on the old version already, so they are not compared */
  failing_before: string[];
  /** How far the run of the old version can be trusted */
  baseline_note: string;
  files: ChangedFile[];
}

export type Run = MigrationRun | UpgradeRun;

export interface Offer {
  name: string;
  kind: Run["kind"];
  path: string;
}

export interface FolderList {
  path: string;
  /** null at the top folder that the server allows */
  parent: string | null;
  is_project: boolean;
  folders: { name: string; path: string; is_project: boolean }[];
}

export interface EarlierRun extends Pick<Run, "id" | "kind" | "project" | "model" | "status" | "summary"> {
  /** null for a rewrite */
  target: number | null;
  /** ISO 8601 */
  started: string;
}

export interface Overview {
  projects: Offer[];
  targets: number[];
  recommended: number;
  model: string;
  sandbox: string;
  runs: EarlierRun[];
}

export interface ModelChoice {
  /** For new runs */
  current: string;
  /** From the command line */
  default: string;
  /** Local models in Ollama */
  installed: string[];
  /** Why there are no local models */
  problem: string;
}

async function request<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(
      `/api/${path}`,
      body === undefined
        ? { method }
        : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    );
  } catch {
    throw new Error("The server does not answer. Check that `modernizer serve` is still running.");
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(typeof problem?.detail === "string" ? problem.detail : `The server answered ${response.status}.`);
  }
  return response.json();
}

export const api = {
  overview: () => request<Overview>("overview"),
  run: (id: string) => request<Run>(`runs/${id}`),
  folders: (path: string) => request<FolderList>(`folders?path=${encodeURIComponent(path)}`),
  load: (path: string) => request<{ name: string }>("projects", { path }),
  remove: (name: string) => request<{ name: string }>(`projects/${encodeURIComponent(name)}`, undefined, "DELETE"),
  models: () => request<ModelChoice>("model"),
  chooseModel: (name: string) => request<{ name: string }>("model", { name }, "PUT"),
  start: (project: string, target: number) => request<{ id: string }>("runs", { project, target }),
  decide: (id: string, approved: boolean) => request<{ id: string }>(`runs/${id}/decision`, { approved }),
  write: (id: string, text: string, only_answer: boolean) =>
    request<{ id: string }>(`runs/${id}/messages`, { text, only_answer }),
  resume: (id: string) => request<{ id: string }>(`runs/${id}/continue`, {}),
};
