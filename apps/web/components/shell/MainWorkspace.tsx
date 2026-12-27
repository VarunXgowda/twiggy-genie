"use client";

import type { ReactNode } from "react";
import { cn } from "@/components/ui/cn";

export interface MainWorkspaceProps {
  children: ReactNode;
  wide?: boolean;
  hasFloatingCartBar?: boolean;
  className?: string;
}

export function MainWorkspace({
  children,
  wide = false,
  hasFloatingCartBar = false,
  className,
}: MainWorkspaceProps) {
  return (
    <main
      id="main-content"
      className={cn(
        "min-w-0 flex-1 overflow-y-auto bg-paper px-4 py-5 sm:px-6 lg:px-8 lg:py-6 lg:pb-8",
        hasFloatingCartBar ? "pb-36" : "pb-24",
        className,
      )}
    >
      <div className={cn("mx-auto w-full", wide ? "max-w-5xl" : "max-w-3xl")}>
        {children}
      </div>
    </main>
  );
}
