import { cn } from "./cn";

export function SkeletonBlock({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn("animate-pulse rounded-lg bg-surface-subtle", className)}
    />
  );
}

export function RestaurantCardSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div
      role="status"
      aria-label="Loading restaurants"
      className="grid gap-4 sm:grid-cols-2"
    >
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="overflow-hidden rounded-[14px] border border-border bg-surface"
        >
          <SkeletonBlock className="h-36 w-full rounded-none" />
          <div className="space-y-2.5 p-4">
            <SkeletonBlock className="h-4 w-2/3" />
            <SkeletonBlock className="h-3 w-1/2" />
            <div className="flex gap-2 pt-2">
              <SkeletonBlock className="h-6 w-16 rounded-full" />
              <SkeletonBlock className="h-6 w-20 rounded-full" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export function MenuDishSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div role="status" aria-label="Loading menu" className="grid gap-3">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="flex items-center justify-between gap-4 rounded-[14px] border border-border bg-surface p-4"
        >
          <div className="flex-1 space-y-2">
            <SkeletonBlock className="h-3.5 w-16" />
            <SkeletonBlock className="h-4 w-2/3" />
            <SkeletonBlock className="h-3 w-1/3" />
          </div>
          <SkeletonBlock className="h-20 w-20 shrink-0 rounded-[12px]" />
        </div>
      ))}
    </div>
  );
}

export function OrderRowSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div role="status" aria-label="Loading orders" className="space-y-3">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-[14px] border border-border bg-surface p-4"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="space-y-2">
              <SkeletonBlock className="h-4 w-40" />
              <SkeletonBlock className="h-3 w-56" />
            </div>
            <SkeletonBlock className="h-6 w-24 rounded-full" />
          </div>
          <div className="mt-4 flex justify-between">
            <SkeletonBlock className="h-3 w-28" />
            <SkeletonBlock className="h-4 w-16" />
          </div>
        </div>
      ))}
    </div>
  );
}
