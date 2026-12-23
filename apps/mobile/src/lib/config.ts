import Constants from "expo-constants";

/**
 * Where the API lives. The app talks to the same Next.js proxy the browser uses (`<host>:3000/api`),
 * so only port 3000 has to be reachable.
 *
 * - EXPO_PUBLIC_API_URL wins when set (e.g. a deployed `https://studio.example.com/api`).
 * - In development we reuse the host Metro is served from, so a phone on the same Wi-Fi, an
 *   Android emulator and the iOS simulator all reach your computer without extra setup.
 */
function devHost(): string | undefined {
  const hostUri = Constants.expoConfig?.hostUri;
  return hostUri ? hostUri.split(":")[0] : undefined;
}

const fromEnv = process.env.EXPO_PUBLIC_API_URL;
const host = devHost();

export const API_URL = (fromEnv || (host ? `http://${host}:3000/api` : "http://localhost:3000/api")).replace(/\/+$/, "");
export const API_ORIGIN = API_URL.match(/^https?:\/\/[^/]+/)?.[0] ?? "";

/** Shows "Add 50 test credits" (the API only allows it outside production anyway). */
export const DEV_TOOLS = __DEV__ || process.env.EXPO_PUBLIC_DEV_TOOLS === "1";

const LOCAL = /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?/;

/**
 * File and upload URLs come back same-origin ("/api/v1/files/…") in proxy mode. A phone has no
 * "origin", so make them absolute against the API host. Absolute URLs that point at the server's own
 * localhost are rewritten too, since "localhost" on a phone is the phone.
 */
export function resolveUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  if (url.startsWith("/")) return `${API_ORIGIN}${url}`;
  if (LOCAL.test(url) && !LOCAL.test(API_ORIGIN)) return url.replace(LOCAL, API_ORIGIN);
  return url;
}
