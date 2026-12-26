"use client";

import { Drawer } from "@/components/ui/Drawer";
import { CartPanel } from "./CartPanel";

export interface CartDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function CartDrawer({ open, onClose }: CartDrawerProps) {
  return (
    <Drawer open={open} onClose={onClose} title="Your Cart" side="right">
      <CartPanel onNavigate={onClose} />
    </Drawer>
  );
}
