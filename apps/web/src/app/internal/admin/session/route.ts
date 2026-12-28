import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_COOKIE, adminBackendUrl, adminIdentity } from "@/lib/admin-server";

const noStore = { "Cache-Control": "no-store" };

export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null);
  if (!body || typeof body.email !== "string" || typeof body.password !== "string") {
    return NextResponse.json({ error: "Email and password are required" }, { status: 400, headers: noStore });
  }
  let upstream: Response;
  try {
    upstream = await fetch(adminBackendUrl("/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: body.email, password: body.password }),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: "Sign in is unavailable. Please try again." }, { status: 503, headers: noStore });
  }
  if (!upstream.ok) {
    if (upstream.status === 429) {
      return NextResponse.json({ error: "Too many sign-in attempts. Please try again later." }, { status: 429, headers: noStore });
    }
    if (upstream.status !== 401 && upstream.status !== 403) {
      return NextResponse.json({ error: "Sign in is unavailable. Please try again." }, { status: 503, headers: noStore });
    }
    return NextResponse.json({ error: "Email or password is incorrect" }, { status: 401, headers: noStore });
  }
  const result = await upstream.json();
  const response = NextResponse.json({ ok: true }, { headers: noStore });
  response.cookies.set(ADMIN_COOKIE, result.access_token, {
    httpOnly: true,
    secure: request.nextUrl.protocol === "https:" || request.headers.get("x-forwarded-proto") === "https",
    sameSite: "strict",
    path: "/",
    maxAge: result.expires_in,
  });
  return response;
}

export async function GET(request: NextRequest) {
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  const admin = token ? await adminIdentity(token) : null;
  return admin
    ? NextResponse.json(admin, { headers: noStore })
    : NextResponse.json({ error: "Administrator session required" }, { status: 401, headers: noStore });
}

export async function DELETE(request: NextRequest) {
  const response = NextResponse.json({ ok: true }, { headers: noStore });
  response.cookies.delete(ADMIN_COOKIE);
  return response;
}
