import type { ReactNode } from "react";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { CartProvider } from "@/components/cart/CartContext";
import { OrderPreviewProvider } from "@/components/preview/PreviewContext";
import { AppShell } from "@/components/shell/AppShell";

export default function AuthenticatedAppLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <ProtectedRoute>
      <CartProvider>
        <OrderPreviewProvider>
          <AppShell>{children}</AppShell>
        </OrderPreviewProvider>
      </CartProvider>
    </ProtectedRoute>
  );
}
