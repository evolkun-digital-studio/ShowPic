export type ScanState = "UPLOADED" | "SCANNING" | "CLASSIFYING" | "ANALYSING" | "QUALITY_CHECK" | "VERIFIED" | "REJECTED" | "NEEDS_REVIEW" | "FAILED";
export const MAX_GARMENT_COLOURS = 16;

export function parseColourNames(value: string): string[] {
  const names: string[] = [];
  const seen = new Set<string>();
  for (const item of value.split(",")) {
    const name = item.trim();
    if (name && !seen.has(name.toLowerCase())) { names.push(name); seen.add(name.toLowerCase()); }
  }
  if (names.length > MAX_GARMENT_COLOURS) throw new Error(`Use up to ${MAX_GARMENT_COLOURS} colour names, separated by commas.`);
  return names;
}

export function confirmationValidationMessage(details: unknown): string | null {
  if (!details || typeof details !== "object" || !("errors" in details) || !Array.isArray(details.errors)) return null;
  const labels: Record<string, string> = { colour_names: "Colour names", notes: "Notes for the photographer",
    must_keep: "Must keep exactly", material: "Material", pattern: "Pattern" };
  const messages: string[] = [];
  for (const entry of details.errors) {
    if (!entry || typeof entry !== "object" || typeof entry.msg !== "string") continue;
    const field = Array.isArray(entry.loc) ? entry.loc.find((part: unknown) => typeof part === "string" && part !== "body") : undefined;
    messages.push(`${labels[field] ?? "Garment details"}: ${entry.msg}`);
  }
  return messages.slice(0, 3).join(". ") || null;
}

export type GarmentAnalysis = {
  status: "ACCEPTED" | "REJECTED" | "NEEDS_REVIEW";
  object_detected: string;
  can_proceed: boolean;
  category: string;
  subcategory: string | null;
  rejection_reason: string | null;
  confidence: number | null;
  primary_colour?: string | null;
  secondary_colours?: string[];
  material?: string | null;
  pattern?: string | null;
  sleeve_length?: string | null;
  collar_type?: string | null;
  closure?: string | null;
  fit?: string | null;
  neckline?: string | null;
  silhouette?: string | null;
  button_count?: number | null;
  zipper_position?: string | null;
  pocket_placement?: string | null;
  logo_position?: string | null;
  printed_text?: string | null;
  embroidery?: string | null;
  fabric_texture?: string | null;
  garment_length?: string | null;
  cuffs?: string | null;
  orientation?: "front" | "back" | "side" | "detail" | "unknown" | null;
  aesthetic?: string[];
  seasonal_suitability?: string[];
  occasion_suitability?: string[];
  layering_compatibility?: string[];
  logo_box?: [number, number, number, number] | null;
  distinctive_design_elements?: string[];
};
export type ScanCheck = {
  status: "pending" | "ready" | "rejected";
  state?: ScanState;
  issues: string[];
  warnings: string[];
  analysis?: GarmentAnalysis;
};
export const SCAN_LABEL: Record<ScanState, string> = {
  UPLOADED: "Identifying object", SCANNING: "Identifying object",
  CLASSIFYING: "Detecting garment category", ANALYSING: "Analysing garment details",
  QUALITY_CHECK: "Checking image quality", VERIFIED: "Garment verified",
  REJECTED: "Product not supported", NEEDS_REVIEW: "Clearer photo needed", FAILED: "Scan unavailable",
};
export type ScanSnapshot = { status: string; Apparel_json?: { analysis?: GarmentAnalysis }; input_quality?: { issues?: string[]; warnings?: string[] } };
export function scanCheck(g: ScanSnapshot): ScanCheck {
  const a = g.Apparel_json?.analysis;
  const ready = g.status === "VERIFIED" && a?.status === "ACCEPTED" && a.can_proceed === true;
  const pending = ["UPLOADED", "SCANNING", "CLASSIFYING", "ANALYSING", "QUALITY_CHECK"].includes(g.status);
  return { status: ready ? "ready" : pending ? "pending" : "rejected", state: g.status as ScanState,
    analysis: a, issues: g.input_quality?.issues ?? [], warnings: g.input_quality?.warnings ?? [] };
}
export function rejectionMessage(check: ScanCheck): string {
  const a = check.analysis;
  if (check.state === "FAILED" || check.issues.includes("analysis_unavailable"))
    return "We couldn't complete the scan. Please try again.";
  switch (a?.rejection_reason) {
    case "NON_GARMENT_OBJECT": return `This looks like ${/^[aeiou]/i.test(a.object_detected) ? "an" : "a"} ${a.object_detected.toLowerCase()}. Please upload a clothing item or supported footwear to continue.`;
    case "MULTIPLE_PRODUCTS": return "Multiple products detected. Please upload one garment at a time.";
    case "UNSUPPORTED_PRODUCT": return "This fashion product is currently unsupported. Please upload a supported clothing item.";
    default: return "We couldn't clearly identify your garment. Try uploading a clearer photo with the entire product visible.";
  }
}
/** Why a garment cannot be used. Garments checked before verification existed have no scan state and need a new scan. */
export const garmentNotice = (check: ScanCheck) =>
  check.state && check.state in SCAN_LABEL ? rejectionMessage(check) : "This garment needs a new check before you can use it.";
