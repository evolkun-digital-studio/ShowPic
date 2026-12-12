"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { CreditCard, ImageUp, LogOut, Shirt, User } from "lucide-react";
import { ActionTile, Card, IconCircle, StudioShell, TwoTone, btnPrimary, cx } from "@/components/studio/StudioShell";
import { API_URL, api, tokenStore } from "@/lib/api";
import { useLogout } from "@/lib/auth";

export default function SettingsPage() {
  const logout = useLogout();
  const me = useQuery({ queryKey: ["studio-me"], queryFn: () => (tokenStore.get() ? api.me() : null), retry: false });
  const siteAdmin = useQuery({
    queryKey: ["site-admin", me.data?.user_id],
    enabled: !!me.data,
    retry: false,
    queryFn: async () => (await fetch(`${API_URL}/v1/admin/homepage/hero`, { headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` } })).ok,
  });

  return (
    <StudioShell sidebar>
      <div className="mx-auto flex max-w-[720px] flex-col gap-6 px-4 py-6 sm:px-8">
        <TwoTone as="h1" a="Account" b="settings" className="!text-[30px]" />
        {me.isLoading && <p className="text-sm text-sp-text2">Loading…</p>}
        {!me.isLoading && !me.data && (
          <Card className="items-center text-center">
            <IconCircle icon={User} size={52} iconSize={22} />
            <p className="text-[20px] font-semibold">You&apos;re not signed in</p>
            <p className="text-[14px] text-sp-text2">Sign in to save shoots, buy credits and manage your workspace.</p>
            <Link href="/login" className={cx(btnPrimary, "w-full sm:w-auto")}>Sign in</Link>
          </Card>
        )}
        {me.data && (
          <>
            <Card>
              <div className="flex items-center gap-4">
                <IconCircle icon={User} size={52} iconSize={22} />
                <div className="min-w-0">
                  <p className="truncate text-[18px] font-semibold">{me.data.name || me.data.email}</p>
                  <p className="truncate text-[14px] text-sp-text2">{me.data.email}</p>
                </div>
              </div>
              <p className="text-[14px] text-sp-text2">Workspace: {me.data.workspace_name} · {me.data.plan} plan · {me.data.role}</p>
            </Card>
            <div className="card-glow grid grid-cols-3 gap-2 rounded-[24px] !border-0 p-5 sm:grid-cols-5">
              <ActionTile icon={CreditCard} label="Credits" href="/credits" />
              <ActionTile icon={Shirt} label="Apparel" href="/apparel" />
              <ActionTile icon={User} label="AI models" href="/models" />
              {siteAdmin.data && <ActionTile icon={ImageUp} label="Site images" href="/admin/homepage" />}
              <ActionTile icon={LogOut} label="Sign out" onClick={logout} />
            </div>
          </>
        )}
      </div>
    </StudioShell>
  );
}
