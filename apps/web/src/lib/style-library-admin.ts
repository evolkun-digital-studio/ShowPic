import { ApiError } from "./api";
import { adminFetch } from "./admin-client";

export type Metadata = {
  id: string; file: string; framing: string; angle: string; setting: string; light: string;
  tags: string[]; subject_gender: string; match_strict: boolean;
  photography: Record<string, string | number | boolean>; subject: Record<string, string>;
};
export type AdminEntry = Metadata & { name: string; retired: boolean; image_url: string; preview_url: string };
export type LibrarySchema = { keys: string[]; choices: Record<string, string[]>; text: string[]; subject: string[]; template: Metadata };
export const metadataOnly = (entry: Metadata, schema: LibrarySchema): Metadata =>
  Object.fromEntries(schema.keys.map((key) => [key, entry[key as keyof Metadata]])) as Metadata;

export async function libraryRequest<T>(path = "", init?: RequestInit): Promise<T> {
  const response = await adminFetch(`/style-library${path}`, init);
  if (!response.ok) {
    const body = await response.json();
    throw new ApiError(response.status, body.error?.code, body.error?.message ?? "Request failed", body.error?.details);
  }
  return response.json();
}

export async function libraryPhoto(path: string): Promise<string> {
  if (!path.startsWith("/v1/admin/style-library/")) throw new Error("Invalid reference photo path");
  const response = await adminFetch(path.slice("/v1/admin".length), { cache: "no-store" });
  if (!response.ok) throw new Error("Could not load reference photo");
  return URL.createObjectURL(await response.blob());
}
