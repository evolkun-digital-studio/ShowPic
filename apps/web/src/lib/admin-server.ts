import { NextResponse, type NextRequest } from "next/server";
import type { AdminMe } from "./admin-access";

export const ADMIN_COOKIE = "showpic_admin_session";

export const adminBackendUrl = (path: string) =>
  `${process.env.API_INTERNAL_URL || "http://localhost:8000"}/v1/admin${path}`;

/** Who is asking, for login history and limits. The API only believes the address behind TRUSTED_PROXY_HOPS proxies. */
export function visitor(headers: Headers): Record<string, string> {
  const found: Record<string, string> = {};
  for (const name of ["user-agent", "x-forwarded-for"]) {
    const value = headers.get(name);
    if (value) found[name] = value;
  }
  return found;
}

export async function adminIdentity(token: string, headers = new Headers()): Promise<AdminMe | null> {
  try {
    const response = await fetch(adminBackendUrl("/auth/me"), {
      headers: { ...visitor(headers), Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    return response.ok ? response.json() : null;
  } catch {
    return null;
  }
}

/** The admin cookie is SameSite=strict; this also refuses changes whose Origin is another site. */
export function crossSite(request: NextRequest): NextResponse | null {
  const origin = request.headers.get("origin");
  if (request.method === "GET" || !origin) return null;
  const forwardedHost = request.headers.get("x-forwarded-host")?.split(",")[0]?.trim();
  const host = forwardedHost || request.headers.get("host");
  const forwardedProto = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim();
  const protocol = forwardedProto || request.nextUrl.protocol.replace(":", "");
  const allowed = new Set([request.nextUrl.origin]);
  if (host) {
    try { allowed.add(new URL(`${protocol}://${host}`).origin); } catch { /* Ignore malformed proxy headers. */ }
  }
  let from = "";
  try { from = new URL(origin).origin; } catch { /* refused below */ }
  if (from && (allowed.has(from) || request.headers.get("sec-fetch-site") === "same-origin")) return null;
  return NextResponse.json({ error: { message: "Invalid request origin" } }, { status: 403 });
}
