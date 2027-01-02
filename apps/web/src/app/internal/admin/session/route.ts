import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_COOKIE, adminBackendUrl, adminIdentity, crossSite, visitor } from "@/lib/admin-server";

const noStore = { "Cache-Control": "no-store" };

export async function GET(request: NextRequest) {
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  const admin = token ? await adminIdentity(token, request.headers) : null;
  return admin
    ? NextResponse.json(admin, { headers: noStore })
    : NextResponse.json({ error: { message: "Administrator session required" } }, { status: 401, headers: noStore });
}

/** Ends the session in the database as well, so a copied cookie stops working too. */
export async function DELETE(request: NextRequest) {
  const refused = crossSite(request);
  if (refused) return refused;
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  if (token) {
    await fetch(adminBackendUrl("/auth/logout"), {
      method: "POST", headers: { ...visitor(request.headers), Authorization: `Bearer ${token}` }, cache: "no-store",
    }).catch(() => undefined);
  }
  const response = NextResponse.json({ ok: true }, { headers: noStore });
  response.cookies.delete(ADMIN_COOKIE);
  return response;
}
