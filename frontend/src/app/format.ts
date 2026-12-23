export const formatQty = (qty: number | undefined) =>
  (qty ?? 0).toLocaleString("en", { maximumFractionDigits: 3 });

export function formatDate(date: string | undefined, today = new Date()): string {
  if (!date) return "";
  const [year, month, day] = date.split("-").map(Number);
  const days = Math.round((Date.UTC(year, month - 1, day) - Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())) / 864e5);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  const options = { day: "numeric", month: "short", timeZone: "UTC" } as const;
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString("en-GB", options);
}

export const isLate = (date: string | undefined, today = new Date()) =>
  !!date && date < `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

export const count = (amount: number, word: string) => `${formatQty(amount)} ${word}${amount === 1 ? "" : "s"}`;

/** "VAS-Shrink Wrap" is the name on the Rate Card. Staff see "Shrink Wrap". */
export const formatService = (name: string) => name.replace(/^VAS-/, "");
