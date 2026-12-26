"use client";

import type { ReactNode } from "react";
import { cn } from "@/components/ui/cn";

export interface MainWorkspaceProps {
  children: ReactNode;
  className?: string;
}

export function MainWorkspace({ children, className }: MainWorkspaceProps) {
  return (
    <main
      id="main-content"
      className={cn(
        "min-w-0 flex-1 overflow-y-auto bg-paper px-4 py-6 pb-24 sm:px-6 lg:px-8 lg:pb-8",
        className,
      )}
    >
      <div className="mx-auto w-full max-w-3xl">{children}</div>
    </main>
  );
}
