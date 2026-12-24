import { useState } from "react";
import type { Overview } from "./api";
import { LoadProject } from "./LoadProject";
import { ModelPicker } from "./ModelPicker";
import { RUN_STATUS } from "./RunPage";

interface Props {
  overview: Overview;
  onStart: (project: string, target: number) => void;
  onChanged: () => void;
  onRemove: (project: string) => void;
}

export function StartView({ overview, onStart, onChanged, onRemove }: Props) {
  const [target, setTarget] = useState(overview.recommended);
  return (
    <main className="start">
      <h1>Move .NET code forward</h1>
      <p className="lead">
        You get a plan first. Your code does not run until you approve it, and your original files are never changed.
      </p>
      <ul className="projects">
        {overview.projects.map(({ name, kind, path }) => (
          <li key={name}>
            <span className="project">
              <span className="file">{name}</span>
              <span className="file quiet">{path}</span>
              <button className="link" aria-label={`Remove ${name} from the list`} onClick={() => onRemove(name)}>
                Remove from list
              </button>
            </span>
            {kind === "upgrade" ? (
              <span className="choice">
                <label>
                  Upgrade to{" "}
                  <select value={target} onChange={(event) => setTarget(Number(event.target.value))}>
                    {overview.targets.map((version) => (
                      <option key={version} value={version}>
                        .NET {version}
                        {version === overview.recommended ? " (long-term support)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                <button className="primary" onClick={() => onStart(name, target)}>
                  Plan upgrade
                </button>
              </span>
            ) : (
              <button className="primary" onClick={() => onStart(name, target)}>
                Plan migration
              </button>
            )}
          </li>
        ))}
      </ul>
      <LoadProject onLoaded={onChanged} />
      <ModelPicker onChosen={onChanged} />
      {overview.model === "replay" && (
        <p className="notice">
          No AI model is connected. The sample projects use recorded answers. For other solutions, problems are reported
          but not fixed.
        </p>
      )}

      {overview.runs.length > 0 && (
        <section>
          <h2>Earlier runs</h2>
          <ul className="runs">
            {overview.runs.map((run) => (
              <li key={run.id}>
                <span className="project">
                  <a href={`#${run.id}`}>
                    {run.project}
                    {run.target !== null && ` to .NET ${run.target}`}
                  </a>
                  <time className="quiet" dateTime={run.started}>
                    {new Date(run.started).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}
                  </time>
                </span>
                <span>{RUN_STATUS[run.status]}</span>
                <span className="quiet">{run.summary}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
