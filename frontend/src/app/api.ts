import { getSite, getToken, isAndroidApp } from "./platform";

const METHOD_PREFIX = "/api/method/warehouse_3pl.api.mobile.";
const TIMEOUT = 30_000;

/** The server answered and refused. The message is for the user. */
export class ServerError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

/** No answer came. The work may or may not be done, and it is safe to send again. */
export class ConnectionError extends Error {
  constructor() {
    super("No connection to the server. Check the Wi-Fi and try again.");
  }
}

let onSignedOut = () => {};
export function whenSignedOut(handler: () => void): void {
  onSignedOut = handler;
}

type Args = Record<string, unknown>;

export const get = <T>(method: string, args: Args = {}) => request<T>("GET", method, args);
export const post = <T>(method: string, args: Args = {}) => request<T>("POST", method, args);

async function request<T>(type: "GET" | "POST", method: string, args: Args): Promise<T> {
  let url = getSite() + METHOD_PREFIX + method;
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: string | undefined;
  if (type === "GET") {
    const query = new URLSearchParams(args as Record<string, string>).toString();
    if (query) url += `?${query}`;
  } else {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(args);
  }
  const token = getToken();
  if (token) headers.Authorization = `token ${token.api_key}:${token.api_secret}`;
  else if (window.csrf_token) headers["X-Frappe-CSRF-Token"] = window.csrf_token;

  let response: Response;
  let answer: any;
  try {
    response = await fetch(url, {
      method: type,
      headers,
      body,
      credentials: isAndroidApp() ? "omit" : "same-origin",
      signal: AbortSignal.timeout(TIMEOUT),
    });
    answer = await response.json().catch(() => null);
  } catch {
    throw new ConnectionError();
  }
  if (response.ok && answer) return answer.message as T;

  if (answer?.exc_type === "CSRFTokenError") {
    // Signed in again in another tab. The page needs the new token.
    location.reload();
    throw new ServerError("Your session changed. Try again.", response.status);
  }
  const signedOut = response.status === 401 || answer?.session_expired;
  if (signedOut && method !== "login") {
    onSignedOut();
    throw new ServerError("Sign in again", 401);
  }
  if (response.status >= 502) throw new ConnectionError();
  throw new ServerError(getErrorText(answer), response.status);
}

export function getErrorText(answer: any): string {
  try {
    const messages: string[] = JSON.parse(answer._server_messages);
    const { message } = JSON.parse(messages[messages.length - 1]);
    const text = new DOMParser().parseFromString(message, "text/html").body.textContent?.trim();
    if (text) return text;
  } catch {
    // No message for the user in this answer
  }
  if (answer?.exc_type === "AuthenticationError") return "Wrong user name or password";
  return "The server could not do this. Try again, or tell your supervisor.";
}
