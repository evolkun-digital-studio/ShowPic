"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { Dialog, Head, Panel, small } from "@/components/admin/kit";
import { SessionList } from "@/components/security/AccountSecurity";
import { CodeForm, Enrol, RecoveryCodes } from "@/components/security/TwoFactor";
import { ErrorNote } from "@/components/ui";
import type { AccountSession, TwoFactorSetup } from "@/lib/api";
import { adminSession } from "@/lib/admin-client";

type Step = { name: "code"; goal: "device" | "recovery-codes" } | { name: "device"; setup: TwoFactorSetup } | { name: "codes"; codes: string[] };

/** An administrator's own sessions and authenticator. */
export default function AdminAccountPage() {
  const { me } = useAdmin();
  const sessions = useQuery({ queryKey: ["admin-own-sessions"], queryFn: () => adminSession<AccountSession[]>("sessions") });
  const others = useMutation({ mutationFn: () => adminSession("end-others", {}), onSettled: () => sessions.refetch() });
  const [step, setStep] = useState<Step | null>(null);
  async function confirmed(goal: "device" | "recovery-codes", code: string) {
    if (goal === "device") setStep({ name: "device", setup: await adminSession<TwoFactorSetup>("device", { code }) });
    else setStep({ name: "codes", codes: (await adminSession<{ recovery_codes: string[] }>("recovery-codes", { code })).recovery_codes });
  }
  return <div className="space-y-5">
    <Head title="Your security" text={`${me.email}, ${me.role === "super_admin" ? "super admin" : "administrator"}`} />
    {me.two_factor !== false && <Panel title="Two-factor authentication">
      <p className="mb-3 text-sm text-ink-soft">Required for everyone who can open this panel.</p>
      <div className="flex flex-wrap gap-2"><button type="button" className={small} onClick={() => setStep({ name: "code", goal: "device" })}>Use another phone</button><button type="button" className={small} onClick={() => setStep({ name: "code", goal: "recovery-codes" })}>New recovery codes</button></div>
    </Panel>}
    <Panel title="Where you are logged in" action={(sessions.data?.length ?? 0) > 1 && <button type="button" className={small} disabled={others.isPending} onClick={() => others.mutate()}>Log out everywhere else</button>}>
      <ErrorNote error={sessions.error ?? others.error} />{sessions.data && <SessionList sessions={sessions.data} />}
    </Panel>
    {step && <Dialog title={step.name === "codes" ? "New recovery codes" : step.name === "device" ? "Connect the new phone" : "Confirm it is you"} close={() => setStep(null)}>
      {step.name === "code" && <CodeForm submit={(code) => confirmed(step.goal, code)} />}
      {step.name === "device" && <Enrol begin={async () => step.setup} confirm={async (code) => { setStep({ name: "codes", codes: (await adminSession<{ recovery_codes: string[] }>("device-confirm", { code })).recovery_codes }); void sessions.refetch(); }} />}
      {step.name === "codes" && <RecoveryCodes codes={step.codes} done={() => setStep(null)} />}
    </Dialog>}
  </div>;
}
