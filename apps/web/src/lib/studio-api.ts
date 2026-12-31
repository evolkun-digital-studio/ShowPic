// Studio-screen client. Every action takes an explicit mode:
//   "live" - the real FastAPI back end; requires an authenticated session (StudioAuthError otherwise)
//   "demo" - an in-browser sample flow with canned images (MOCK_RESULTS); only via an explicit demo entry point
// A missing or expired token NEVER falls back to demo (see studio-mode.ts).
import { API_URL, api, newIdempotencyKey, uploadFiles, type RedoReason, type Shoot } from "@/lib/api";
import { session } from "@/lib/session";
import { isDemoId, readPath, shootPath, uploadPath, type StudioMode } from "@/lib/studio-mode";
import { ANGLES, MOCK_MODELS, MOCK_RESULTS, POSES, toBackendCategory } from "@/config/studio";
import { lockedShootBody, type ReferenceCompatibility } from "@/lib/locked-shoot";
import { modelShootBody, type ModelCollection, type ModelIdentity } from "@/lib/model-shoot";
import type {
  AiModel, ApparelCategory, ApparelCheck, Scene, ShootRequest, ShootResult, ShotImage, UploadedApparel,
} from "@/lib/types";

const isLive = () => session.getStatus() === "authenticated";
const isMock = isDemoId;
const MOCK_KEY = "showpic_mock_shoots";
const MOCK_DELAY_MS = 2500;

type MockShoot = ShootRequest & { id: string; createdAt: number; images: ShotImage[] };

function readMocks(): Record<string, MockShoot> {
  try {
    return JSON.parse(window.sessionStorage.getItem(MOCK_KEY) || "{}");
  } catch {
    return {};
  }
}
function writeMock(s: MockShoot) {
  window.sessionStorage.setItem(MOCK_KEY, JSON.stringify({ ...readMocks(), [s.id]: s }));
}
const rid = () => Math.random().toString(36).slice(2, 10);

export type StyleReference = { styleId: string; name: string; gender: string; previewUrl: string };

/** The library photographs behind the picker tiles. Live sessions only: the demo flow has no token and the
 *  previews are not public. One object URL per entry, released by revokeStyleReferences(). */
export async function getStyleReferences(): Promise<StyleReference[]> {
  if (!isLive()) return [];
  const entries = await api.styleLibrary();
  const out = await Promise.all(entries.map(async (e) => {
    try {
      return { styleId: e.id, name: e.name, gender: e.subject_gender, previewUrl: await api.styleReferencePreview(e.preview_url) };
    } catch {
      return { styleId: e.id, name: e.name, gender: e.subject_gender, previewUrl: "" };
    }
  }));
  return out.filter((r): r is StyleReference => r !== null);
}

export function revokeStyleReferences(refs: StyleReference[] | undefined): void {
  refs?.forEach((r) => URL.revokeObjectURL(r.previewUrl));
}

export async function getCredits(): Promise<number> {
  if (!isLive()) return 0;
  return (await api.credits()).balance;
}

export async function getModels(): Promise<AiModel[]> {
  if (!isLive()) return MOCK_MODELS;
  try {
    const models = (await api.brandModels())
      .filter((m) => m.reference_urls[0])
      .map((m) => ({ id: m.id, name: m.name, thumbnailUrl: m.reference_urls[0] }));
    // Fill the 8-slot grid with demo models when the workspace has fewer of its own.
    return [...models, ...MOCK_MODELS].slice(0, Math.max(8, models.length));
  } catch {
    return MOCK_MODELS;
  }
}

export async function uploadApparel(file: File, category: ApparelCategory | null, mode: StudioMode, back?: File | null): Promise<UploadedApparel> {
  const backendCategory = toBackendCategory(category); // no choice, no upload: never a silent "top"
  const chosen = category as ApparelCategory;
  const name = file.name.replace(/\.[^.]+$/, "") || "Apparel";
  const path = uploadPath(mode, session.getStatus()); // throws StudioAuthError when live without a session
  const localUrl = URL.createObjectURL(file);
  if (path === "demo") return { id: `mock-apparel-${rid()}`, url: localUrl, category: chosen, name };
  const keys = await uploadFiles(back ? [file, back] : [file]);
  const g = await api.createApparel({ name, category: backendCategory, source_keys: keys });
  return { id: g.id, url: g.image_url ?? localUrl, category: chosen, name: g.name };
}

/** Longest we wait for the garment check before giving up (the server also ends stuck checks after 10 min). */
const APPAREL_CHECK_TIMEOUT_MS = 120_000;

/** Resolves once the server has analysed the upload (status ready or rejected). Demo uploads resolve at once.
 *  Throws if the check does not finish in time, so the upload screen never waits forever. */
