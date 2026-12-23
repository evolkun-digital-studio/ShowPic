import { useMemo, useState, type Dispatch, type SetStateAction } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { router } from "expo-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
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
import { useBrandModels, useCredits, useGarments, useLookOptions, usePresets } from "@/lib/queries";
import { C, F, R, useLayout } from "@/lib/theme";
import { DetailScaffold } from "@/components/Scaffold";
import { PhotoStrip, RemoteImage, usePhotoPicker, type ThumbState } from "@/components/Media";
import { Select, type Option } from "@/components/Sheet";
import {
  Button,
  Card,
  Check,
  Empty,
  ErrorNote,
  Eyebrow,
  Field,
  FieldLabel,
  Grid,
  haptic,
  Icon,
  IconButton,
  Note,
  Pill,
  Press,
  Radio,
  Row,
  SectionTitle,
  Skeleton,
  T,
  type IconName,
} from "@/components/ui";

const MAX_PROMPT = 1000;
const MAX_NOTE = 300;
const MODES: [PromptMode, string, string, IconName][] = [
  ["realistic", "Realistic model", "Our tested photo prompt: real skin, real light, natural poses.", "aperture"],
  ["custom", "Write your own", "Describe the scene, model and mood yourself.", "sliders"],
  ["reference", "Use references", "Upload photos of a model look, outfit or pose to copy the vibe.", "image"],
];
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
const COUNTS = [1, 2, 4, 6, 8];

// ---------------------------------------------------------------------------------------- references
const MAX_PER_ROLE = 3;
const MAX_TOTAL = 6;
type RefItem = { id: string; role: ReferenceRole; preview: string; key?: string; status: "uploading" | "done" | "error"; error?: string };
const REF_BOXES: { role: ReferenceRole; title: string; help: string }[] = [
  { role: "model", title: "Model look", help: "The kind of person you want. By default we create a new face with a similar look." },
  { role: "outfit", title: "Outfit styling", help: "Outfits you like, e.g. a Pinterest look. We style the other pieces around your product." },
  { role: "pose", title: "Pose & scene", help: "A pose or framing you want to copy." },
];

