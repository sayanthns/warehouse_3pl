import { ClipboardCheck, Package, PackageOpen, Truck, Warehouse } from "lucide-vue-next";
import type { Component } from "vue";
import { hasCode } from "./scan";
import type { Kind, Row } from "./types";

/** The five steps of the floor, in the order goods pass through them. */
export const steps: Record<Kind, { label: string; icon: Component }> = {
  receive: { label: "Receive", icon: PackageOpen },
  putaway: { label: "Put away", icon: Warehouse },
  pick: { label: "Pick", icon: ClipboardCheck },
  pack: { label: "Pack", icon: Package },
  ship: { label: "Ship", icon: Truck },
};
export const kinds = Object.keys(steps) as Kind[];

/** The job a scanned code stands for. The same item can wait in two tasks: prefer the user's own, then a free one. */
export function findRow<T extends Row>(rows: T[], code: string, user?: string): T | undefined {
  const wanted = code.toLowerCase();
  const found = rows.filter(
    (row) =>
      hasCode(row.item, code) ||
      [row.name, row.client_order, row.receiving_ref, row.supplier_ref].some((name) => name?.toLowerCase() === wanted),
  );
  return found.find((row) => user && row.assigned_to === user) ?? found.find((row) => !row.assigned_to) ?? found[0];
}
