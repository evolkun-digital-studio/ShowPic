export type IntelligenceControls = { revision: number; flags: Record<string, boolean> };
export type IntelligenceOverview = { status: "disabled" | "available"; metrics: Record<string, number> | null;
  latest?: Record<string, string | null> };
export type IntelligenceHealth = { components: Record<string, { status: string; detail: string;
  /** Image encoders only (DINOv2, OpenCLIP, SigLIP 2, FashionCLIP). */
  model_id?: string; revision?: string | null; dimension?: number | null; purpose?: string }>;
  services: Record<string, { status: string; queues?: string[]; last_heartbeat?: string | null; records?: number }> };
export type IntelligenceJob = { id: string; event_type: string; status: string; attempts: number;
  last_error: string | null; retry_eligible: boolean; created_at: string };
export type TrainingRun = { id: string; status: string; reason: string; examples: number; created_at: string };
export type MasterLearning = { enabled: boolean | null; revision: number | null; status: string; status_reason: string };
export type FashionSource = { id: string; name: string; connector: string; enabled: boolean;
  last_success_at: string | null; failures: number; permissions: { license: string; terms_url: string } };
export type ShadowModel = { id: string; workspace_id: string; sequence: number; state: string;
  model_type: string; examples: number; created_at: string; previous_id: string | null;
  metrics: { prequential_log_loss: number | null; validation: string } };
export type FashionTrend = { id: string; window_days?: number; valid_until: string;
  evidence: { key: string; window_days: number; status: string; observations: number;
    source_count: number; confidence: number | null } };
export type CrawlRun = { id: string; source_id: string; status: string; records: number;
  error_code: string | null; started_at: string };
export type FashionObservation = { id: string; external_id: string; source_url: string;
  attributes: { components: { slot: string; category: string; color?: string | null; fit?: string | null }[] };
  historical: boolean; fixture: boolean; published_at: string | null; collected_at: string };

export const intelligenceSwitches = [
  ["event_collection", "Operational event collection", true],
  ["feedback_learning", "Feedback enrollment for shadow learning", true],
  ["online_learning", "Incremental shadow learning", true],
  ["shadow_inference", "Shadow predictions", true],
  ["embedding_extraction", "Local visual embeddings", true],
  ["crawler", "Approved fashion sources", true],
  ["trend_analysis", "Fashion trend analysis", true],
  ["auto_styling", "Automatic styling for unreferenced studio shoots", true],
  ["personalization", "Consent-based styling colour preferences", true],
  ["fashion_rag", "Structured fashion retrieval for styling", true],
  ["quality_analysis", "Extended image quality analysis", false],
  ["automatic_repair", "Extended automatic repair", false],
  ["scheduled_training", "Scheduled workspace preference training (shadow)", true],
  ["automatic_deployment", "Automatic model deployment", false],
  ["human_approval_required", "Human approval required", false],
] as const;

export async function intelligenceJson<T>(response: Response): Promise<T> {
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error?.message ?? data?.detail ?? `Request failed (${response.status}).`);
  if (data === null) throw new Error("The server returned an unreadable response.");
  return data as T;
}

export function parseObservationImport(text: string): { records: unknown[] } {
  const data = JSON.parse(text);
  const records = Array.isArray(data) ? data : data?.records;
  if (!Array.isArray(records) || records.length === 0 || records.length > 200)
    throw new Error("Provide 1–200 authorized observations as a JSON array or a records object.");
  return { records };
}
