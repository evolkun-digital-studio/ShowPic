/** Resolve public image URLs without exposing storage credentials. */
export function assetUrl(src: string, base = process.env.NEXT_PUBLIC_ASSET_BASE_URL): string | undefined {
  if (/^(https?:)?\/\//i.test(src) || src.startsWith("/")) return src;
  if (!base?.trim()) return undefined;
  return `${base.trim().replace(/\/+$/, "")}/${src.replace(/^\/+/, "")}`;
}
