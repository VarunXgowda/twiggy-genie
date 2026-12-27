import { cn } from "./cn";

export type VegMarkType = "veg" | "egg" | "nonveg";

export interface VegMarkProps {
  type?: VegMarkType;
  showLabel?: boolean;
  className?: string;
}

/**
 * Standard Indian FSSAI-style square dietary indicator mark.
 * Always pairs distinct color/shape with accessible text label.
 */
export function VegMark({ type, showLabel = false, className }: VegMarkProps) {
  if (!type) return null;

  const meta =
    type === "veg"
      ? { label: "Veg", border: "border-success", fill: "bg-success", text: "text-success" }
      : type === "egg"
        ? { label: "Egg", border: "border-warning", fill: "bg-warning", text: "text-warning" }
        : { label: "Non-veg", border: "border-danger", fill: "bg-danger", text: "text-danger" };

  return (
    <span
      className={cn("inline-flex items-center gap-1.5", className)}
      aria-label={meta.label}
      title={meta.label}
    >
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px] border-[1.5px] bg-surface",
          meta.border,
        )}
      >
        {type === "nonveg" ? (
          <span
            className={cn(
              "h-0 w-0 border-x-[3.5px] border-b-[6px] border-x-transparent border-b-danger",
            )}
          />
        ) : (
          <span className={cn("h-1.5 w-1.5 rounded-full", meta.fill)} />
        )}
      </span>
      {showLabel ? (
        <span className={cn("text-xs font-medium", meta.text)}>{meta.label}</span>
      ) : null}
    </span>
  );
}
