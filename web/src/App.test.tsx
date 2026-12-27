import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { MigrationRun, Run, Unit, UpgradeRun } from "./api";
import { App } from "./App";

const unit = (values: Partial<Unit>): Unit => ({
  id: "A.cs",
  kind: "csharp",
  sources: ["A.cs"],
  target: "A.cs",
  depends_on: [],
  risks: [{ id: "x", description: "Implicit rounding", line: 7, file: "A.cs" }],
  status: "pending",
  step: null,
  evidence: "",
  level: "",
  legacy: "class Old { }",
  code: "",
  attempts: 0,
  history: [],
  ...values,
});

const run = (values: Partial<MigrationRun>): MigrationRun => ({
  id: "abc",
  kind: "migration",
  summary: "",
  project: "shop",
  model: "replay",
  sandbox: "docker",
  out: "/out/abc",
  status: "waiting",
  error: "",
  warning: "",
  units: [unit({})],
  metrics: {
    units: 1,
    passed: 0,
    passed_first_attempt: 0,
    passed_after_reflection: 0,
    input_tokens: 0,
    output_tokens: 0,
  },
  integration: null,
  ...values,
});

let server: Run;
const noModel = { current: "replay", default: "replay", installed: [], problem: "" };
const calls: [string, unknown][] = [];

beforeEach(() => {
  calls.length = 0;
  window.location.hash = "abc";
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    if (options?.body) calls.push([path, JSON.parse(options.body as string)]);
    return new Response(JSON.stringify(options?.body ? { id: "abc" } : server));
  });
});
afterEach(cleanup);

test("a plan shows its risks and sends the approval", async () => {
  server = run({});
  render(<App />);
  expect(await screen.findByText("Implicit rounding")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Approve and migrate" }));
  expect(calls).toEqual([["/api/runs/abc/decision", { approved: true }]]);
});

test("a compiled file is not presented as verified", async () => {
  server = run({
    status: "finished",
    units: [
      unit({ status: "passed", level: "compiled", evidence: "Compiles only", code: "class New { }" }),
      unit({ id: "B.cs", status: "escalated", level: "behavior", evidence: "Rejected", code: "class Bad { }" }),
    ],
  });
  render(<App />);
  const files = await screen.findByRole("navigation");
  expect(within(files).getByText("Compiles")).toBeTruthy();
  expect(within(files).queryByText("Verified")).toBeNull();
  await userEvent.click(within(files).getByText("B.cs"));
  expect(screen.getByText("Rejected version")).toBeTruthy();
});

test("a rejected attempt shows the failure, the lesson and the correction", async () => {
  const failed = {
    attempt: 1,
    level: "behavior",
    failure: "60.12 | 60.13",
    lesson: "Round to even.",
    code: "AwayFromZero",
  };
  server = run({
    status: "finished",
    units: [unit({ status: "passed", level: "behavior", code: "ToEven", attempts: 2, history: [failed] })],
  });
  render(<App />);
  expect(await screen.findByText("60.12 | 60.13")).toBeTruthy();
  expect(screen.getByText("Round to even.")).toBeTruthy();
  expect(screen.getByText(/- AwayFromZero/).className).toBe("removed");
  expect(screen.getByText(/\+ ToEven/).className).toBe("added");
});

test("a stopped run explains why and can continue", async () => {
  server = run({ status: "failed", error: "Start Docker, then try again." });
  render(<App />);
  expect(await screen.findByText("Start Docker, then try again.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Continue run" }));
  expect(calls[0]?.[0]).toBe("/api/runs/abc/continue");
});

test("a lost server gives advice", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError()));
  render(<App />);
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("modernizer serve"));
});

const upgrade = (values: Partial<UpgradeRun>): UpgradeRun => ({
  id: "abc",
  kind: "upgrade",
  project: "shop",
  model: "replay",
  sandbox: "docker",
  out: "/out/abc",
  status: "waiting",
  error: "",
  warning: "",
  summary: "",
  target: 10,
  step: null,
  assessment: {
    source: 6,
    target: 10,
    tests: [],
    programs: [],
    changes: [{ file: "App.csproj", text: "net6.0 becomes net10.0" }],
    manual: [],
    packages: {},
    findings: [{ id: "x", since: 9, description: "Casts saturate", file: "A.cs", line: 3 }],
    warning: "",
  },
  outcome: "",
  evidence: "",
  problems: [],
  history: [],
  review: [],
  remaining: [],
  unstable: [],
  failing_before: [],
  baseline_note: "",
  files: [{ path: "App.csproj", before: "net6.0\n", after: "net10.0\n", by_ai: false }],
  ...values,
});

