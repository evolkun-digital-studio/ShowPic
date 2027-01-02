import { AdminSidebar } from "@/components/AdminSidebar";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="sp min-h-[100dvh] font-jakarta md:flex">
      <AdminSidebar />
      <main className="mx-auto w-full min-w-0 max-w-[1184px] px-4 py-8 sm:px-8">{children}</main>
    </div>
  );
}
