"use client";

import { useEffect, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ColdStartNotice } from "@/components/ui/ColdStartNotice";
import { LoadingState } from "@/components/ui/LoadingState";
import { useAuth } from "./AuthContext";

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "unauthenticated") {
      const nextParam =
        pathname && pathname.startsWith("/") && !pathname.startsWith("//")
          ? `?next=${encodeURIComponent(pathname)}`
          : "";
      router.replace(`/login${nextParam}`);
    }
  }, [status, router, pathname]);

  if (status === "loading") {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-paper px-4">
        <LoadingState label="Restoring your session…" />
        <ColdStartNotice active />
      </div>
    );
  }

  if (status === "unauthenticated") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-paper">
        <LoadingState label="Redirecting to sign in…" />
      </div>
    );
  }

  return <>{children}</>;
}
