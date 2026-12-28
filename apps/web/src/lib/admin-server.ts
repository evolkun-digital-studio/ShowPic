export const ADMIN_COOKIE = "showpic_admin_session";

export const adminBackendUrl = (path: string) =>
  `${process.env.API_INTERNAL_URL || "http://localhost:8000"}/v1/admin${path}`;

export async function adminIdentity(token: string): Promise<{ email: string } | null> {
  try {
    const response = await fetch(adminBackendUrl("/auth/me"), {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    return response.ok ? response.json() : null;
  } catch {
    return null;
  }
}
