import { cn } from "@/components/ui/cn";
import { AlertCircleIcon, CheckCircleIcon } from "@/components/ui/Icons";
import {
  getOrderStepIndex,
  ORDER_LIFECYCLE_STEPS,
  type OrderHistoryEvent,
} from "@/lib/order-tracking";

const STEP_SHORT_LABELS: Record<string, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "On the way",
  DELIVERED: "Delivered",
};

export interface OrderStepperProps {
  status: string;
  history: readonly OrderHistoryEvent[];
  className?: string;
}

/**
 * Editorial 5-stage lifecycle stepper.
 * Strict correctness: never marks a future status as completed, and explicitly
 * renders `CANCELLED` separately when an order is cancelled.
 */
export function OrderStepper({ status, history, className }: OrderStepperProps) {
  const isCancelled = status === "CANCELLED";
  const currentIdx = getOrderStepIndex(status);
  const timeByStatus = new Map<string, string>();
  for (const ev of history) {
    if (ev.status && ev.at && !timeByStatus.has(ev.status)) {
      timeByStatus.set(ev.status, new Date(ev.at).toLocaleTimeString());
    }
  }

  if (isCancelled) {
    const cancelTime = timeByStatus.get("CANCELLED");
    return (
      <div
        role="status"
        className={cn(
          "flex items-center justify-between gap-3 rounded-[12px] border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger",
          className,
        )}
      >
        <div className="flex items-center gap-2.5">
          <AlertCircleIcon size={18} className="shrink-0" />
          <div>
            <p className="font-semibold">Order cancelled</p>
            <p className="text-xs text-danger/85">
              This order was stopped before preparation completed.
            </p>
          </div>
        </div>
        {cancelTime ? (
          <span className="shrink-0 text-xs font-medium tabular-nums">
            {cancelTime}
          </span>
        ) : null}
      </div>
    );
  }

  return (
    <ol
      aria-label="Order lifecycle progress"
      className={cn("grid gap-2 sm:grid-cols-5 sm:gap-1", className)}
    >
      {ORDER_LIFECYCLE_STEPS.map((step, idx) => {
        const isReached = currentIdx >= 0 && idx <= currentIdx && timeByStatus.has(step)
          ? true
          : currentIdx >= 0 && idx <= currentIdx;
        const isCurrent = currentIdx === idx;
        const timestamp = timeByStatus.get(step);
        return (
          <li
            key={step}
            aria-current={isCurrent ? "step" : undefined}
            className="flex items-center gap-3 sm:flex-col sm:items-center sm:gap-1.5 sm:text-center"
          >
            <div className="flex w-auto items-center sm:w-full">
              <div
                className={cn(
                  "hidden h-0.5 flex-1 sm:block",
                  idx === 0 ? "invisible" : isReached ? "bg-success" : "bg-border",
                )}
              />
              <span
                className={cn(
                  "flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 text-xs font-semibold transition-colors",
                  isReached
                    ? step === "DELIVERED"
                      ? "border-success bg-success text-white"
                      : isCurrent
                        ? "border-accent bg-accent text-white"
                        : "border-success bg-success-soft text-success"
                    : "border-border-strong bg-surface text-ink-subtle",
                )}
              >
                {isReached && (!isCurrent || step === "DELIVERED") ? (
                  <CheckCircleIcon size={14} />
                ) : (
                  idx + 1
                )}
              </span>
              <div
                className={cn(
                  "hidden h-0.5 flex-1 sm:block",
                  idx === ORDER_LIFECYCLE_STEPS.length - 1
                    ? "invisible"
                    : currentIdx > idx
                      ? "bg-success"
                      : "bg-border",
                )}
              />
            </div>

            <div className="min-w-0">
              <p
                className={cn(
                  "text-xs font-semibold",
                  isCurrent
                    ? "text-accent"
                    : isReached
                      ? "text-ink"
                      : "text-ink-subtle",
                )}
              >
                {STEP_SHORT_LABELS[step] ?? step}
              </p>
              {timestamp ? (
                <p className="text-[11px] tabular-nums text-ink-subtle">
                  {timestamp}
                </p>
              ) : (
                <p className="text-[11px] text-ink-subtle">Pending</p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
