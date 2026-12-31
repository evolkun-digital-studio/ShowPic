"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Coins } from "lucide-react";
import Link from "next/link";
import { cx } from "@/components/studio/StudioShell";
import { WorkspaceHeading } from "@/components/workspace/Workspace";
import { api, type MlConsent } from "@/lib/api";
import { useLogout } from "@/lib/auth";

export default function SettingsPage() {
  const logout = useLogout();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const balance = credits.data?.balance;
  const siteAdmin = useQuery({
    queryKey: ["site-admin", me.data?.user_id],
    enabled: !!me.data,
    retry: false,
    queryFn: async () => (await fetch("/internal/admin/session", { cache: "no-store" })).ok,
  });

  return (
    <>
      <WorkspaceHeading title="Account settings" />
      {me.data && (
        <div className="max-w-3xl space-y-4">
          <div className="dc-card content-surface space-y-2 p-5">
            <p className="break-all text-lg font-semibold">{me.data.name || me.data.email}</p>
            <p className="break-all text-sm text-ink-soft">{me.data.email}</p>
            <p className="text-sm text-ink-soft">{me.data.workspace_name} &middot; {me.data.plan} plan &middot; {me.data.role}</p>
            <div className="flex flex-wrap gap-2 pt-2">
              <Link href="/credits" className="dc-secondary">
                <Coins size={17} aria-hidden />
                {balance === undefined ? "Credits" : `${balance} ${balance === 1 ? "credit" : "credits"}`}
              </Link>
              {siteAdmin.data && <><Link href="/admin/homepage" className="dc-secondary">Site images</Link><Link href="/admin/style-library" className="dc-secondary">Style library admin</Link></>}
              <button type="button" className="dc-secondary" onClick={logout}>Sign out</button>
            </div>
          </div>
          <MlConsentCard isOwner={me.data.role === "owner"} />
        </div>
      )}
    </>
  );
}

/** Opt-in for using this workspace's generated images to improve Drapecam's models. Off until the owner turns it on. */
function MlConsentCard({ isOwner }: { isOwner: boolean }) {
  const qc = useQueryClient();
  const consent = useQuery({ queryKey: ["ml-consent"], queryFn: api.mlConsent, retry: false });
  const save = useMutation({
    mutationFn: (on: boolean) => api.setMlConsent(on),
    onSuccess: (data) => qc.setQueryData<MlConsent>(["ml-consent"], data),
  });
  const on = consent.data?.ml_consent ?? false;
  const disabled = !isOwner || !consent.data || save.isPending;

  return (
    <div className="dc-card content-surface p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p id="ml-consent-label" className="text-[16px] font-semibold">
            Allow Drapecam to use my generated images to improve its models
          </p>
          <p id="ml-consent-help" className="mt-1 text-[14px] text-sp-text2">
            If you turn this on, images Drapecam generated for you, with their settings and whether you kept or redid
            them, may be used to train and evaluate Drapecam&apos;s own models. Your uploaded photos are never used,
            and your workspace is never named. Off by default. You can turn it off any time: your images are then
            left out of every training set made after that.
          </p>
          {consent.isError && <p role="alert" className="mt-2 text-sm text-red-700">Could not load this setting. <button className="underline" type="button" onClick={() => consent.refetch()}>Try again</button></p>}
          {!isOwner && <p className="mt-2 text-[13px] text-sp-text2">Only the workspace owner can change this.</p>}
          {save.isError && <p className="mt-2 text-[13px] text-red-600">Couldn&apos;t save. Please try again.</p>}
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          aria-labelledby="ml-consent-label"
          aria-describedby="ml-consent-help"
          disabled={disabled}
          onClick={() => save.mutate(!on)}
          className={cx(
            "relative mt-1 inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50",
            on ? "bg-[#0A0A0A]" : "bg-sp-inset",
          )}
        >
          <span
            className={cx(
              "inline-block h-5 w-5 rounded-full bg-white shadow transition-transform",
              on ? "translate-x-6" : "translate-x-1",
            )}
          />
        </button>
      </div>
    </div>
  );
}
