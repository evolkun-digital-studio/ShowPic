"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { CreditCard, ImageUp, LogOut, User } from "lucide-react";
import { ActionTile, Card, IconCircle, StudioShell, TwoTone, btnPrimary, cx } from "@/components/studio/StudioShell";
import { api, tokenStore, type MlConsent, type TrainingConsent } from "@/lib/api";
import { useLogout } from "@/lib/auth";

export default function SettingsPage() {
  const logout = useLogout();
  const me = useQuery({ queryKey: ["studio-me"], queryFn: () => (tokenStore.get() ? api.me() : null), retry: false });
  const siteAdmin = useQuery({
    queryKey: ["site-admin", me.data?.user_id],
    enabled: !!me.data,
    retry: false,
    queryFn: async () => (await fetch("/internal/admin/session", { cache: "no-store" })).ok,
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
              {siteAdmin.data && <><ActionTile icon={ImageUp} label="Site images" href="/admin/homepage" /><ActionTile icon={ImageUp} label="Style library" href="/admin/style-library" /></>}
              <ActionTile icon={LogOut} label="Sign out" onClick={logout} />
            </div>
            <MlConsentCard isOwner={me.data.role === "owner"} />
            <TrainingConsentCard isOwner={me.data.role === "owner"} />
            <StylePreferencesCard isOwner={me.data.role === "owner"} />
          </>
        )}
      </div>
    </StudioShell>
  );
}

/** Opt-in for using this workspace's generated images to improve ShowPic's models. Off until the owner turns it on. */
function MlConsentCard({ isOwner }: { isOwner: boolean }) {
  const qc = useQueryClient();
  const consent = useQuery({ queryKey: ["ml-consent"], queryFn: api.mlConsent, retry: false });
  const save = useMutation({
    mutationFn: (on: boolean) => api.setMlConsent(on),
    onSuccess: (data) => {
      qc.setQueryData<MlConsent>(["ml-consent"], data);
      return Promise.all([
        qc.invalidateQueries({ queryKey: ["training-consent"] }),
        qc.invalidateQueries({ queryKey: ["style-preferences"] }),
      ]);
    },
  });
  const on = consent.data?.ml_consent ?? false;
  const disabled = !isOwner || !consent.data || save.isPending;

  return (
    <Card>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p id="ml-consent-label" className="text-[16px] font-semibold">
            Allow ShowPic to use my generated images to improve its models
          </p>
          <p id="ml-consent-help" className="mt-1 text-[14px] text-sp-text2">
            If you turn this on, images ShowPic generated for you, with their settings, your feedback and whether you
            kept or redid them, may be used to train and evaluate ShowPic&apos;s own models, and the problems you report
            are corrected in your next images. Your uploaded photos are never used,
            and your workspace is never named. Off by default. You can turn it off any time: your images are then
            left out of every training set made after that.
          </p>
          {!isOwner && <p className="mt-2 text-[13px] text-sp-text2">Only the workspace owner can change this.</p>}
          {save.isError && <p className="mt-2 text-[13px] text-red-600">Couldn&apos;t save. Please try again.</p>}
        </div>
        <Switch on={on} disabled={disabled} label="ml-consent" onClick={() => save.mutate(!on)} />
      </div>
    </Card>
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
    <Card>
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
    </Card>
  );
}

/** label: id prefix of the "-label" and "-help" texts that name and describe the switch. */
function StylePreferencesCard({ isOwner }: { isOwner: boolean }) {
  const qc = useQueryClient();
  const preferences = useQuery({ queryKey: ["style-preferences"], queryFn: api.stylePreferences, retry: false });
  const save = useMutation({
    mutationFn: ({ enabled, colors }: { enabled: boolean; colors: string[] }) =>
      api.setStylePreferences(enabled, preferences.data?.revision ?? 1, colors),
    onSuccess: data => { qc.setQueryData(["style-preferences"], data); },
    onError: () => { void qc.invalidateQueries({ queryKey: ["style-preferences"] }); },
  });
  const reset = useMutation({ mutationFn: api.deleteStylePreferences,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["style-preferences"] }) });
  if (!preferences.data?.available) return null;
  const on = preferences.data.enabled ?? false;
  const colors = preferences.data.explicit?.colors ?? [];
  const disabled = !isOwner || save.isPending || reset.isPending;
  return <Card>
    <div className="flex items-start justify-between gap-4">
      <div><p id="style-preferences-label" className="text-[16px] font-semibold">Personalized styling colours</p>
        <p id="style-preferences-help" className="mt-1 text-[14px] text-sp-text2">Use your permitted outfit feedback for eligible automatic studio styling. Your current shoot instructions always take priority. Learning consent is required.</p></div>
      <Switch on={on} disabled={disabled} label="style-preferences" onClick={() => save.mutate({ enabled: !on, colors })} />
    </div>
    <label className="text-sm">Preferred supporting colour
      <select className="mt-2 w-full rounded-lg border border-line p-2" disabled={disabled}
        value={colors[0] ?? ""} onChange={e => save.mutate({ enabled: on, colors: e.target.value ? [e.target.value] : [] })}>
        <option value="">Use eligible feedback</option>
        {["black", "white", "cream", "grey", "navy", "blue", "brown", "beige", "olive", "green", "red", "pink", "purple", "yellow", "orange", "silver", "gold"].map(color => <option key={color} value={color}>{color}</option>)}
      </select>
    </label>
    <p className="text-sm text-sp-text2">Eligible rated images: {preferences.data.evidence_count ?? 0}. Learned colour preferences require several distinct images.</p>
    <button type="button" className="self-start text-sm underline disabled:opacity-40" disabled={disabled}
      onClick={() => reset.mutate()}>Delete and reset my styling preferences</button>
    {(save.isError || reset.isError) && <p role="alert" className="text-sm text-red-600">{(save.error ?? reset.error)?.message ?? "Could not save preferences. Please try again."}</p>}
  </Card>;
}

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
