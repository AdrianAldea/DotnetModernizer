import type { Unit } from "./api";
import { Diff } from "./Diff";

function Code({ title, code, className }: { title: string; code: string; className: string }) {
  return (
    <figure className={className}>
      <figcaption>{title}</figcaption>
      <pre tabIndex={0}>
        {code
          .trimEnd()
          .split("\n")
          .map((line, index) => (
            <span className="line" key={index}>
              {line}
              {"\n"}
            </span>
          ))}
      </pre>
    </figure>
  );
}

export function UnitView({ unit }: { unit: Unit }) {
  return (
    <article>
      <h2 className="file">{unit.target}</h2>
      {unit.evidence && <p className="evidence">{unit.evidence}</p>}
      {unit.depends_on.length > 0 && <p className="quiet">Needs {unit.depends_on.join(", ")}</p>}

      {unit.risks.length > 0 && (
        <section>
          <h3>Risks in the legacy code</h3>
          <ul className="risks">
            {unit.risks.map((risk) => (
              <li key={`${risk.file}-${risk.id}`}>
                {risk.description}{" "}
                <span className="quiet">
                  {unit.sources.length > 1 && `${risk.file}, `}line {risk.line}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {unit.history.map((entry, index) => {
        const next = unit.history[index + 1]?.code ?? (unit.status === "passed" ? unit.code : undefined);
        return (
          <section className="attempt" key={entry.attempt}>
            <h3>Attempt {entry.attempt} was rejected</h3>
            <pre tabIndex={0}>{entry.failure}</pre>
            {entry.lesson && <p>{entry.lesson}</p>}
            {next !== undefined && (
              <details>
                <summary>Show what changed in attempt {entry.attempt + 1}</summary>
                <Diff before={entry.code} after={next} />
              </details>
            )}
          </section>
        );
      })}

      <div className={unit.code ? "compare" : ""}>
        <Code title="Legacy" code={unit.legacy} className="legacy" />
        {unit.code && (
          <Code
            title={unit.status === "escalated" ? "Rejected version" : "Migrated"}
            code={unit.code}
            className="migrated"
          />
        )}
      </div>
    </article>
  );
}
