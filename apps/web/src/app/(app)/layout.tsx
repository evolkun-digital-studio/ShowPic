"use client";

import { AppShell } from "@/components/AppShell";
import { Spinner } from "@/components/ui";
import { useRequireAuth } from "@/lib/auth";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const me = useRequireAuth();
  if (!me.data) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center text-ink-mute">
        <Spinner />
      </div>
    );
  }
  return <AppShell me={me.data}>{children}</AppShell>;
}
