import { reactive } from "vue";

export const toast = reactive({ text: "", isError: false });
let timer = 0;

function show(text: string, isError: boolean): void {
  Object.assign(toast, { text, isError });
  clearTimeout(timer);
  timer = window.setTimeout(() => (toast.text = ""), isError ? 6000 : 3500);
}

export const showDone = (text: string) => show(text, false);

export function showError(error: unknown): void {
  show(error instanceof Error ? error.message : String(error), true);
  navigator.vibrate?.(200);
}
