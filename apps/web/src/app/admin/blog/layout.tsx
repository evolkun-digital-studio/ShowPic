import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { AdminAccess, PageGuard } from "@/components/admin/AdminAccess";
import { ADMIN_COOKIE, adminIdentity } from "@/lib/admin-server";

/** The article editor fills the whole window, so it has the access rules without the sidebar. */
export default async function BlogEditorLayout({ children }: { children: React.ReactNode }) {
  const token = (await cookies()).get(ADMIN_COOKIE)?.value;
  const me = token ? await adminIdentity(token, await headers()) : null;
  if (!me) redirect("/admin/login");
  return <AdminAccess initial={me}><PageGuard>{children}</PageGuard></AdminAccess>;
}
