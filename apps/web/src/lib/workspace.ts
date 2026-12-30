export const WORKSPACE_TOOLS: readonly string[] = ["enhance_image", "colour_changer", "remove_background", "flatlay"];

export const collections = [
  { slug: "", label: "All Models" },
  { slug: "male", label: "Male Collection" },
  { slug: "female", label: "Female Collection" },
] as const;

export function inCollection(gender: string, collection: string) {
  if (collection === "male") return gender === "man";
  if (collection === "female") return gender === "woman";
  return collection === "";
}

export function activePath(path: string, href: string) {
  return path === href || path.startsWith(href + "/");
}

export function verification(accepted: boolean | undefined, status: string, report?: unknown) {
  if (["pending", "generating"].includes(status)) return "Verification pending";
  if (status === "failed" || accepted === false) return "Not verified";
  if (!report || typeof report !== "object" || !("checks" in report) || !Array.isArray(report.checks)) return "Verification unknown";
  const mandatory = report.checks.filter((check) => check?.mandatory !== false);
  if (mandatory.some((check) => check?.verdict === "FAIL")) return "Not verified";
  const checked = mandatory.length > 0 && mandatory.every((check) =>
    check?.verdict === "PASS" || (check?.verdict === "NOT_APPLICABLE" && typeof check.reason === "string" && check.reason.trim()),
  );
  return ["ready", "needs_review"].includes(status) && accepted === true && checked ? "Verified" : "Verification unknown";
}

export function outputActionAllowed(accepted: boolean | undefined, status: string, report: unknown, locked: boolean) {
  if (accepted !== true || !["ready", "needs_review"].includes(status)) return false;
  if (!locked && report == null) return true; // Historical results use the backend's existing legacy gate.
  return verification(accepted, status, report) === "Verified";
}

export function shootHref(garment?: string, reference?: string) {
  const params = new URLSearchParams();
  if (garment) params.set("garment", garment);
  if (reference) params.set("reference", reference);
  return params.size ? "/shoot?" + params : "/shoot";
}

export function garmentUploadFiles<T>(front: T, back?: T): T[] {
  return back === undefined ? [front] : [front, back];
}
