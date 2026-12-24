import { diffLines } from "diff";

/** The changed lines of a file, with two lines around each change to find the place. */
export function Diff({ before, after }: { before: string; after: string }) {
  const parts = diffLines(before, after);
  return (
    <pre className="diff" tabIndex={0}>
      {parts.flatMap((part, index) => {
        const lines = part.value.replace(/\n$/, "").split("\n");
        const mark = part.added ? "+" : part.removed ? "-" : " ";
        return shorten(lines, mark === " ", index === 0, index === parts.length - 1).map((line, row) => (
          <span key={`${index}-${row}`} className={mark === "+" ? "added" : mark === "-" ? "removed" : ""}>
            {`${mark} ${line}\n`}
          </span>
        ));
      })}
    </pre>
  );
}

function shorten(lines: string[], isContext: boolean, isFirst: boolean, isLast: boolean): string[] {
  if (!isContext) return lines;
  if (isFirst) return lines.length > 3 ? ["…", ...lines.slice(-2)] : lines;
  if (isLast) return lines.length > 3 ? [...lines.slice(0, 2), "…"] : lines;
  return lines.length > 5 ? [...lines.slice(0, 2), "…", ...lines.slice(-2)] : lines;
}