test("an upgrade plan names the risks and warns when nothing is compared", async () => {
  server = upgrade({});
  render(<App />);
  expect(await screen.findByText(/1 place in your code can behave differently on .NET 10/)).toBeTruthy();
  expect(screen.getByText(/changed behavior goes unnoticed/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "App.csproj" }));
  expect(screen.getByText(/\+ net10.0/).className).toBe("added");
  await userEvent.click(screen.getByRole("button", { name: "Approve and upgrade" }));
  expect(calls).toEqual([["/api/runs/abc/decision", { approved: true }]]);
});

test("old versions have their real names, and equal findings are grouped", async () => {
  const finding = { id: "a", since: 1, description: "Delegates throw", file: "A.cs", line: 3 };
  const findings = [finding, { ...finding, line: 9 }, { ...finding, id: "b", since: 3, description: "More digits" }];
  const plan = upgrade({}).assessment!;
  server = upgrade({ assessment: { ...plan, source: 0, findings } });
  render(<App />);
  expect(await screen.findByText("shop: .NET Framework to .NET 10")).toBeTruthy();
  expect(screen.getAllByText(/Delegates throw \(in .NET, unlike .NET Framework\)/)).toHaveLength(1);
  expect(screen.getByText("A.cs:9")).toBeTruthy();
  expect(screen.getByText(/More digits \(since .NET Core 3.0\)/)).toBeTruthy();
});

test("other results in edge cases are not shown as a clean success", async () => {
  const problem = { kind: "edge" as const, message: "T(0) before: -5 | now: -1", file: "A.cs", line: 3, code: "" };
  const evidence = "It builds. But 1 changed method gave other results in edge cases.";
  server = upgrade({ status: "finished", outcome: "upgraded", evidence, problems: [problem] });
  render(<App />);
  expect((await screen.findByText(evidence)).closest(".result")!.className).toBe("result");
  expect(screen.getByText(/T\(0\) before: -5/)).toBeTruthy();
});

test("attempts show whether they were kept, undone or rejected", async () => {
  const problem = { kind: "behavior" as const, message: "before: a | now: b", file: "", line: 0, code: "" };
  const error = { kind: "error" as const, message: "; expected", file: "B.cs", line: 3, code: "CS1002" };
  server = upgrade({
    status: "finished",
    outcome: "incomplete",
    evidence: "It builds, but it behaves differently.",
    baseline_note: "The old version ran on Mono.",
    failing_before: ["Shop.Tests.Mail"],
    problems: [problem],
    history: [
      { attempt: 1, event: "proposed", explanation: "First", edited: ["A.cs"], reasons: [] },
      { attempt: 1, event: "undone", problems: [problem] },
      { attempt: 2, event: "rejected", explanation: "Second", edited: [], reasons: ["A.cs: This is a test"] },
      { attempt: 3, event: "proposed", explanation: "Third", edited: ["A.cs"], reasons: [] },
      { attempt: 3, event: "kept", problems: [problem] },
      { attempt: 4, event: "proposed", explanation: "Fourth", edited: ["A.cs"], reasons: [] },
      { attempt: 4, event: "undone", problems: [error] },
      { attempt: 5, event: "proposed", explanation: "Fifth", edited: ["A.cs", "B.cs"], reasons: [], skipped: ["C.cs: There is no such file"] },
      { attempt: 5, event: "kept", problems: [problem], dropped: ["B.cs"], errors: [error] },
    ],
  });
  render(<App />);
  expect(await screen.findByText(/Undone, because it did not improve/)).toBeTruthy();
  expect(screen.getByText(/Rejected before it was tried. A.cs: This is a test/)).toBeTruthy();
  expect(screen.getByText("Kept, with 1 problem left.")).toBeTruthy();
  expect(screen.getByText("Undone, because it did not build.")).toBeTruthy();
  expect(screen.getByText("Kept without the change in B.cs, which did not build, with 1 problem left.")).toBeTruthy();
  expect(screen.getByText("Show the build errors")).toBeTruthy();
  expect(screen.getByText("Not used: C.cs: There is no such file.")).toBeTruthy();
  expect(screen.getByText("The old version ran on Mono.")).toBeTruthy();
  expect(screen.getByText("Failed before the upgrade, so not compared: Shop.Tests.Mail.")).toBeTruthy();
  expect(screen.getByText(/To finish it by hand/)).toBeTruthy();
  expect(screen.getByText("It builds, but it behaves differently.").closest(".result-bad")).toBeTruthy();
});