export function extractedDetails(a?: GarmentAnalysis) {
  return {
    colours: [a?.primary_colour, ...(a?.secondary_colours ?? [])].filter(Boolean).join(", "),
    material: a?.material ?? "", pattern: a?.pattern ?? "",
    mustKeep: (a?.distinctive_design_elements ?? []).slice(0, 12),
    notes: [["Sleeves", a?.sleeve_length], ["Collar", a?.collar_type], ["Closure", a?.closure],
      ["Fit", a?.fit], ["Neckline", a?.neckline], ["Silhouette", a?.silhouette],
      ["Buttons", a?.button_count], ["Zipper", a?.zipper_position], ["Pockets", a?.pocket_placement],
      ["Logo", a?.logo_position], ["Printed text", a?.printed_text], ["Embroidery", a?.embroidery],
      ["Texture", a?.fabric_texture], ["Length", a?.garment_length], ["Cuffs", a?.cuffs],
      ["View", a?.orientation], ["Aesthetic", a?.aesthetic?.join(", ")]]
      .filter(([, value]) => value !== null && value !== undefined && value !== "")
      .map(([label, value]) => `${label}: ${value}`).join("; ").slice(0, 500),
  };
}

export const failedScan = (): ScanCheck => ({ status: "rejected", state: "FAILED",
  issues: ["analysis_unavailable"], warnings: [] });

/** Both transports consume server snapshots. Cancellation fences every delivery, including in-flight reads. */
export async function monitorScan(options: {
  read: (signal: AbortSignal) => Promise<ScanSnapshot>;
  stream: (signal: AbortSignal, receive: (snapshot: ScanSnapshot) => void) => Promise<void>;
  signal?: AbortSignal;
  onProgress?: (check: ScanCheck) => void;
  timeoutMs?: number;
  pollDelayMs?: number;
}): Promise<ScanCheck> {
  const { signal, onProgress } = options;
  signal?.throwIfAborted();
  const timeout = AbortSignal.timeout(options.timeoutMs ?? 120_000);
  const lifetime = AbortSignal.any([timeout, ...(signal ? [signal] : [])]);
  const streamAbort = new AbortController();
  let terminal: ScanCheck | undefined;
  const receive = (snapshot: ScanSnapshot) => {
    if (lifetime.aborted || terminal) return;
    const check = scanCheck(snapshot);
    onProgress?.(check);
    if (check.status !== "pending") { terminal = check; streamAbort.abort(); }
  };
  try {
    await options.stream(AbortSignal.any([lifetime, streamAbort.signal, AbortSignal.timeout(12_000)]), receive);
  } catch { /* Polling reads the same state when streaming is unavailable. */ }
  finally { streamAbort.abort(); }
  signal?.throwIfAborted();
  let delay = options.pollDelayMs ?? 1000;
  while (!terminal && !lifetime.aborted) {
    try {
      const snapshot = await options.read(lifetime);
      receive(snapshot);
      signal?.throwIfAborted();
      if (terminal) break;
      await new Promise<void>((resolve) => {
        const done = () => { clearTimeout(timer); lifetime.removeEventListener("abort", done); resolve(); };
        const timer = setTimeout(done, delay);
        lifetime.addEventListener("abort", done, { once: true });
        if (lifetime.aborted) done();
      });
      delay = Math.min(delay * 1.5, 4000);
    } catch {
      signal?.throwIfAborted();
      break;
    }
  }
  signal?.throwIfAborted();
  if (terminal) return terminal;
  const failed = failedScan();
  onProgress?.(failed);
  return failed;
}
