"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Input, PageHeader, Select, statusTone } from "@/components/ui";
import { api } from "@/lib/api";

const ISSUE_TEXT: Record<string, string> = {
  too_small: "Image is too small (under 400 px). Upload a larger photo.",
  very_blurry: "Image is too blurry to read details.",
  low_resolution: "Image is smaller than 768 px; fine details like logos may be less accurate.",
  blurry: "Image looks blurry. Retake with the Apparel in focus.",
  too_dark: "Image is too dark.",
  too_bright: "Image is overexposed.",
  clipped_exposure: "Large areas are pure black or white; details may be lost.",
  moderation: "This image was blocked by content moderation.",
  unreadable_image: "This file could not be read as an image.",
  analysis_unavailable: "The garment check is unavailable right now (not a problem with your photo). Try again in a few minutes.",
};

export default function ApparelDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const Apparel = useQuery({
    queryKey: ["Apparel", id],
    queryFn: () => api.Apparel(id),
    refetchInterval: (q) => (q.state.data?.status === "analysing" ? 1500 : false),
  });
  const g = Apparel.data;
  const [mustKeep, setMustKeep] = useState<string[]>([]);
  const [draft, setDraft] = useState("");

  useEffect(() => {
    if (g?.Apparel_json.confirmed?.must_keep) setMustKeep(g.Apparel_json.confirmed.must_keep);
  }, [g?.Apparel_json.confirmed?.must_keep]);

  const confirm = useMutation({
    mutationFn: (f: FormData) =>
      api.confirmApparel(id, {
        colour_names: String(f.get("colours") || "").split(",").map((s) => s.trim()).filter(Boolean),
        material: String(f.get("material") || "") || undefined,
        pattern: String(f.get("pattern") || "") || undefined,
        must_keep: mustKeep,
        notes: String(f.get("notes") || "") || undefined,
      }),
    onSuccess: (data) => {
      qc.setQueryData(["Apparel", id], data);
      qc.invalidateQueries({ queryKey: ["Apparels"] });
    },
  });

  const reanalyse = useMutation({
    mutationFn: () => api.reanalyse(id),
    onSuccess: (data) => {
      qc.setQueryData(["Apparel", id], data);
      qc.invalidateQueries({ queryKey: ["Apparel", id] });
      qc.invalidateQueries({ queryKey: ["Apparels"] });
    },
  });

  if (!g) return null;
  const c = g.Apparel_json.confirmed ?? {};
  const issues = g.input_quality.issues ?? [];
  const warnings = g.input_quality.warnings ?? [];

  return (
    <>
      <PageHeader
        title={g.name}
        subtitle={`${g.category} · added ${new Date(g.created_at).toLocaleDateString()}`}
        action={
          g.status === "ready" && (
            <Link href={`/shoots/new?Apparel=${g.id}`}>
              <Button>New shoot with this Apparel</Button>
            </Link>
          )
        }
      />
      <div className="grid gap-6 sm:gap-8 lg:grid-cols-[1fr_1.2fr]">
        <Card className="overflow-hidden">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {(g.clean_url ?? g.image_url) && <img src={g.clean_url ?? g.image_url ?? ""} alt={g.name} className="w-full" />}
        </Card>

        <div className="space-y-6">
          <Card className="p-4 sm:p-6">
            <div className="flex items-center gap-2">
              <h2 className="font-medium">Input check</h2>
              <Badge tone={statusTone(g.status)}>{g.status}</Badge>
            </div>
            {g.status === "analysing" && <p className="mt-3 text-sm text-ink-soft">Reading the Apparel…</p>}
            {issues.length > 0 && (
              <ul className="mt-3 space-y-1 break-words text-sm text-red-700">
                {issues.map((i) => (
                  <li key={i}>• {ISSUE_TEXT[i] ?? i}</li>
                ))}
              </ul>
            )}
            {warnings.length > 0 && (
              <div className="mt-3 text-sm text-amber-800">
                <p className="font-medium">Accepted, but accuracy may be lower:</p>
                <ul className="mt-1 space-y-1">
                  {warnings.map((w) => (
                    <li key={w}>• {ISSUE_TEXT[w] ?? w}</li>
                  ))}
                </ul>
              </div>
            )}
            {g.status === "ready" && issues.length === 0 && warnings.length === 0 && (
              <p className="mt-3 text-sm text-emerald-800">Resolution, focus and exposure look good.</p>
            )}
            {g.status === "rejected" && (
              <div className="mt-4">
                <Button variant="secondary" loading={reanalyse.isPending} onClick={() => reanalyse.mutate()}>
                  Check again
                </Button>
                <ErrorNote error={reanalyse.error} />
              </div>
            )}
            {g.Apparel_json.colours && (
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <span className="text-sm text-ink-soft">Colours we read:</span>
                {g.Apparel_json.colours.map((col) => (
                  <span key={col.hex} className="flex items-center gap-1.5 text-xs text-ink-soft">
                    <span className="h-5 w-5 rounded-full border border-line" style={{ background: col.hex }} />
                    {col.hex}
                  </span>
                ))}
              </div>
            )}
          </Card>

          {g.status === "ready" && (
            <Card className="p-4 sm:p-6">
              <div className="flex items-center gap-2">
                <h2 className="font-medium">Confirm the details</h2>
                {g.confirmed && <Badge tone="good">confirmed</Badge>}
              </div>
              <p className="mt-1 text-sm text-ink-soft">
                These become hard rules in every prompt and accuracy check. Be specific.
              </p>
              <form
                className="mt-5 space-y-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  confirm.mutate(new FormData(e.currentTarget));
                }}
              >
                <Input name="colours" label="Colour names" placeholder="navy, white" defaultValue={c.colour_names?.join(", ")} />
                <div className="grid grid-cols-2 gap-4">
                  <Input name="material" label="Material" placeholder="linen" defaultValue={c.material} />
                  <Select name="pattern" label="Pattern" defaultValue={c.pattern ?? ""}>
                    <option value="">—</option>
                    {["solid", "stripes", "check", "print", "logo", "other"].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </Select>
                </div>
                <div>
                  <span className="mb-1.5 block text-sm font-medium">Must keep exactly</span>
                  <div className="mb-2 flex flex-wrap gap-2">
                    {mustKeep.map((m) => (
                      <button
                        type="button"
                        key={m}
                        onClick={() => setMustKeep(mustKeep.filter((x) => x !== m))}
                        className="inline-flex min-h-[44px] max-w-full items-center break-words rounded-full bg-paper px-3 py-1 text-left text-xs text-ink hover:bg-red-50 hover:text-red-700 lg:inline-block lg:min-h-0"
                      >
                        {m} ×
                      </button>
                    ))}
                  </div>
                  <div className="flex gap-2 [&>label]:min-w-0 [&>label]:flex-1 lg:[&>label]:flex-initial">
                    <Input
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      placeholder="3 gold buttons, left-chest logo…"
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && draft.trim()) {
                          e.preventDefault();
                          setMustKeep([...mustKeep, draft.trim()]);
                          setDraft("");
                        }
                      }}
                    />
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => {
                        if (draft.trim()) setMustKeep([...mustKeep, draft.trim()]);
                        setDraft("");
                      }}
                    >
                      Add
                    </Button>
                  </div>
                </div>
                <Input name="notes" label="Notes for the photographer" defaultValue={c.notes} placeholder="Worn untucked" />
                <ErrorNote error={confirm.error} />
                <Button type="submit" loading={confirm.isPending}>
                  {g.confirmed ? "Update details" : "Confirm details"}
                </Button>
              </form>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