export function NewShoot({ initialGarment }: { initialGarment?: string }) {
  const qc = useQueryClient();
  const { isWide } = useLayout();
  const garments = useGarments();
  const presets = usePresets();
  const models = useBrandModels();
  const credits = useCredits();
  const lookOptions = useLookOptions();

  const ready = useMemo(() => garments.data?.filter((g) => g.status === "ready") ?? [], [garments.data]);
  const [garmentId, setGarmentId] = useState(initialGarment ?? "");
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
  // One key per form session: a double tap or a retried request can never create two shoots
  const [idemKey] = useState(newIdempotencyKey);

  const garment = ready.find((g) => g.id === (garmentId || ready[0]?.id));
  const preset = presets.data?.find((p) => p.id === (presetId || presets.data?.[0]?.id));
  const cost = (preset?.credits_per_image ?? 1) * count;
  const isFlatlay = preset?.kind === "flatlay";
  // Same rules as the web: every panel keeps its state across mode switches; only the selected mode's
  // data is sent. Model references are hidden (and not sent) on flat lays. In reference mode a brand
  // model and model references are exclusive; if both were picked the model references win.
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
  const balance = credits.data?.balance;
  const short = balance !== undefined && balance < cost;

  const create = useMutation({
    mutationFn: () =>
      api.createShoot(
        {
          garment_id: garment!.id,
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
      haptic.success();
      void qc.invalidateQueries({ queryKey: ["credits"] });
      void qc.invalidateQueries({ queryKey: ["shoots"] });
      qc.setQueryData(["shoot", s.id], s);
      router.replace(`/shoots/${s.id}`);
    },
    onError: () => haptic.error(),
  });

  // The first thing still blocking "Start", shown under the cost in the dock.
  const blockers: string[] = [];
  if (!garment) blockers.push("Add a garment first");
  if (mode === "custom" && customPrompt.trim().length < 10) blockers.push("Describe the scene");
  if (isRef && refsUploading) blockers.push("Uploading…");
  if (isRef && references.length === 0 && !refsUploading) blockers.push("Add a reference");
  if (isRef && needsConsent) blockers.push("Confirm consent");
  if (short) blockers.push("Not enough credits");

  const modelOptions: Option[] = [
    { value: "", label: "Any adult model", hint: "A different person each time" },
    ...(models.data ?? []).map((m) => ({ value: m.id, label: m.name })),
  ];

  return (
    <DetailScaffold
      title="New shoot"
      dock={
        <>
          <View style={{ flex: 1 }}>
            <Row gap={6}>
              <Icon name="zap" size={14} color={C.red} />
              <Text style={{ fontFamily: F.bold, fontSize: 18, color: C.white }}>{cost}</Text>
              <T v="caption">{`/ ${balance ?? "…"}`}</T>
            </Row>
            {blockers[0] && (
              <T v="caption" numberOfLines={1} style={{ color: C.red }}>
                {blockers[0]}
              </T>
            )}
          </View>
          <Button
            title="Start"
            icon="aperture"
            loading={create.isPending}
            disabled={!garment || !preset || !modeOk || short}
            onPress={() => create.mutate()}
          />
        </>
      }
    >
      <View style={{ gap: 32 }}>
        {/* 01 Garment */}
        <View>
          <SectionTitle index="01" title="Garment" />
          {garments.isLoading && <Skeleton style={{ height: 170 }} />}
          {!garments.isLoading && ready.length === 0 && (
            <Empty
              icon="tag"
              title="No ready garments"
              action={<Button title="Go back" kind="glass" onPress={() => router.back()} />}
            />
          )}
          {ready.length > 0 && (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 12, paddingRight: 8 }}>
              {ready.map((g) => {
                const on = g.id === garment?.id;
                return (
                  <Press key={g.id} onPress={() => setGarmentId(g.id)} accessibilityState={{ selected: on }} accessibilityLabel={g.name}>
                    <View style={[styles.garment, on && styles.garmentOn]}>
                      <RemoteImage uri={g.clean_url ?? g.image_url} cacheKey={`g-${g.id}-${g.clean_url ? "c" : "s"}`} style={{ width: 112, height: 140 }} />
                      <View style={{ padding: 9 }}>
                        <T v="label" numberOfLines={1}>
                          {g.name}
                        </T>
                      </View>
                      {on && (
                        <View style={styles.tick}>
                          <Icon name="check" size={12} color={C.white} />
                        </View>
                      )}
                    </View>
                  </Press>
                );
              })}
            </ScrollView>
          )}
        </View>

        {/* 02 Preset */}
        <View>
          <SectionTitle index="02" title="Preset" />
          {presets.isLoading && <Skeleton style={{ height: 110 }} />}
          <ErrorNote error={presets.error} />
          {presets.data && (
            <Grid
              items={presets.data}
              min={240}
              max={3}
              gap={12}
              keyOf={(p) => p.id}
              render={(p) => (
                <Card onPress={() => setPresetId(p.id)} selected={preset?.id === p.id}>
                  <Row style={{ justifyContent: "space-between" }}>
                    <T v="heading" style={{ flexShrink: 1 }}>{p.name}</T>
                    <T v="caption">{[p.params.aspect, `${p.credits_per_image} cr`].filter(Boolean).join(" · ")}</T>
                  </Row>
                </Card>
              )}
            />
          )}
        </View>

        {/* 03 Direction */}
        <View>
          <SectionTitle index="03" title="Direction" />
          <Grid
            items={MODES}
            min={200}
            max={3}
            gap={12}
            keyOf={(m) => m[0]}
            render={([value, title, , icon]) => (
              <Card onPress={() => setMode(value)} selected={mode === value}>
                <Row gap={10}>
                  <Icon name={icon} size={16} color={mode === value ? C.red : C.soft} />
                  <T v="heading">{title}</T>
                </Row>
              </Card>
            )}
          />
          {mode === "custom" && (
            <View style={{ marginTop: 16, gap: 12 }}>
              <Field
                multiline
                value={customPrompt}
                onChangeText={(v) => setCustomPrompt(v.slice(0, MAX_PROMPT))}
                placeholder="Describe the scene and the model"
                accessibilityLabel="Scene"
              />
              <Press onPress={() => setCustomPrompt(EXAMPLES[Math.floor(Math.random() * EXAMPLES.length)])} style={{ alignSelf: "flex-start" }}>
                <Row gap={6}>
                  <Icon name="shuffle" size={13} color={C.red} />
                  <T v="caption" style={{ color: C.soft }}>
                    Example
                  </T>
                </Row>
              </Press>
            </View>
          )}
          {isRef && (
            <View style={{ marginTop: 16 }}>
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
            </View>
          )}
        </View>

        {/* 04 Look */}
        {!isRef && !isFlatlay && lookOptions.data && (
          <LookSection
            look={look}
            setLook={setLook}
            options={lookOptions.data}
            brandModelChosen={!!modelId}
            customMode={mode === "custom"}
          />
        )}

        {/* 05 Cast & quantity */}
        <View>
          <SectionTitle index={!isRef && !isFlatlay ? "05" : "04"} title="Cast" />
          <View style={{ flexDirection: isWide ? "row" : "column", gap: 18 }}>
            <View style={{ flex: isWide ? 1 : undefined }}>
              <Select
                label="Model"
                value={isRef && hasModelRefs ? "" : modelId}
                options={modelOptions}
                onChange={setModelId}
                disabled={isRef && hasModelRefs}
              />
            </View>
            <View style={{ flex: isWide ? 1 : undefined }}>
              <FieldLabel>Images</FieldLabel>
              <Row gap={8}>
                {COUNTS.map((n) => (
                  <Pill key={n} label={String(n)} selected={count === n} onPress={() => setCount(n)} style={{ flex: 1, justifyContent: "center", height: 44 }} />
                ))}
              </Row>
            </View>
          </View>
        </View>

        <ErrorNote error={create.error} />
      </View>
    </DetailScaffold>
  );
}

