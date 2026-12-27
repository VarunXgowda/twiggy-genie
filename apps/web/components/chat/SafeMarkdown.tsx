import { Fragment } from "react";
import { parseSafeMarkdown, type InlineToken } from "@/lib/safe-markdown";

export interface SafeMarkdownProps {
  text: string;
}

function renderInlineTokens(tokens: InlineToken[], keyPrefix: string) {
  return tokens.map((token, idx) => {
    const key = `${keyPrefix}-${idx}`;
    switch (token.type) {
      case "strong":
        return (
          <strong key={key} className="font-semibold text-ink">
            {token.value}
          </strong>
        );
      case "em":
        return (
          <em key={key} className="italic">
            {token.value}
          </em>
        );
      case "code":
        return (
          <code
            key={key}
            className="rounded bg-surface-subtle px-1 py-0.5 font-mono text-[0.9em] text-ink"
          >
            {token.value}
          </code>
        );
      default:
        return <Fragment key={key}>{token.value}</Fragment>;
    }
  });
}

export function SafeMarkdown({ text }: SafeMarkdownProps) {
  const blocks = parseSafeMarkdown(text);

  if (blocks.length === 0) {
    return null;
  }

  return (
    <div className="space-y-2 break-words leading-relaxed">
      {blocks.map((block, blockIdx) => {
        const key = `md-${blockIdx}`;
        if (block.type === "ul") {
          return (
            <ul key={key} className="list-disc space-y-1 pl-5">
              {block.items.map((tokens, itemIdx) => (
                <li key={`${key}-li-${itemIdx}`}>
                  {renderInlineTokens(tokens, `${key}-li-${itemIdx}`)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.type === "ol") {
          return (
            <ol key={key} className="list-decimal space-y-1 pl-5">
              {block.items.map((tokens, itemIdx) => (
                <li key={`${key}-li-${itemIdx}`}>
                  {renderInlineTokens(tokens, `${key}-li-${itemIdx}`)}
                </li>
              ))}
            </ol>
          );
        }
        return (
          <p key={key}>
            {block.lines.map((lineTokens, lineIdx) => (
              <Fragment key={`${key}-line-${lineIdx}`}>
                {lineIdx > 0 ? <br /> : null}
                {renderInlineTokens(lineTokens, `${key}-line-${lineIdx}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
