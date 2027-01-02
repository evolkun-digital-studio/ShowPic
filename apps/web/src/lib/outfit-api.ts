// Upload of the optional bottom (lib/outfit.ts). Same path as the top's upload in studio-api.ts uploadApparel,
// except the category comes from the bottom type (trousers / jeans / skirt) instead of the UI garment type.

import { api, uploadFiles } from "@/lib/api";
import { bottomBackendCategory, type BottomType } from "@/lib/outfit";
import { session } from "@/lib/session";
import { uploadPath, DEMO_ID_PREFIX, type StudioMode } from "@/lib/studio-mode";

export type UploadedBottom = { id: string; url: string; type: BottomType; name: string };

export async function uploadBottom(file: File, type: BottomType | null, mode: StudioMode): Promise<UploadedBottom> {
  const category = bottomBackendCategory(type); // no type, no upload
  const chosen = type as BottomType;
  const name = file.name.replace(/\.[^.]+$/, "") || "Bottom";
  const path = uploadPath(mode, session.getStatus()); // throws StudioAuthError when live without a session
  const localUrl = URL.createObjectURL(file);
  if (path === "demo") return { id: `${DEMO_ID_PREFIX}bottom-${Math.random().toString(36).slice(2, 10)}`, url: localUrl, type: chosen, name };
  const keys = await uploadFiles([file]);
  const g = await api.createApparel({ name, category, source_keys: keys });
  return { id: g.id, url: g.image_url ?? localUrl, type: chosen, name: g.name };
}
