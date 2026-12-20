/**
 * Minimal, safe Markdown renderer for our own legal documents: headings, paragraphs,
 * blockquotes and **bold**. Builds React elements (never injects HTML).
 */
import type { ReactNode } from "react";

function inline(text: string): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((part, i) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={i}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );
}

export function Markdown({ source }: { source: string }) {
  const blocks = source.split(/\n{2,}/);
  return (
    <div className="flex flex-col gap-3 leading-relaxed text-slate-800">
      {blocks.map((block, i) => {
        const lines = block.split("\n");
        const first = lines[0] ?? "";
        if (first.startsWith("## ")) {
          return (
            <div key={i}>
              <h2 className="mt-2 text-lg font-semibold text-slate-900">
                {inline(first.slice(3))}
              </h2>
              {lines.length > 1 && <p className="mt-1">{inline(lines.slice(1).join(" "))}</p>}
            </div>
          );
        }
        if (first.startsWith("> ")) {
          return (
            <blockquote key={i} className="border-l-4 border-amber-400 bg-amber-50 p-3">
              {inline(lines.map((l) => l.replace(/^> ?/, "")).join(" "))}
            </blockquote>
          );
        }
        return <p key={i}>{inline(lines.join(" "))}</p>;
      })}
    </div>
  );
}
