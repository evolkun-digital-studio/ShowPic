"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Button, Card, ErrorNote, PageHeader, Select } from "@/components/ui";
import { api, newIdempotencyKey, type Look, type LookOptions, type PromptMode } from "@/lib/api";
import { StyleLibraryStrip } from "@/components/StyleLibraryStrip";

const MAX_PROMPT = 1000;
const MODES: [PromptMode, string, string][] = [
  ["realistic", "Realistic model (recommended)", "Our tested photo prompt: real skin, real light, natural poses."],
  ["custom", "Write your own", "Describe the scene, model and mood yourself."],
];
const MODE_LABEL: Record<PromptMode, string> = {
  realistic: "Realistic model",
  custom: "Write your own",
};
const EXAMPLES = [
  "A woman in her early 30s walking through a busy Mumbai market at golden hour, candid smile",
  "A man in his late 20s leaning on a railing at a seaside promenade on a cloudy morning, relaxed",
  "A model sitting on concrete steps outside a modern gallery, soft overcast light, looking away",
];

const DEFAULT_LOOK: Look = {
  style: "auto",
  region: "any",
  skin_tone: "any",
  gender: "any",
  age: "any",
  body_type: "any",
  hair: "any",
  extras: [],
  vary_model: false,
};
type ModelField = "region" | "gender" | "age" | "skin_tone" | "body_type" | "hair";
const MODEL_SELECTS: [ModelField, string][] = [
  ["region", "Region"],
  ["gender", "Gender"],
  ["age", "Age"],
  ["body_type", "Body type"],
  ["hair", "Hair"],
];
// "Surprise me" leaves skin tone to the region and never picks religious head coverings on its own
const SURPRISE_FIELDS: ModelField[] = ["region", "gender", "age", "body_type", "hair"];
const SURPRISE_SKIP = ["any", "hijab", "turban"];
const pick = <T,>(xs: T[]): T => xs[Math.floor(Math.random() * xs.length)];

const chip = (on: boolean) =>
  `rounded-full border px-3 py-1 text-xs transition disabled:cursor-not-allowed disabled:opacity-50 ${
    on
      ? "border-[color:color-mix(in_srgb,var(--sidebar-active)_80%,var(--text-primary))] bg-sp-sidebar-active text-sp-sidebar-active-text"
      : "border-line bg-white text-ink-soft hover:border-[color:color-mix(in_srgb,var(--sidebar-active)_80%,var(--text-primary))]"
  }`;