export async function waitForApparel(id: string, signal?: AbortSignal): Promise<ApparelCheck> {
  if (isMock(id)) {
    await new Promise((r) => setTimeout(r, 1400));
    return { status: "ready", issues: [], warnings: [] };
  }
  const deadline = Date.now() + APPAREL_CHECK_TIMEOUT_MS;
  let delay = 1000;
  for (;;) {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const g = await api.Apparel(id);
    if (g.status === "ready" || g.status === "rejected") {
      const q = g.input_quality ?? {};
      return { status: g.status, issues: q.issues ?? [], warnings: q.warnings ?? [] };
    }
    if (Date.now() + delay > deadline) {
      throw new Error("Reading your garment is taking too long. Please try again in a moment.");
    }
    await new Promise((r) => setTimeout(r, delay));
    delay = Math.min(delay * 1.5, 4000);
  }
}

/** The brand's confirmed garment details: hard rules in every prompt and accuracy check. */
export type ApparelDetails = { colour_names: string[]; material?: string; pattern?: string; must_keep: string[]; notes?: string };

/** Saves the confirmed details (POST /v1/Apparels/{id}/confirm). Demo uploads have nothing to save. */
export async function confirmApparelDetails(id: string, details: ApparelDetails): Promise<void> {
  if (isMock(id)) return;
  await api.confirmApparel(id, details);
}

/** Runs the input checks again on a rejected upload without uploading it again (POST /v1/Apparels/{id}/reanalyse),
 *  then waits for the new result. */
export async function recheckApparel(id: string): Promise<ApparelCheck> {
  if (isMock(id)) return { status: "ready", issues: [], warnings: [] };
  await api.reanalyse(id);
  return waitForApparel(id);
}

export async function createShoot(req: ShootRequest, mode: StudioMode): Promise<{ shootId: string; status: string }> {
  // throws StudioAuthError (live without a session) or StudioModeError (real garment in demo, demo garment live)
  if (shootPath(mode, session.getStatus(), req.apparelId) === "live") {
    const presets = await api.presets();
    const want = req.scene.toLowerCase().replace("é", "e");
    const preset =
      presets.find((p) => p.slug === req.presetSlug) ??
      presets.find((p) => `${p.slug} ${p.name}`.toLowerCase().includes(want)) ??
      presets.find((p) => p.kind !== "flatlay") ??
      presets[0];
    if (!preset) throw new Error("No scene presets are set up on the server.");
    // Reference-locked: the library photo is the model and the scene; only the garment changes
    const s = await api.createShoot(
      lockedShootBody({ apparelId: req.apparelId, presetId: preset.id, styleId: req.styleId, shots: req.shots }),
      newIdempotencyKey(),
    );
    return { shootId: s.id, status: s.status };
  }
  const id = `mock-${rid()}`;
  const images = Array.from({ length: req.shots }, (_, i) => ({
    id: `${id}-${i}`,
    url: MOCK_RESULTS[i % MOCK_RESULTS.length],
    pose: req.pose ?? POSES[i % POSES.length],
    angle: ANGLES[i % ANGLES.length],
    scene: req.scene,
  }));
  writeMock({ ...req, id, createdAt: Date.now(), images });
  return { shootId: id, status: "processing" };
}

/** The approved models of one collection with their photo (object URLs: revoke them with revokeModels). */
export async function getModelIdentities(collection: ModelCollection): Promise<(ModelIdentity & { photo: string })[]> {
  const models = await api.modelIdentities(collection);
  return Promise.all(models.map(async (m) => ({ ...m, photo: await api.styleReferencePreview(m.thumbnail_url).catch(() => "") })));
}
export const revokeModels = (models: { photo: string }[] | undefined) =>
  models?.forEach((m) => { if (m.photo) URL.revokeObjectURL(m.photo); });

/** Shoot Option 2. Live only: there is no sample version of it. The key makes a double click one shoot. */
export async function createModelShoot(
  req: { apparelId: string; modelId: string; styleId: string; presetSlug: string; shots: number }, idempotencyKey: string,
): Promise<string> {
  const preset = (await api.presets()).find((p) => p.slug === req.presetSlug);
  if (!preset) throw new Error("This photo is not set up on the server.");
  return (await api.createShoot(modelShootBody({ ...req, presetId: preset.id }), idempotencyKey)).id;
}