test("a person can write to the AI, and sees its answer between the attempts", async () => {
  const attempt = { attempt: 5, event: "proposed" as const, explanation: "Dates again", edited: [], reasons: [] };
  server = upgrade({
    status: "finished",
    model: "ollama:devstral:24b",
    outcome: "incomplete",
    history: [
      attempt,
      { attempt: 5, event: "undone", problems: [] },
      { attempt: 5, event: "asked", message: "Why dates?" },
      { attempt: 5, event: "answered", explanation: "I mixed up two problems." },
    ],
  });
  render(<App />);
  expect((await screen.findByText("Why dates?")).closest("section")!.textContent).toContain("You");
  expect(screen.getByText("I mixed up two problems.")).toBeTruthy();
  expect(screen.getAllByText("Attempt 5")).toHaveLength(1);

  await userEvent.click(screen.getByRole("button", { name: "App.csproj" }));
  await userEvent.click(screen.getByRole("button", { name: "Write to the AI to change something" }));
  const input = screen.getByLabelText<HTMLTextAreaElement>("Write to the AI");
  expect(document.activeElement).toBe(input);
  await userEvent.type(input, "Fix the numbers{Enter}");
  expect(calls).toEqual([["/api/runs/abc/messages", { text: "Fix the numbers", only_answer: false }]]);
  await waitFor(() => expect(input.value).toBe(""));
  await userEvent.type(input, "Why?");
  await userEvent.click(screen.getByRole("button", { name: "Only ask a question" }));
  expect(calls[1]).toEqual(["/api/runs/abc/messages", { text: "Why?", only_answer: true }]);
});

test("a message can be about the file that is open", async () => {
  server = upgrade({ status: "finished", model: "ollama:devstral:24b", outcome: "incomplete" });
  render(<App />);
  const open = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "App.csproj" }));
    await userEvent.click(screen.getByRole("button", { name: "Write to the AI about this file" }));
    return screen.getByLabelText<HTMLTextAreaElement>("Write to the AI");
  };
  const input = await open();
  expect(input.value).toBe("App.csproj: ");
  await userEvent.type(input, "why?");
  expect((await open()).value).toBe("App.csproj: why?");
});

test("a message that is refused stays in the field", async () => {
  server = upgrade({ status: "finished", model: "ollama:devstral:24b", outcome: "incomplete" });
  vi.stubGlobal("fetch", async (_: string, options?: RequestInit) =>
    options?.body
      ? new Response(JSON.stringify({ detail: "Another run is active." }), { status: 409 })
      : new Response(JSON.stringify(server)),
  );
  render(<App />);
  const input = await screen.findByLabelText<HTMLTextAreaElement>("Write to the AI");
  await userEvent.type(input, "Try again{Enter}");
  expect((await screen.findByRole("alert")).textContent).toBe("Another run is active.");
  expect(input.value).toBe("Try again");
});

