"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorNote } from "@/components/ui";
import { LoadingCards, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";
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
      <WorkspaceHeading
        title="Credits"
        description="Review your balance and credit activity."
        action={
          process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_DEV_TOOLS === "1" ? (
            <Button variant="secondary" loading={grant.isPending} onClick={() => grant.mutate()}>
              Add 50 test credits
            </Button>
          ) : null
        }
      />
      <ErrorNote error={grant.error} />
      {credits.isPending && <LoadingCards label="Loading credits" />}
      {credits.isError && <WorkspaceError retry={credits.refetch}>Could not load credits.</WorkspaceError>}
      {credits.data && <div className="grid gap-6 sm:gap-8 lg:grid-cols-[280px_1fr]">
        <Card className="h-fit p-4 sm:p-6">
          <p className="text-sm text-ink-soft">Available balance</p>
          <p className="mt-1 font-display text-5xl">{credits.data?.balance ?? "…"}</p>
        </Card>
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs uppercase tracking-wide text-ink-mute">
                <th className="px-3 py-3 font-medium sm:px-4">When</th>
                <th className="px-3 py-3 font-medium sm:px-4">What</th>
                <th className="px-3 py-3 text-right font-medium sm:px-4">Credits</th>
              </tr>
            </thead>
            <tbody>
              {credits.data?.entries.map((e) => (
                <tr key={e.id} className="border-b border-line last:border-0">
                  <td className="px-3 py-2.5 text-ink-soft sm:px-4">{new Date(e.created_at).toLocaleString()}</td>
                  <td className="break-words px-3 py-2.5 sm:px-4">
                    {LABELS[e.type] ?? e.type}
                    {e.note && <span className="text-ink-mute"> · {e.note}</span>}
                  </td>
                  <td className={`whitespace-nowrap px-3 py-2.5 text-right font-medium sm:px-4 ${e.amount < 0 ? "text-ink" : "text-emerald-700"}`}>
                    {e.amount > 0 ? `+${e.amount}` : e.amount}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>}
    </>
  );
}
