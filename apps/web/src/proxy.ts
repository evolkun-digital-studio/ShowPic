import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_COOKIE, adminIdentity } from "@/lib/admin-server";

export async function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  const admin = token ? await adminIdentity(token, request.headers) : null;

  if (path === "/admin/invite") return NextResponse.next(); // the link itself is the proof
  if (path === "/admin/login") {
    return admin ? NextResponse.redirect(new URL("/admin", request.url)) : NextResponse.next();
  }
  if (admin) return NextResponse.next();

  const login = new URL("/admin/login", request.url);
  login.searchParams.set("next", path + request.nextUrl.search);
  const response = NextResponse.redirect(login);
  if (token) response.cookies.delete(ADMIN_COOKIE);
  return response;
}

export const config = { matcher: ["/admin/:path*"] };
