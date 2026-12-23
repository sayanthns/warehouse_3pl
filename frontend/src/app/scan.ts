import { BarcodeScanner } from "@capacitor-mlkit/barcode-scanning";
import { onBeforeUnmount, onMounted } from "vue";
import { isAndroidApp } from "./platform";
import { showDone, showError } from "./toast";

/** Read one code with the phone camera. Returns null when the user closes the camera. */
export async function scanWithCamera(): Promise<string | null> {
  try {
    if (!(await BarcodeScanner.isGoogleBarcodeScannerModuleAvailable()).available) {
      await BarcodeScanner.installGoogleBarcodeScannerModule();
      showDone("The phone is preparing its scanner. Try again in a minute.");
      return null;
    }
    const { barcodes } = await BarcodeScanner.scan();
    return barcodes[0]?.rawValue?.trim() || null;
  } catch (error) {
    if (!String(error).includes("canceled")) showError("The camera scanner is not available on this phone");
    return null;
  }
}

export const hasCamera = isAndroidApp;

const MAX_GAP = 100;
const MIN_LENGTH = 3;

/** Collects the keys of a handheld scanner, which types much faster than a person. */
export function createScanReader(onScan: (code: string) => void) {
  let text = "";
  let lastKeyAt = 0;
  return (key: string, at: number): boolean => {
    if (at - lastKeyAt > MAX_GAP) text = "";
    lastKeyAt = at;
    if (key === "Enter" || key === "Tab") {
      const code = text.trim();
      text = "";
      if (code.length < MIN_LENGTH) return false;
      onScan(code);
      return true;
    }
    if (key.length === 1) text += key;
    return false;
  };
}

/** Handheld scanners work anywhere on the screen, except while a field has the focus. */
export function useHandheldScanner(onScan: (code: string) => void): void {
  const read = createScanReader(onScan);
  const onKey = (event: KeyboardEvent) => {
    if ((event.target as HTMLElement).closest("input, textarea, select, dialog")) return;
    if (read(event.key, event.timeStamp)) event.preventDefault();
  };
  // Before the focused button sees the Enter that ends a scan
  onMounted(() => window.addEventListener("keydown", onKey, true));
  onBeforeUnmount(() => window.removeEventListener("keydown", onKey, true));
}

export function hasCode(target: { codes: string[] } | undefined, code: string): boolean {
  const wanted = code.trim().toLowerCase();
  return !!target?.codes.some((known) => known?.toLowerCase() === wanted);
}
