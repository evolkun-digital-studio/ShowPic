"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { Button, Card, ErrorNote, PageHeader, Select, Spinner } from "@/components/ui";
import {
  api,
  newIdempotencyKey,
  uploadFiles,
  type Look,
  type LookOptions,
  type ModelRefMode,
  type PromptMode,
  type ReferenceIn,
  type ReferenceRole,
} from "@/lib/api";

const MAX_PROMPT = 1000;
const MAX_NOTE = 300;
const MODES: [PromptMode, string, string][] = [
  ["realistic", "Realistic model (recommended)", "Our tested photo prompt: real skin, real light, natural poses."],
  ["custom", "Write your own", "Describe the scene, model and mood yourself."],
  ["reference", "Use references", "Upload photos of a model look, outfit or pose to copy the vibe."],
];
const MODE_LABEL: Record<PromptMode, string> = {
  realistic: "Realistic model",
  custom: "Write your own",
  reference: "Use references",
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
            A brand model is selected, so the person comes from its reference photos. Styling still applies.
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

// ---------------------------------------------------------------- reference images
const ACCEPT = ["image/jpeg", "image/png", "image/webp"];
const MAX_PER_ROLE = 3;
const MAX_TOTAL = 6;
type RefItem = { id: string; role: ReferenceRole; preview: string; key?: string; status: "uploading" | "done" | "error"; error?: string };
const REF_BOXES: { role: ReferenceRole; title: string; help: string }[] = [
  {
    role: "model",
    title: "Model look",
    help: "A photo of the kind of person you want. By default we create a new face with a similar look.",
  },
  {
    role: "outfit",
    title: "Outfit styling",
    help: "Outfits you like, e.g. a Pinterest look. We style the other pieces around your product.",
  },
  { role: "pose", title: "Pose & scene", help: "A pose or framing you want to copy." },
];

function ReferenceBox({
  title,
  help,
  items,
  canAdd,
  disabled,
  disabledNote,
  onAdd,
  onRemove,
  children,
}: {
  title: string;
  help: string;
  items: RefItem[];
  canAdd: number;
  disabled?: boolean;
  disabledNote?: string;
  onAdd: (files: File[]) => void;
  onRemove: (id: string) => void;
  children?: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const add = (list: FileList | null) => {
    const files = Array.from(list ?? []).filter((f) => ACCEPT.includes(f.type)).slice(0, canAdd);
    if (files.length) onAdd(files);
  };
  const full = canAdd <= 0;
  return (
    <div className={`rounded-lg border border-line p-3 ${disabled ? "opacity-50" : ""}`}>
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-sm font-medium">{title}</p>
        <span className="text-xs text-ink-mute">
          {items.length}/{MAX_PER_ROLE}
        </span>
      </div>
      <p className="mt-0.5 text-xs text-ink-soft">{disabled && disabledNote ? disabledNote : help}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {items.map((it) => (
          <div key={it.id} className="relative h-20 w-16 overflow-hidden rounded-md border border-line visual-card" title={it.error}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={it.preview} alt="" className={`h-full w-full object-cover ${it.status === "done" ? "" : "opacity-50"}`} />
            {it.status === "uploading" && (
              <span className="absolute inset-0 flex items-center justify-center text-ink">
                <Spinner />
              </span>
            )}
            {it.status === "error" && (
              <span className="absolute inset-x-0 bottom-0 bg-red-600/90 px-1 text-center text-[10px] text-white">failed</span>
            )}
            <button
              type="button"
              aria-label="Remove"
              onClick={() => onRemove(it.id)}
              className="group absolute right-0 top-0 flex h-11 w-11 items-start justify-end p-0.5 lg:right-0.5 lg:top-0.5 lg:h-5 lg:w-5 lg:p-0"
            >
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-black/60 text-xs leading-none text-white group-hover:bg-black">
                ×
              </span>
            </button>
          </div>
        ))}
        {!full && !disabled && (
          <button
            type="button"
            onClick={() => input.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(false);
              add(e.dataTransfer.files);
            }}
            className={`flex h-20 min-w-16 flex-1 items-center justify-center rounded-md border border-dashed px-2 text-center text-xs transition ${
              over ? "border-ink bg-paper text-ink" : "border-line text-ink-mute hover:border-ink-mute"
            }`}
          >
            Drop or click to add
          </button>
        )}
        <input
          ref={input}
          type="file"
          accept={ACCEPT.join(",")}
          multiple
          hidden
          onChange={(e) => {
            add(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {children}
    </div>
  );
}

function ReferencesSection({
  items,
  setItems,
  modelMode,
  setModelMode,
  consent,
  setConsent,
  brandModelChosen,
  isFlatlay,
  note,
  setNote,
}: {
  items: RefItem[];
  setItems: Dispatch<SetStateAction<RefItem[]>>;
  note: string;
  setNote: (n: string) => void;
  modelMode: ModelRefMode;
  setModelMode: (m: ModelRefMode) => void;
  consent: boolean;
  setConsent: (c: boolean) => void;
  brandModelChosen: boolean;
  isFlatlay: boolean;
}) {
  const qc = useQueryClient();
  const [saveName, setSaveName] = useState<string | null>(null);
  const boxes = REF_BOXES.filter((b) => !isFlatlay || b.role !== "model"); // flat lays have no model
  const visible = items.filter((it) => boxes.some((b) => b.role === it.role));
  const modelKeys = items.filter((it) => it.role === "model" && it.key).map((it) => it.key!);
  const saveModel = useMutation({
    mutationFn: (name: string) =>
      api.createBrandModel({ name, reference_keys: modelKeys, attributes: {}, real_person: true, consent_confirmed: true }),
    onSuccess: () => {
      setSaveName(null);
      qc.invalidateQueries({ queryKey: ["brand-models"] });
    },
  });

  const patch = (id: string, p: Partial<RefItem>) => setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...p } : x)));
  const add = (role: ReferenceRole, files: File[]) => {
    const added = files.map((f) => ({ id: newIdempotencyKey(), role, preview: URL.createObjectURL(f), status: "uploading" as const }));
    setItems((xs) => [...xs, ...added]);
    // Upload as soon as files are picked, one request per file so each thumbnail has its own spinner
    added.forEach((it, i) =>
      uploadFiles([files[i]])
        .then(([key]) => patch(it.id, { key, status: "done" }))
        .catch((e: unknown) => patch(it.id, { status: "error", error: e instanceof Error ? e.message : "Upload failed" })),
    );
  };
  const remove = (id: string) =>
    setItems((xs) => {
      const it = xs.find((x) => x.id === id);
      if (it) URL.revokeObjectURL(it.preview);
      return xs.filter((x) => x.id !== id);
    });

  return (
    <div className="space-y-3">
      <div className={`grid gap-3 ${boxes.length > 2 ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
        {boxes.map((b) => {
          const mine = items.filter((it) => it.role === b.role);
          const disabled = b.role === "model" && brandModelChosen;
          return (
            <ReferenceBox
              key={b.role}
              title={b.title}
              help={b.help}
              items={mine}
              canAdd={Math.min(MAX_PER_ROLE - mine.length, MAX_TOTAL - visible.length)}
              disabled={disabled}
              disabledNote="Use a brand model OR model references"
              onAdd={(files) => add(b.role, files)}
              onRemove={remove}
            >
              {b.role === "model" && !disabled && (
                <div className="mt-3 space-y-1.5 text-xs">
                  {(
                    [
                      ["inspiration", "Similar look, new face"],
                      ["same_person", "This exact person (needs their consent)"],
                    ] as const
                  ).map(([value, label]) => (
                    <label key={value} className="flex min-h-[44px] items-center gap-2 lg:min-h-0">
                      <input
                        type="radio"
                        name="model-ref-mode"
                        checked={modelMode === value}
                        onChange={() => setModelMode(value)}
                        className="accent-black"
                      />
                      {label}
                    </label>
                  ))}
                  {modelMode === "same_person" && (
                    <label className="flex items-start gap-2 rounded-md bg-amber-50 p-2 text-amber-900">
                      <input
                        type="checkbox"
                        required
                        checked={consent}
                        onChange={(e) => setConsent(e.target.checked)}
                        className="mt-0.5 accent-black"
                      />
                      I have this person&apos;s written consent to use their likeness.
                    </label>
                  )}
                  {modelMode === "same_person" && consent && modelKeys.length > 0 && (
                    <div className="pt-1">
                      {saveName === null ? (
                        <button type="button" onClick={() => setSaveName("")} className="min-h-[44px] text-ink underline hover:no-underline lg:min-h-0">
                          Save as brand model
                        </button>
                      ) : (
                        <div className="flex gap-1.5">
                          <input
                            value={saveName}
                            onChange={(e) => setSaveName(e.target.value.slice(0, 200))}
                            placeholder="Model name"
                            className="min-h-[44px] min-w-0 flex-1 rounded-md border border-line px-2 py-1 text-base focus:border-ink focus:outline-none sm:text-xs lg:min-h-0"
                          />
                          <button
                            type="button"
                            disabled={!saveName.trim() || saveModel.isPending}
                            onClick={() => saveModel.mutate(saveName.trim())}
                            className="min-h-[44px] rounded-md bg-ink px-3 py-1 text-white disabled:opacity-50 lg:min-h-0 lg:px-2"
                          >
                            Save
                          </button>
                        </div>
                      )}
                      {saveModel.isSuccess && <p className="mt-1 text-green-700">Saved as brand model “{saveModel.data.name}”.</p>}
                      <ErrorNote error={saveModel.error} />
                    </div>
                  )}
                </div>
              )}
            </ReferenceBox>
          );
        })}
      </div>
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium">Anything to change? (optional)</span>
        <input
          value={note}
          onChange={(e) => setNote(e.target.value.slice(0, MAX_NOTE))}
          placeholder="e.g. same vibe but in daylight"
          className="min-h-[44px] w-full rounded-lg border border-line bg-white px-3 py-2 text-base text-ink placeholder:text-ink-mute focus:border-ink focus:outline-none sm:text-sm lg:min-h-0"
        />
        <span className="mt-1 flex justify-between gap-3 text-xs text-ink-mute">
          <span>References add input images, so each image may cost slightly more.</span>
          <span>
            {note.length}/{MAX_NOTE}
          </span>
        </span>
      </label>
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
  const [refItems, setRefItems] = useState<RefItem[]>([]);
  const [modelMode, setModelMode] = useState<ModelRefMode>("inspiration");
  const [consent, setConsent] = useState(false);
  const [refNote, setRefNote] = useState("");
  // One key per form session: a double-click or a retried request can never create two shoots
  const [idemKey] = useState(newIdempotencyKey);

  const Apparel = ready.find((g) => g.id === (ApparelId || ready[0]?.id));
  const preset = presets.data?.find((p) => p.id === (presetId || presets.data?.[0]?.id));
  const cost = (preset?.credits_per_image ?? 1) * count;
  const isFlatlay = preset?.kind === "flatlay";
  // Every panel keeps its state when switching modes; only the selected mode's data is sent.
  // Model references are hidden (and not sent) on flat lays. In reference mode a brand model and model
  // references are exclusive; if both were picked (e.g. across mode switches) the model references win.
  const isRef = mode === "reference";
  const hasModelRefs = !isFlatlay && refItems.some((it) => it.role === "model");
  const sentRefs = refItems.filter((it) => it.role !== "model" || !isFlatlay);
  const references: ReferenceIn[] = sentRefs.filter((it) => it.key).map((it) => ({ key: it.key!, role: it.role }));
  const refsUploading = sentRefs.some((it) => it.status === "uploading");
  const needsConsent = modelMode === "same_person" && references.some((r) => r.role === "model") && !consent;
  const modeOk =
    mode === "realistic" ||
    (mode === "custom" && customPrompt.trim().length >= 10) ||
    (isRef && references.length > 0 && !refsUploading && !needsConsent);

  const create = useMutation({
    mutationFn: () =>
      api.createShoot(
        {
          Apparel_id: Apparel!.id,
          preset_id: preset!.id,
          brand_model_id: isRef && hasModelRefs ? null : modelId || null,
          num_images: count,
          prompt_mode: mode,
          custom_prompt: mode === "custom" ? customPrompt.trim() : null,
          look: isFlatlay || isRef ? DEFAULT_LOOK : look, // flat lays have no model; references define the look
          ...(isRef && {
            references,
            reference_note: refNote.trim() || null,
            model_ref_mode: modelMode,
            consent_confirmed: modelMode === "same_person" && consent,
          }),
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
            <div className="grid gap-3 sm:grid-cols-3">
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
            {isRef && (
              <div className="mt-3">
                <ReferencesSection
                  items={refItems}
                  setItems={setRefItems}
                  modelMode={modelMode}
                  setModelMode={setModelMode}
                  consent={consent}
                  setConsent={setConsent}
                  brandModelChosen={!!modelId && !hasModelRefs}
                  isFlatlay={isFlatlay}
                  note={refNote}
                  setNote={setRefNote}
                />
              </div>
            )}
          </div>

          {!isRef && !isFlatlay && lookOptions.data && (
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
              value={isRef && hasModelRefs ? "" : modelId}
              disabled={isRef && hasModelRefs}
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
          {isRef && (hasModelRefs || modelId) && (
            <p className="-mt-3 text-xs text-ink-mute">Use a brand model OR model references.</p>
          )}
        </Card>

        <Card className="h-fit space-y-4 p-4 sm:p-6">
          <h2 className="font-medium">Summary</h2>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-ink-soft">Prompt</dt>
              <dd className="text-right font-medium">
                {MODE_LABEL[mode]}
                {isRef && ` (${references.length} image${references.length === 1 ? "" : "s"})`}
              </dd>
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
          {isRef && refsUploading && <p className="text-xs text-ink-mute">Waiting for reference uploads to finish…</p>}
          {isRef && references.length === 0 && !refsUploading && (
            <p className="text-xs text-ink-mute">Add at least one reference image.</p>
          )}
          {isRef && needsConsent && <p className="text-xs text-amber-800">Confirm the model&apos;s consent, or choose “Similar look, new face”.</p>}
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