// ---------------------------------------------------------------------------------------- look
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
  // Fields filled by "Surprise me" (not by the user) are re-rolled on the next tap
  const [surprised, setSurprised] = useState<Set<string>>(new Set());
  const update = (patch: Partial<Look>) => {
    setLook({ ...look, ...patch });
    setSurprised((prev) => new Set([...prev].filter((k) => !(k in patch))));
  };
  const surprise = () => {
    const styles = options.style.filter((o) => o.value !== "auto" && o.value !== look.style);
    const next: Look = { ...look, style: styles.length ? pick(styles).value : look.style };
    const filled = new Set(surprised);
    if (!brandModelChosen) {
      for (const f of SURPRISE_FIELDS) {
        if (look[f] !== "any" && !surprised.has(f)) continue; // the user's own choice stays
        const choices = options[f].filter((o) => !SURPRISE_SKIP.includes(o.value));
        if (choices.length) next[f] = pick(choices).value;
        filled.add(f);
      }
    }
    haptic.press();
    setLook(next);
    setSurprised(filled);
  };
  const toggleExtra = (v: string) =>
    update({ extras: look.extras.includes(v) ? look.extras.filter((e) => e !== v) : [...look.extras, v] });

  return (
    <View>
      <SectionTitle
        index="04"
        title="Look"
        right={
          <Row gap={4}>
            <IconButton
              icon="rotate-ccw"
              label="Reset look"
              size={36}
              onPress={() => {
                setLook(DEFAULT_LOOK);
                setSurprised(new Set());
              }}
            />
            <Button title="Surprise" kind="glass" icon="shuffle" compact onPress={surprise} />
          </Row>
        }
      />
      <Card>
        <View style={{ gap: 22 }}>
          <View>
            <FieldLabel>Style</FieldLabel>
            <Row gap={8} wrap>
              {options.style.map((o) => (
                <Pill key={o.value} label={o.label} selected={look.style === o.value} onPress={() => update({ style: o.value })} />
              ))}
            </Row>
          </View>

          <View style={{ gap: 14 }}>
            <Eyebrow>{brandModelChosen ? "Model · from brand model" : "Model"}</Eyebrow>
            <Grid
              items={MODEL_SELECTS}
              min={150}
              max={3}
              gap={12}
              keyOf={(m) => m[0]}
              render={([field, label]) => (
                <Select
                  label={label}
                  value={look[field]}
                  disabled={brandModelChosen}
                  options={options[field].map((o) => ({ value: o.value, label: o.label }))}
                  onChange={(v) => update({ [field]: v } as Partial<Look>)}
                />
              )}
            />
          </View>

          <View>
            <FieldLabel>Skin tone</FieldLabel>
            <Row gap={8} wrap>
              {options.skin_tone.map((o) => (
                <Pill
                  key={o.value}
                  label={o.label}
                  selected={look.skin_tone === o.value}
                  disabled={brandModelChosen}
                  onPress={() => update({ skin_tone: o.value })}
                  leading={
                    o.swatch ? (
                      <View style={{ width: 14, height: 14, borderRadius: 7, backgroundColor: o.swatch, borderWidth: 1, borderColor: "rgba(0,0,0,0.25)" }} />
                    ) : undefined
                  }
                />
              ))}
            </Row>
          </View>

          <View>
            <FieldLabel right={<T v="caption">{`${look.extras.length}/${options.max_extras}`}</T>}>Extras</FieldLabel>
            <Row gap={8} wrap>
              {options.extras.map((o) => {
                const on = look.extras.includes(o.value);
                return (
                  <Pill
                    key={o.value}
                    label={o.label}
                    selected={on}
                    disabled={brandModelChosen || (!on && look.extras.length >= options.max_extras)}
                    onPress={() => toggleExtra(o.value)}
                  />
                );
              })}
            </Row>
          </View>

          <Check
            label="New person each image"
            checked={look.vary_model}
            disabled={brandModelChosen}
            onChange={(v) => update({ vary_model: v })}
          />
        </View>
      </Card>
    </View>
  );
}

