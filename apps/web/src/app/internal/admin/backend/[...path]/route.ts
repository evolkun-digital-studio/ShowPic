import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_COOKIE, adminBackendUrl, crossSite, visitor } from "@/lib/admin-server";

// Login endpoints (auth/*) have their own route, because their answers carry the session.
const AREAS = ["homepage", "style-library", "datasets", "blogs", "settings", "model-identities", "appearance", "intelligence",
  "users", "admins", "security", "sessions", "blacklist", "audit-logs"];

async function forward(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const token = request.cookies.get(ADMIN_COOKIE)?.value;
  if (!token) return NextResponse.json({ error: { message: "Administrator session required" } }, { status: 401 });
  const { path } = await context.params;
  if (!path.length || !AREAS.includes(path[0]) ||
      path.some((segment) => !/^[a-zA-Z0-9_-]+$/.test(segment))) {
    return NextResponse.json({ error: { message: "Not found" } }, { status: 404 });
  }
  const refused = crossSite(request);
  if (refused) return refused;
  const headers = new Headers({ ...visitor(request.headers), Authorization: `Bearer ${token}` });
  const contentType = request.headers.get("content-type");
  const isMultipart = contentType?.toLowerCase().startsWith("multipart/form-data") ?? false;
  if (contentType && !isMultipart) headers.set("Content-Type", contentType);
  // Re-encode multipart requests at the proxy boundary so the generated boundary and
  // Content-Type always stay in sync when the browser upload is forwarded to FastAPI.
  let body: BodyInit | undefined;
  try {
    body = request.method === "GET" || request.method === "HEAD"
      ? undefined
      : isMultipart
        ? await request.formData()
        : await request.arrayBuffer();
  } catch {
    return NextResponse.json({ error: { message: "Could not read the upload. Please choose the image again." } }, { status: 400 });
  }
  let upstream: Response;
  try {
    upstream = await fetch(adminBackendUrl(`/${path.join("/")}`) + request.nextUrl.search, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: { message: "Admin API is unavailable" } }, { status: 503 });
  }
  const responseHeaders = new Headers({ "Cache-Control": "no-store" });
  for (const name of ["content-type", "content-disposition"]) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  const response = new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
  if (upstream.status === 401) response.cookies.delete(ADMIN_COOKIE); // 403: signed in, but not allowed to do this
  return response;
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
