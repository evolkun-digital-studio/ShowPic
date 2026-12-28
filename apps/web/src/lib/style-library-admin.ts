import { API_URL, ApiError } from "./api";
import { authFetch } from "./http";
import { session } from "./session";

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
  const response = await authFetch(session, `${API_URL}/v1/admin/style-library${path}`, init);
  if (!response.ok) {
    const body = await response.json();
    throw new ApiError(response.status, body.error?.code, body.error?.message ?? "Request failed", body.error?.details);
  }
  return response.json();
}

export async function libraryPhoto(path: string): Promise<string> {
  const response = await authFetch(session, `${API_URL}${path}`, { cache: "no-store" });
  if (!response.ok) throw new Error("Could not load reference photo");
  return URL.createObjectURL(await response.blob());
}
