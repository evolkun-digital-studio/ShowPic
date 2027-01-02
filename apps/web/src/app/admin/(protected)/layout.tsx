import Link from "next/link";
import { AdminLogout } from "@/components/AdminLogout";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-[100dvh] bg-white font-jakarta text-[#0A0A0A]">
      <header className="border-b border-[#EBEBE8] px-4 sm:px-8">
        <div className="mx-auto flex max-w-[1120px] flex-wrap items-center gap-x-7 gap-y-3 py-4">
          <Link href="/admin" className="mr-auto text-[22px] font-bold tracking-[2px]">Drapecam</Link>
          <nav aria-label="Admin" className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
            <Link href="/admin/style-library" className="hover:underline">Style Library</Link>
            <Link href="/admin/models" className="hover:underline">Models</Link>
            <Link href="/admin/homepage" className="hover:underline">Homepage Images</Link>
            <Link href="/admin/blog" className="hover:underline">Blog</Link>
            <Link href="/admin/settings" className="hover:underline">Settings</Link>
            <Link href="/admin/intelligence" className="hover:underline">AI Intelligence</Link>
          </nav>
          <AdminLogout />
        </div>
      </header>
      <main className="mx-auto max-w-[1120px] px-4 py-8 sm:px-8">{children}</main>
    </div>
  );
}
