"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Coins } from "lucide-react";
import Link from "next/link";
import { cx } from "@/components/studio/StudioShell";
import { WorkspaceHeading } from "@/components/workspace/Workspace";
import { api, type MlConsent, type TrainingConsent } from "@/lib/api";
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
          <TrainingConsentCard isOwner={me.data.role === "owner"} />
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
    onSuccess: (data) => {
      qc.setQueryData<MlConsent>(["ml-consent"], data);
      return qc.invalidateQueries({ queryKey: ["training-consent"] }); // it ends with this one
    },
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
            If you turn this on, images Drapecam generated for you, with their settings, your feedback and whether you
            kept or redid them, may be used to train and evaluate Drapecam&apos;s own models, and the problems you report
            are corrected in your next images. Your uploaded photos are never used,
            and your workspace is never named. Off by default. You can turn it off any time: your images are then
            left out of every training set made after that.
          </p>
          {consent.isError && <p role="alert" className="mt-2 text-sm text-red-700">Could not load this setting. <button className="underline" type="button" onClick={() => consent.refetch()}>Try again</button></p>}
          {!isOwner && <p className="mt-2 text-[13px] text-sp-text2">Only the workspace owner can change this.</p>}
          {save.isError && <p className="mt-2 text-[13px] text-red-600">Couldn&apos;t save. Please try again.</p>}
        </div>
        <Switch on={on} disabled={disabled} label="ml-consent" onClick={() => save.mutate(!on)} />
      </div>
    </div>
  );
}

/** Separate opt-in for uploaded garment photos and written feedback, which the consent above promises never to use. */
function TrainingConsentCard({ isOwner }: { isOwner: boolean }) {
  const qc = useQueryClient();
  const consent = useQuery({ queryKey: ["training-consent"], queryFn: api.trainingConsent, retry: false });
  const save = useMutation({
    mutationFn: (on: boolean) => api.setTrainingConsent(on),
    onSuccess: (data) => qc.setQueryData<TrainingConsent>(["training-consent"], data),
  });
  if (!consent.data) return null;
  const { training_consent: on, requires_ml_consent: blocked } = consent.data;

  return (
    <div className="dc-card content-surface p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p id="training-consent-label" className="text-[16px] font-semibold">
            Also allow my garment photos and written feedback for training
          </p>
          <p id="training-consent-help" className="mt-1 text-[14px] text-sp-text2">
            If you turn this on, corrected images may be used for training together with your original garment photo, the
            image before and after, and what you wrote. Contact details in your text are masked. Off by default, and
            nothing else depends on it. When you turn it off, your data is left out of every training set made after that.
          </p>
          {blocked && <p className="mt-2 text-[13px] text-sp-text2">Turn on the setting above first.</p>}
          {!isOwner && <p className="mt-2 text-[13px] text-sp-text2">Only the workspace owner can change this.</p>}
          {save.isError && <p role="alert" className="mt-2 text-[13px] text-red-600">Couldn&apos;t save. Please try again.</p>}
        </div>
        <Switch on={on} disabled={!isOwner || blocked || save.isPending} label="training-consent" onClick={() => save.mutate(!on)} />
      </div>
    </div>
  );
}

/** label: id prefix of the "-label" and "-help" texts that name and describe the switch. */
function Switch({ on, disabled, label, onClick }: { on: boolean; disabled: boolean; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={`${label}-label`}
      aria-describedby={`${label}-help`}
      disabled={disabled}
      onClick={onClick}
      className={cx(
        "relative mt-1 inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        on ? "bg-[#0A0A0A]" : "bg-sp-inset",
      )}
    >
      <span className={cx("inline-block h-5 w-5 rounded-full bg-white shadow transition-transform", on ? "translate-x-6" : "translate-x-1")} />
    </button>
  );
}
