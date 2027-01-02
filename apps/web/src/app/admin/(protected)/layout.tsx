import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { AdminAccess, PageGuard } from "@/components/admin/AdminAccess";
import { AdminSidebar } from "@/components/AdminSidebar";
import { ADMIN_COOKIE, adminIdentity } from "@/lib/admin-server";

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const token = (await cookies()).get(ADMIN_COOKIE)?.value;
  const me = token ? await adminIdentity(token, await headers()) : null;
  if (!me) redirect("/admin/login");
  return (
    <AdminAccess initial={me}>
      <div className="sp min-h-[100dvh] font-jakarta md:flex">
        <AdminSidebar />
        <main className="mx-auto w-full min-w-0 max-w-[1184px] px-4 py-8 sm:px-8"><PageGuard>{children}</PageGuard></main>
      </div>
    </AdminAccess>
  );
}