function fromLive(s: Shoot, apparel: { name: string; url: string | null; category: string }): ShootResult {
  const scene = (["Studio", "Street", "Beach", "Café", "Runway"] as Scene[]).find((sc) =>
    (s.preset_name ?? "").toLowerCase().includes(sc.toLowerCase().replace("é", "e")),
  ) ?? "Studio";
  return {
    id: s.id,
    status: s.status,
    shots: s.num_images,
    images: s.outputs
      // Every image the browser can show: finished ones, ones being generated that already have a streamed partial
      // frame (status generating), and ones being regenerated or whose regeneration failed (a redo regenerates the
      // same output in place, so it keeps its previous image until the new one is ready). Failed first tries: none.
      .filter((o) => o.image_url && (o.status !== "failed" || o.redo_count > 0))
      .map((o, i) => ({
        id: o.id,
        url: o.image_url!,
        pose: POSES[i % 4],
        angle: ANGLES[i % 4],
        scene,
        position: o.position,
        downloadUrl: o.download_url, // null until kept: raw generated files are never downloadable
        preview: o.preview,
        redosLeft: o.redos_left,
        redoCount: o.redo_count,
        kept: o.kept,
        status: o.status,
        accepted: o.accepted ?? true,
        blockedReason: o.blocked_reason ?? null,
      })),
    apparel: { ...apparel, sku: (s.Apparel_id ?? s.id).slice(0, 8).toUpperCase() },
    modelName: "AI model",
    scene,
    error: s.error,
    finalised: s.finalized,
  };
}

/** Which library photos this garment can be generated on. Demo garments: every photo (nothing is generated). */
export async function getReferenceCompatibility(apparelId: string, styleIds: string[]): Promise<ReferenceCompatibility[]> {
  if (isMock(apparelId)) {
    return styleIds.map((id) => ({ style_id: id, name: id, compatible: true, reason: null, message: null }));
  }
  return api.referenceCompatibility(apparelId);
}

export async function getShoot(id: string): Promise<ShootResult> {
  if (readPath(id) === "live") {
    const s = await api.shoot(id);
    const g = s.Apparel_id ? await api.Apparel(s.Apparel_id).catch(() => null) : null;
    return fromLive(s, { name: g?.name ?? "Your apparel", url: g?.clean_url ?? g?.image_url ?? null, category: g?.category ?? "" });
  }
  const m = readMocks()[id];
  if (!m) throw new Error("This shoot was not found. Demo shoots only last for this browser tab.");
  const done = Date.now() - m.createdAt > MOCK_DELAY_MS;
  return {
    id,
    status: done ? "done" : "processing",
    shots: m.shots,
    images: done ? m.images : [],
    apparel: { name: m.apparelName, url: m.apparelUrl, category: m.category, sku: id.slice(5).toUpperCase() },
    modelName: m.modelName,
    scene: m.scene,
  };
}

/** Generates a new version of one image with the same apparel, model and scene (POST .../redo: free up to the
 *  server's limit, no credit). `reason` is what the user said was wrong ("other" when they did not say); it is stored
 *  in outputs.redo_reasons. Real shoots regenerate the same output in place and return null: the new image arrives
 *  through getShoot polling. Demo shoots append a new demo image and return it. */
export async function regenerateLook(
  shootId: string,
  imageId: string,
  reason: RedoReason = "other",
): Promise<ShotImage | null> {
  if (!isMock(shootId)) {
    await api.redo(shootId, imageId, reason);
    return null;
  }
  const m = readMocks()[shootId];
  if (!m) throw new Error("Shoot not found.");
  const source = m.images.find((i) => i.id === imageId) ?? m.images[0];
  const img: ShotImage = {
    id: `${shootId}-${m.images.length}`,
    url: MOCK_RESULTS[(m.images.length + 3) % MOCK_RESULTS.length],
    pose: source?.pose ?? POSES[0],
    angle: source?.angle ?? ANGLES[0],
    scene: source?.scene ?? m.scene,
  };
  await new Promise((r) => setTimeout(r, 900));
  writeMock({ ...m, images: [...m.images, img] });
  return img;
}

/** CMS images uploaded in /admin/homepage: {slot: version}. Empty when none or the API is unreachable. */
export async function getSiteImages(): Promise<Record<string, number>> {
  try {
    const res = await fetch(`${API_URL}/v1/homepage/images`);
    return res.ok ? await res.json() : {};
  } catch {
    return {};
  }
}

export const siteImageUrl = (slot: string, version: number | string) =>
  `${API_URL}/v1/homepage/images/${slot}?v=${version}`;

// ---- Saved looks ----
// TODO(back end): there is no saved-looks endpoint yet, so saves live in this browser (localStorage).
export type SavedLook = { shootId: string; imageId: string; url: string; title: string; savedAt: number; preview?: boolean };
const SAVED_KEY = "showpic_saved_looks";

export function getSavedLooks(): SavedLook[] {
  try {
    return JSON.parse(window.localStorage.getItem(SAVED_KEY) || "[]");
  } catch {
    return [];
  }
}

export function isLookSaved(imageId: string) {
  return getSavedLooks().some((l) => l.imageId === imageId);
}

/** Adds the look, or removes it if already saved. Returns true when it is now saved. */
export function toggleSavedLook(look: Omit<SavedLook, "savedAt">): boolean {
  const all = getSavedLooks();
  const saved = all.some((l) => l.imageId === look.imageId);
  const next = saved ? all.filter((l) => l.imageId !== look.imageId) : [{ ...look, savedAt: Date.now() }, ...all];
  window.localStorage.setItem(SAVED_KEY, JSON.stringify(next));
  return !saved;
}
