import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AuthProvider } from "@/components/auth/AuthContext";
import "./globals.css";

// Required so Next.js 15 attaches per-request CSP nonces from middleware.ts
// to all framework and hydration scripts instead of serving static HTML.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Twiggy Genie",
  description:
    "Indian food delivery screened for your diet, allergens, and budget with explicit order confirmation.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen overflow-x-hidden bg-paper font-sans text-ink antialiased">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