function LookSection({
  look,
  setLook,
  options,
  brandModelChosen,
  customMode,
}: {
  look: Look;
  setLook: (l: Look) => void;
  options: LookOptions;
  brandModelChosen: boolean;
  customMode: boolean;
}) {
  // Fields filled by "Surprise me" (not by the user) are re-rolled on the next click
  const [surprised, setSurprised] = useState<Set<string>>(new Set());
  const update = (patch: Partial<Look>) => {
    setLook({ ...look, ...patch });
    setSurprised((prev) => new Set([...prev].filter((k) => !(k in patch))));
  };
  const surprise = () => {
    const next = { ...look, style: pick(options.style.filter((o) => o.value !== "auto" && o.value !== look.style)).value };
    const filled = new Set(surprised);
    if (!brandModelChosen) {
      for (const f of SURPRISE_FIELDS) {
        if (look[f] !== "any" && !surprised.has(f)) continue; // the user's own choice stays
        next[f] = pick(options[f].filter((o) => !SURPRISE_SKIP.includes(o.value))).value;
        filled.add(f);
      }
    }
    setLook(next);
    setSurprised(filled);
  };
  const toggleExtra = (v: string) =>
    update({ extras: look.extras.includes(v) ? look.extras.filter((e) => e !== v) : [...look.extras, v] });

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">Look</span>
        <div className="flex items-center gap-3">
          <button type="button" onClick={() => { setLook(DEFAULT_LOOK); setSurprised(new Set()); }} className="min-h-[44px] px-1 text-xs text-ink-mute hover:text-ink lg:min-h-0 lg:px-0">
            Reset
          </button>
          <button type="button" onClick={surprise} className="min-h-[44px] rounded-full border border-line px-3 py-1 text-xs hover:border-ink lg:min-h-0">
            Surprise me
          </button>
        </div>
      </div>
      {customMode && (
        <p className="text-xs text-ink-mute">Only options you change are added to your prompt; your scene text wins on setting and mood.</p>
      )}

      <div>
        <span className="mb-2 block text-xs font-medium uppercase tracking-wide text-ink-mute">Style</span>
        <div className="flex flex-wrap gap-2">
          {options.style.map((o) => (
            <button key={o.value} type="button" onClick={() => update({ style: o.value })} className={chip(look.style === o.value)}>
              {o.label}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-4">
        <span className="block text-xs font-medium uppercase tracking-wide text-ink-mute">Model</span>
        {brandModelChosen && (
          <p className="rounded-lg bg-paper px-3 py-2 text-xs text-ink-soft">
            A brand model is selected, so the person comes from its photos. Styling still applies.
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-3">
          {MODEL_SELECTS.map(([field, label]) => (
            <Select
              key={field}
              label={label}
              value={look[field]}
              disabled={brandModelChosen}
              onChange={(e) => update({ [field]: e.target.value })}
            >
              {options[field].map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          ))}
        </div>

        <div>
          <span className="mb-1.5 block text-sm font-medium text-ink">Skin tone</span>
          <div className="flex flex-wrap gap-2">
            {options.skin_tone.map((o) => (
              <button
                key={o.value}
                type="button"
                disabled={brandModelChosen}
                onClick={() => update({ skin_tone: o.value })}
                className={`${chip(look.skin_tone === o.value)} gap-1.5 lg:inline-flex lg:items-center`}
              >
                {o.swatch && (
                  <span className="h-3 w-3 rounded-full border border-black/10" style={{ backgroundColor: o.swatch }} aria-hidden />
                )}
                {o.label}
              </button>
            ))}
          </div>
        </div>

        <div>
          <span className="mb-1.5 block text-sm font-medium text-ink">
            Extras <span className="font-normal text-ink-mute">(up to {options.max_extras})</span>
          </span>
          <div className="flex flex-wrap gap-2">
            {options.extras.map((o) => {
              const on = look.extras.includes(o.value);
              return (
                <button
                  key={o.value}
                  type="button"
                  disabled={brandModelChosen || (!on && look.extras.length >= options.max_extras)}
                  onClick={() => toggleExtra(o.value)}
                  className={chip(on)}
                >
                  {o.label}
                </button>
              );
            })}
          </div>
        </div>

        <label className={`flex min-h-[44px] flex-wrap items-center gap-x-2 text-sm lg:min-h-0 lg:flex-nowrap lg:gap-2 ${brandModelChosen ? "opacity-50" : ""}`}>
          <input
            type="checkbox"
            checked={look.vary_model}
            disabled={brandModelChosen}
            onChange={(e) => update({ vary_model: e.target.checked })}
            className="h-4 w-4 accent-black"
          />
          Different person in each image
          <span className="text-xs text-ink-mute">(fields left on Any change per image)</span>
        </label>
      </div>
    </div>
  );
}

function NewShootForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const params = useSearchParams();
  const Apparels = useQuery({ queryKey: ["Apparels"], queryFn: api.Apparels });
  const presets = useQuery({ queryKey: ["presets"], queryFn: api.presets });
  const models = useQuery({ queryKey: ["brand-models"], queryFn: api.brandModels });
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const lookOptions = useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions, staleTime: Infinity });

  const ready = useMemo(() => Apparels.data?.filter((g) => g.status === "ready") ?? [], [Apparels.data]);
  const [ApparelId, setApparelId] = useState(params.get("Apparel") ?? "");
  const [presetId, setPresetId] = useState("");
  const [modelId, setModelId] = useState("");
  const [count, setCount] = useState(4);
  const [mode, setMode] = useState<PromptMode>("realistic");
  const [customPrompt, setCustomPrompt] = useState("");
  const [look, setLook] = useState<Look>(DEFAULT_LOOK);
  // One key per form session: a double-click or a retried request can never create two shoots
  const [idemKey] = useState(newIdempotencyKey);

  const Apparel = ready.find((g) => g.id === (ApparelId || ready[0]?.id));
  const preset = presets.data?.find((p) => p.id === (presetId || presets.data?.[0]?.id));
  const cost = (preset?.credits_per_image ?? 1) * count;
  const isFlatlay = preset?.kind === "flatlay";
  // Every panel keeps its state when switching modes; only the selected mode's data is sent.
  const modeOk = mode === "realistic" || (mode === "custom" && customPrompt.trim().length >= 10);

  const create = useMutation({
    mutationFn: () =>
      api.createShoot(
        {
          Apparel_id: Apparel!.id,
          preset_id: preset!.id,
          brand_model_id: modelId || null,
          num_images: count,
          prompt_mode: mode,
          custom_prompt: mode === "custom" ? customPrompt.trim() : null,
          look: isFlatlay ? DEFAULT_LOOK : look, // flat lays have no model
        },
        idemKey,
      ),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["credits"] });
      qc.invalidateQueries({ queryKey: ["shoots"] });
      router.push(`/shoots/${s.id}`);
    },
  });

  return (
    <>
      <PageHeader title="New shoot" subtitle="Credits are held now and only charged for images you keep." />
      <div className="grid gap-6 sm:gap-8 lg:grid-cols-[1fr_320px]">
        <Card className="space-y-6 p-4 sm:p-6">
          <Select label="Apparel" value={Apparel?.id ?? ""} onChange={(e) => setApparelId(e.target.value)}>
            {ready.length === 0 && <option value="">No ready Apparels, upload one first</option>}
            {ready.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name} {g.confirmed ? "" : "(details not confirmed)"}
              </option>
            ))}
          </Select>
          {Apparel && !Apparel.confirmed && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
              Confirm this Apparel&apos;s colours and must-keep details first for the most accurate results.
            </p>
          )}

          <div>
            <span className="mb-2 block text-sm font-medium">Preset</span>
            <div className="grid gap-3 sm:grid-cols-2">
              {presets.data?.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setPresetId(p.id)}
                  className={`rounded-lg border p-3 text-left transition ${
                    preset?.id === p.id ? "border-ink bg-paper" : "border-line hover:border-ink-mute"
                  }`}
                >
                  <p className="text-sm font-medium">{p.name}</p>
                  <p className="mt-0.5 text-xs text-ink-soft">{p.params.description}</p>
                  <p className="mt-2 text-xs text-ink-mute">
                    {p.credits_per_image} credit{p.credits_per_image > 1 ? "s" : ""} per image · {p.params.aspect}
                  </p>
                </button>
              ))}
            </div>
          </div>

          <div>
            <span className="mb-2 block text-sm font-medium">Prompt</span>
            <div className="grid gap-3 sm:grid-cols-2">
              {MODES.map(([value, title, desc]) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => setMode(value)}
                  className={`rounded-lg border p-3 text-left transition ${
                    mode === value ? "border-ink bg-paper" : "border-line hover:border-ink-mute"
                  }`}
                >
                  <p className="text-sm font-medium">{title}</p>
                  <p className="mt-0.5 text-xs text-ink-soft">{desc}</p>
                </button>
              ))}
            </div>
            <p className="mt-2 text-xs text-ink-mute">Each shoot is styled from the ShowPic editorial library.</p>
            {!isFlatlay && <StyleLibraryStrip className="mt-3" />}
            {mode === "custom" && (
              <div className="mt-3">
                <textarea
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value.slice(0, MAX_PROMPT))}
                  rows={4}
                  placeholder="Who is the model, where are they, what are they doing, what is the light like?"
                  className="w-full rounded-lg border border-line bg-white px-3 py-2 text-base text-ink placeholder:text-ink-mute focus:border-ink focus:outline-none sm:text-sm"
                />
                <div className="mt-1 flex justify-between gap-3 text-xs text-ink-mute">
                  <span>Don&apos;t describe the Apparel, it comes from your photo. Adults only.</span>
                  <span>
                    {customPrompt.length}/{MAX_PROMPT}
                  </span>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {EXAMPLES.map((ex) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => setCustomPrompt(ex)}
                      className="min-h-[44px] rounded-full bg-paper px-3 py-1 text-left text-xs text-ink-soft hover:text-ink lg:min-h-0"
                    >
                      {ex.length > 60 ? ex.slice(0, 60) + "…" : ex}
                    </button>
                  ))}
                </div>
                <p className="mt-2 text-xs text-ink-mute">
                  The preset still sets the image shape and credit price. Your text replaces its scene. Apparel
                  accuracy rules are still applied.
                </p>
              </div>
            )}
          </div>

          {!isFlatlay && lookOptions.data && (
            <LookSection
              look={look}
              setLook={setLook}
              options={lookOptions.data}
              brandModelChosen={!!modelId}
              customMode={mode === "custom"}
            />
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <Select
              label="Brand model"
              value={modelId}
              onChange={(e) => setModelId(e.target.value)}
            >
              <option value="">Any adult model</option>
              {models.data?.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </Select>
            <Select label="Images" value={count} onChange={(e) => setCount(Number(e.target.value))}>
              {[1, 2, 4, 6, 8].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </Select>
          </div>
        </Card>

        <Card className="h-fit space-y-4 p-4 sm:p-6">
          <h2 className="font-medium">Summary</h2>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-ink-soft">Prompt</dt>
              <dd className="text-right font-medium">{MODE_LABEL[mode]}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-soft">Credits held</dt>
              <dd className="font-medium">{cost}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-soft">Your balance</dt>
              <dd>{credits.data?.balance ?? "…"}</dd>
            </div>
          </dl>
          <p className="text-xs text-ink-mute">
            Unkept images are returned to your balance when you finalise the shoot. Each image gets free redos.
          </p>
          <ErrorNote error={create.error} />
          <Button
            className="w-full"
            loading={create.isPending}
            disabled={
              !Apparel ||
              !preset ||
              !modeOk ||
              (credits.data !== undefined && credits.data.balance < cost)
            }
            onClick={() => create.mutate()}
          >
            Start shoot
          </Button>
        </Card>
      </div>
    </>
  );
}

export default function NewShootPage() {
  return (
    <Suspense>
      <NewShootForm />
    </Suspense>
  );
}
