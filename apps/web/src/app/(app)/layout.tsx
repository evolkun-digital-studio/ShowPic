"use client";

import "./workspace.css";
import { AppShell } from "@/components/AppShell";
import { SubscriptionPopup } from "@/components/subscription/SubscriptionPopup";
import { Spinner } from "@/components/ui";
import { WorkspaceError } from "@/components/workspace/Workspace";
import { useRequireAuth } from "@/lib/auth";
import { useSession } from "@/lib/use-session";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const session = useSession();
  const me = useRequireAuth();
  if (session !== "authenticated" || !me.data) {
    return <div className="flex min-h-[100dvh] items-center justify-center p-4 text-ink-soft">
      {session === "authenticated" && me.isError ? <WorkspaceError retry={me.refetch}>Could not load your workspace.</WorkspaceError> :
        <div role="status" aria-label="Opening workspace"><Spinner /></div>}
    </div>;
  }
  return <><AppShell me={me.data}>{children}</AppShell><SubscriptionPopup /></>;
}