test("without an AI model there is nobody to write to", async () => {
  server = upgrade({ status: "finished", outcome: "incomplete" });
  render(<App />);
  expect(await screen.findByText(/did not use an AI model/)).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a folder is picked, loaded and removed again", async () => {
  window.location.hash = "";
  const shop = { name: "Shop", kind: "upgrade", path: "/code/Shop" };
  let projects: (typeof shop)[] = [];
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    requests.push(`${options.method} ${path} ${options.body ?? ""}`.trim());
    if (options.method === "POST") projects = [shop];
    if (options.method === "DELETE") projects = [];
    if (path.startsWith("/api/folders")) {
      const folders = [{ name: "Shop", path: "/code/Shop", is_project: true }];
      return new Response(JSON.stringify({ path: "/code", parent: null, is_project: false, folders }));
    }
    const overview = { projects, targets: [10], recommended: 10, model: "replay", sandbox: "docker", runs: [] };
    if (path === "/api/model") return new Response(JSON.stringify(noModel));
    return new Response(JSON.stringify(path === "/api/overview" ? overview : { name: "Shop" }));
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Browse folders" }));
  await userEvent.click(await screen.findByRole("button", { name: "Load Shop" }));
  expect(await screen.findByRole("button", { name: "Plan upgrade" })).toBeTruthy();
  expect(requests).toContain('POST /api/projects {"path":"/code/Shop"}');
  await userEvent.click(screen.getByRole("button", { name: "Remove Shop from the list" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Plan upgrade" })).toBeNull());
  expect(requests).toContain("DELETE /api/projects/Shop");
});

test("a folder that cannot be loaded says why and keeps the path", async () => {
  window.location.hash = "";
  vi.stubGlobal("fetch", async (path: string) => {
    if (path === "/api/projects") return new Response(JSON.stringify({ detail: "No solution." }), { status: 422 });
    const overview = { projects: [], targets: [10], recommended: 10, model: "replay", sandbox: "docker", runs: [] };
    return new Response(JSON.stringify(path === "/api/model" ? noModel : overview));
  });
  render(<App />);
  const input = await screen.findByLabelText<HTMLInputElement>(/Folder of the solution/);
  await userEvent.type(input, "/code/empty{Enter}");
  expect((await screen.findByRole("alert")).textContent).toBe("No solution.");
  expect(input.value).toBe("/code/empty");
});

test("earlier runs of one project can be told apart", async () => {
  window.location.hash = "";
  const earlier = { kind: "upgrade", project: "Shop", model: "none", status: "finished", summary: "" };
  const runs = [
    { ...earlier, id: "a", target: 10, started: "2026-12-24T10:00:00+00:00" },
    { ...earlier, id: "b", target: 8, started: "2026-12-23T10:00:00+00:00" },
  ];
  const overview = { projects: [], targets: [10], recommended: 10, model: "replay", sandbox: "docker", runs };
  vi.stubGlobal("fetch", async (path: string) => {
    return new Response(JSON.stringify(path === "/api/model" ? noModel : overview));
  });
  render(<App />);
  expect((await screen.findByRole("link", { name: "Shop to .NET 10" })).getAttribute("href")).toBe("#a");
  expect(screen.getByRole("link", { name: "Shop to .NET 8" })).toBeTruthy();
  expect(screen.getByText(/23 Dec 2026/)).toBeTruthy();
});

test("a local model is chosen, and a refusal keeps the old one", async () => {
  window.location.hash = "";
  let model = "replay";
  const installed = ["ollama:gone:1b", "ollama:qwen3:8b"];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (options.method === "PUT") {
      const { name } = JSON.parse(options.body as string);
      if (name === "ollama:gone:1b") return new Response(JSON.stringify({ detail: "Not there." }), { status: 422 });
      model = name;
    }
    if (path === "/api/model") {
      return new Response(JSON.stringify({ current: model, default: "replay", installed, problem: "" }));
    }
    const overview = { projects: [], targets: [10], recommended: 10, model, sandbox: "docker", runs: [] };
    return new Response(JSON.stringify(overview));
  });
  render(<App />);
  expect(await screen.findByText(/No AI model is connected/)).toBeTruthy();
  await screen.findByRole("option", { name: "qwen3:8b" });
  const select = screen.getByLabelText<HTMLSelectElement>(/Fix problems with/);
  await userEvent.selectOptions(select, "qwen3:8b");
  await waitFor(() => expect(screen.queryByText(/No AI model is connected/)).toBeNull());
  expect(select.value).toBe("ollama:qwen3:8b");
  await userEvent.selectOptions(select, "gone:1b");
  expect((await screen.findByRole("alert")).textContent).toBe("Not there.");
  expect(select.value).toBe("ollama:qwen3:8b");
});

test("without Ollama the chosen model stays visible with the reason", async () => {
  window.location.hash = "";
  const choice = { current: "ollama:qwen3:8b", default: "replay", installed: [], problem: "Ollama does not answer." };
  const overview = { projects: [], targets: [10], recommended: 10, model: choice.current, sandbox: "docker", runs: [] };
  vi.stubGlobal(
    "fetch",
    async (path: string) => new Response(JSON.stringify(path === "/api/model" ? choice : overview)),
  );
  render(<App />);
  expect(await screen.findByText("Ollama does not answer.")).toBeTruthy();
  expect(screen.getByLabelText<HTMLSelectElement>(/Fix problems with/).value).toBe("ollama:qwen3:8b");
});
