"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorNote, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";

const LABELS: Record<string, string> = {
  grant: "Credits added",
  purchase: "Purchase",
  hold: "Held for shoot",
  capture: "Image kept",
  release: "Returned",
  refund: "Refund",
  adjust: "Adjustment",
};

export default function CreditsPage() {
  const qc = useQueryClient();
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const grant = useMutation({
    mutationFn: () => api.devGrant(50),
    onSuccess: (d) => qc.setQueryData(["credits"], d),
  });

  return (
    <>
      <PageHeader
        title="Credits"
        subtitle="One credit is one kept image on standard presets."
        action={
          process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_DEV_TOOLS === "1" ? (
            <Button variant="secondary" loading={grant.isPending} onClick={() => grant.mutate()}>
              Add 50 test credits
            </Button>
          ) : null
        }
      />
      <ErrorNote error={grant.error} />
      <div className="grid gap-8 lg:grid-cols-[280px_1fr]">
        <Card className="h-fit p-6">
          <p className="text-sm text-ink-soft">Available balance</p>
          <p className="mt-1 font-display text-5xl">{credits.data?.balance ?? "…"}</p>
          <p className="mt-4 text-xs text-ink-mute">Stripe checkout plugs in here (POST /v1/billing/checkout).</p>
        </Card>
        <Card>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs uppercase tracking-wide text-ink-mute">
                <th className="px-4 py-3 font-medium">When</th>
                <th className="px-4 py-3 font-medium">What</th>
                <th className="px-4 py-3 text-right font-medium">Credits</th>
              </tr>
            </thead>
            <tbody>
              {credits.data?.entries.map((e) => (
                <tr key={e.id} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5 text-ink-soft">{new Date(e.created_at).toLocaleString()}</td>
                  <td className="px-4 py-2.5">
                    {LABELS[e.type] ?? e.type}
                    {e.note && <span className="text-ink-mute"> · {e.note}</span>}
                  </td>
                  <td className={`px-4 py-2.5 text-right font-medium ${e.amount < 0 ? "text-ink" : "text-emerald-700"}`}>
                    {e.amount > 0 ? `+${e.amount}` : e.amount}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </>
  );
}
