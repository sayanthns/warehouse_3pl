import { Capacitor } from "@capacitor/core";
import { Preferences } from "@capacitor/preferences";

export const isAndroidApp = () => Capacitor.isNativePlatform();

const SITE_KEY = "wms.site";
const TOKEN_KEY = "wms.token";

export interface Token {
  api_key: string;
  api_secret: string;
}

// Only the Android app stores these. In the browser the site is this page's own
// site, and the session cookie signs the user in.
let site = "";
let token: Token | null = null;

/** Run once before the app starts. */
export async function loadStoredSettings(): Promise<void> {
  if (!isAndroidApp()) return;
  site = (await Preferences.get({ key: SITE_KEY })).value ?? "";
  const stored = (await Preferences.get({ key: TOKEN_KEY })).value;
  token = stored ? JSON.parse(stored) : null;
}

export const getSite = () => site;
export const getToken = () => token;

export async function saveSite(address: string): Promise<void> {
  site = address;
  await Preferences.set({ key: SITE_KEY, value: address });
}

export async function saveToken(value: Token | null): Promise<void> {
  token = value;
  if (value) await Preferences.set({ key: TOKEN_KEY, value: JSON.stringify(value) });
  else await Preferences.remove({ key: TOKEN_KEY });
}

/** "wms.company.com/app" becomes "https://wms.company.com". */
export function getOrigin(typed: string): string {
  const text = typed.trim();
  let url: URL;
  try {
    url = new URL(/^https?:\/\//i.test(text) ? text : `https://${text}`);
  } catch {
    throw new Error("This is not a valid address");
  }
  // For tests over a USB cable. Release builds of the app block it.
  if (url.origin === `http://localhost:${url.port}`) return url.origin;
  if (url.protocol !== "https:") throw new Error("The address must start with https");
  if (!url.hostname.includes(".")) throw new Error("Enter the full address, for example wms.company.com");
  return url.origin;
}
