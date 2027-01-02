import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_COOKIE, adminBackendUrl, crossSite, visitor } from "@/lib/admin-server";

const noStore = { "Cache-Control": "no-store" };
/** What the admin login and the account page may ask. `signedIn` steps send the session along. */
const STEPS: Record<string, { path: string; signedIn?: true }> = {
  login: { path: "/auth/login" },
  verify: { path: "/auth/2fa/verify" },
  enroll: { path: "/auth/2fa/enroll" },
  confirm: { path: "/auth/2fa/enroll/confirm" },
  invitation: { path: "/auth/invitations/accept" },
  "step-up": { path: "/auth/step-up", signedIn: true },
  sessions: { path: "/auth/sessions", signedIn: true },
  "end-others": { path: "/auth/sessions/revoke-others", signedIn: true },
  "recovery-codes": { path: "/auth/recovery-codes", signedIn: true },
  device: { path: "/auth/device", signedIn: true },
  "device-confirm": { path: "/auth/device/confirm", signedIn: true },
};

/** The access token goes into an HttpOnly cookie here and never reaches the page. */
async function forward(request: NextRequest, context: { params: Promise<{ step: string }> }) {
  const refused = crossSite(request);
  if (refused) return refused;
  const name = (await context.params).step;
  const step = Object.hasOwn(STEPS, name) ? STEPS[name] : undefined;
  if (!step || (request.method === "GET") !== (name === "sessions")) return NextResponse.json({ error: { message: "Not found" } }, { status: 404, headers: noStore });
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  const headers: Record<string, string> = { ...visitor(request.headers), "Content-Type": "application/json" };
  if (step.signedIn) headers.Authorization = `Bearer ${token ?? ""}`;
  let upstream: Response;
  try {
    upstream = await fetch(adminBackendUrl(step.path), {
      method: request.method, headers, body: request.method === "GET" ? undefined : await request.text(), cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: { message: "Sign in is unavailable. Please try again." } }, { status: 503, headers: noStore });
  }
  const answer = await upstream.json().catch(() => null);
  if (!upstream.ok || !answer) {
    return NextResponse.json({ error: answer?.error ?? { message: "Something went wrong. Please try again." } }, { status: upstream.ok ? 502 : upstream.status, headers: noStore });
  }
  const { access_token: session, expires_at: ends, token_type: _type, ...rest } = answer;
  void _type;
  const response = NextResponse.json(Array.isArray(answer) ? answer : { ...rest, signed_in: !!session }, { headers: noStore });
  if (session) {
    response.cookies.set(ADMIN_COOKIE, session, {
      httpOnly: true,
      secure: request.nextUrl.protocol === "https:" || request.headers.get("x-forwarded-proto") === "https",
      sameSite: "strict",
      path: "/",
      expires: new Date(ends),
    });
  }
  return response;
}

export const GET = forward;
export const POST = forward;
