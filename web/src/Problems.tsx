import type { Problem } from "./api";

export const Place = ({ file, line }: { file: string; line?: number }) =>
  file ? (
    <span className="file quiet">
      {file}
      {line ? `:${line}` : ""}
    </span>
  ) : null;

export function Problems({ items }: { items: Problem[] }) {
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