// ---------------------------------------------------------------------------------------- references UI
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
  const pickPhotos = usePhotoPicker();
  const [saveName, setSaveName] = useState<string | null>(null);
  const boxes = REF_BOXES.filter((b) => !isFlatlay || b.role !== "model"); // flat lays have no model
  const visible = items.filter((it) => boxes.some((b) => b.role === it.role));
  const modelKeys = items.filter((it) => it.role === "model" && it.key).map((it) => it.key!);
  const saveModel = useMutation({
    mutationFn: (name: string) =>
      api.createBrandModel({ name, reference_keys: modelKeys, attributes: {}, real_person: true, consent_confirmed: true }),
    onSuccess: () => {
      haptic.success();
      setSaveName(null);
      void qc.invalidateQueries({ queryKey: ["brand-models"] });
    },
  });

  const patch = (id: string, p: Partial<RefItem>) => setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...p } : x)));
  const add = async (role: ReferenceRole, max: number) => {
    const picked = await pickPhotos(max);
    if (!picked.length) return;
    const added: RefItem[] = picked.map((p) => ({ id: newIdempotencyKey(), role, preview: p.uri, status: "uploading" }));
    setItems((xs) => [...xs, ...added]);
    // Upload as soon as photos are picked, one request per photo so each thumbnail has its own spinner
    added.forEach((it, i) =>
      uploadFiles([picked[i]])
        .then(([key]) => patch(it.id, { key, status: "done" }))
        .catch((e: unknown) => patch(it.id, { status: "error", error: e instanceof Error ? e.message : "Upload failed" })),
    );
  };
  const remove = (id: string) => setItems((xs) => xs.filter((x) => x.id !== id));

  return (
    <View style={{ gap: 12 }}>
      <Grid
        items={boxes}
        min={260}
        max={3}
        gap={12}
        keyOf={(b) => b.role}
        render={(b) => {
          const mine = items.filter((it) => it.role === b.role);
          const disabled = b.role === "model" && brandModelChosen;
          const canAdd = Math.min(MAX_PER_ROLE - mine.length, MAX_TOTAL - visible.length);
          const states: Record<string, ThumbState> = Object.fromEntries(mine.map((m) => [m.id, m.status]));
          return (
            <Card style={disabled ? { opacity: 0.55 } : undefined}>
              <Row style={{ justifyContent: "space-between", marginBottom: 12 }}>
                <T v="heading">{b.title}</T>
                <T v="caption">{disabled ? "brand model set" : `${mine.length}/${MAX_PER_ROLE}`}</T>
              </Row>
              <PhotoStrip
                photos={mine.map((m) => ({ id: m.id, uri: m.preview }))}
                states={states}
                max={mine.length + Math.max(0, canAdd)}
                disabled={disabled || canAdd <= 0}
                onAdd={() => void add(b.role, canAdd)}
                onRemove={remove}
                addLabel="Add"
              />
              {b.role === "model" && !disabled && (
                <View style={{ marginTop: 12, gap: 2 }}>
                  <Radio label="New face, similar look" selected={modelMode === "inspiration"} onPress={() => setModelMode("inspiration")} />
                  <Radio label="This exact person" selected={modelMode === "same_person"} onPress={() => setModelMode("same_person")} />
                  {modelMode === "same_person" && (
                    <Check label="I have their written consent" checked={consent} onChange={setConsent} tone="warn" />
                  )}
                  {modelMode === "same_person" && consent && modelKeys.length > 0 && (
                    <View style={{ marginTop: 8, gap: 8 }}>
                      {saveName === null ? (
                        <Button title="Save as model" kind="ghost" compact icon="users" onPress={() => setSaveName("")} style={{ alignSelf: "flex-start" }} />
                      ) : (
                        <Row gap={8}>
                          <Field
                            value={saveName}
                            onChangeText={(v) => setSaveName(v.slice(0, 200))}
                            placeholder="Model name"
                            containerStyle={{ flex: 1 }}
                            autoFocus
                          />
                          <Button
                            title="Save"
                            compact
                            style={{ height: 50 }}
                            disabled={!saveName.trim()}
                            loading={saveModel.isPending}
                            onPress={() => saveModel.mutate(saveName.trim())}
                          />
                        </Row>
                      )}
                      {saveModel.isSuccess && <Note tone="good" icon="check">{`Saved “${saveModel.data.name}”`}</Note>}
                      <ErrorNote error={saveModel.error} />
                    </View>
                  )}
                </View>
              )}
            </Card>
          );
        }}
      />
      {items.some((it) => it.status === "error") && (
        <Note tone="bad" icon="alert-triangle">
          Upload failed. Remove and retry.
        </Note>
      )}
      <Field
        value={note}
        onChangeText={(v) => setNote(v.slice(0, MAX_NOTE))}
        placeholder="Note (optional)"
        accessibilityLabel="Note"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  garment: {
    width: 114,
    borderRadius: R.md,
    overflow: "hidden",
    backgroundColor: C.fill,
    borderWidth: 1,
    borderColor: C.line,
  },
  garmentOn: { borderColor: C.red, borderWidth: 1.5 },
  tick: {
    position: "absolute",
    top: 8,
    right: 8,
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: C.red,
    alignItems: "center",
    justifyContent: "center",
  },
});
