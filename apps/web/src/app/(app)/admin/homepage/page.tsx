"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { API_URL, tokenStore } from "@/lib/api";
import { SITE_IMAGES, type SiteImageId } from "@/config/site-images";
import { getSiteImages, siteImageUrl } from "@/lib/studio-api";

const heroSlots = [
  ["apparel", "Apparel photo"],
  ["model", "AI model"],
  ["result", "Final on-model photo"],
] as const;

const auth = () => ({ Authorization: `Bearer ${tokenStore.get() ?? ""}` });

async function errorMessage(response: Response, fallback: string) {
  const result = await response.json().catch(() => null);
  return result?.error?.message || fallback;
}

function FileInput({ disabled, onFile }: { disabled: boolean; onFile: (f: File) => void }) {
  return (
    <label className="block text-sm">
      Choose image
      <input type="file" accept="image/jpeg,image/png,image/webp" disabled={disabled} className="mt-2 block w-full text-xs file:min-h-[44px] lg:file:min-h-0"
        onChange={(event) => { const file = event.currentTarget.files?.[0]; if (file) onFile(file); event.currentTarget.value = ""; }} />
    </label>
  );
}

export default function HomepageAdmin() {
  const qc = useQueryClient();
  const [hero, setHero] = useState<Record<string, boolean> | null>(null);
  const [studio, setStudio] = useState<Record<string, number>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    fetch(`${API_URL}/v1/admin/homepage/hero`, { headers: auth() })
      .then(async (response) => {
        if (!response.ok) throw new Error(response.status === 403 ? "Your account is not configured as a site administrator." : "Could not load homepage images.");
        setHero(await response.json());
        setStudio(await getSiteImages());
      }).catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load homepage images."));
  }, []);

  async function run(slot: string, fn: () => Promise<void>) {
    setError("");
    setBusy(slot);
    try { await fn(); } catch (err) { setError(err instanceof Error ? err.message : "Something went wrong."); } finally { setBusy(""); }
  }

  const uploadHero = (slot: string, file: File) => run(`hero-${slot}`, async () => {
    const body = new FormData();
    body.append("file", file);
    const response = await fetch(`${API_URL}/v1/admin/homepage/hero/${slot}`, { method: "PUT", headers: auth(), body });
    if (!response.ok) throw new Error(await errorMessage(response, "Upload failed. Please try again."));
    setHero((previous) => ({ ...previous, [slot]: true }));
    setVersion(Date.now());
  });

  const refreshStudio = async () => {
    setStudio(await getSiteImages());
    await qc.invalidateQueries({ queryKey: ["site-images"] });
  };

  const uploadStudio = (slot: SiteImageId, file: File) => run(slot, async () => {
    const body = new FormData();
    body.append("file", file);
    const response = await fetch(`${API_URL}/v1/admin/homepage/images/${slot}`, { method: "PUT", headers: auth(), body });
    if (!response.ok) throw new Error(await errorMessage(response, "Upload failed. Please try again."));
    await refreshStudio();
  });

  const resetStudio = (slot: SiteImageId) => run(slot, async () => {
    const response = await fetch(`${API_URL}/v1/admin/homepage/images/${slot}`, { method: "DELETE", headers: auth() });
    if (!response.ok) throw new Error(await errorMessage(response, "Could not reset the image."));
    await refreshStudio();
  });

  const groups = Object.entries(SITE_IMAGES).reduce<Record<string, SiteImageId[]>>((acc, [slot, def]) => {
    (acc[def.group] ??= []).push(slot as SiteImageId);
    return acc;
  }, {});

  return <div className="space-y-8 sm:space-y-10">
    <div>
      <h1 className="text-2xl font-medium">Site images</h1>
      <p className="mt-2 text-sm text-ink-soft">Upload JPEG, PNG or WebP images. Each slot shows its example image until you upload one; reset returns it to the example. Match the suggested shape so nothing is cropped awkwardly.</p>
    </div>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}

    {hero && <>
      {Object.entries(groups).map(([group, slots]) => (
        <section key={group} className="space-y-4">
          <h2 className="text-lg font-medium">{group}</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {slots.map((slot) => {
              const def = SITE_IMAGES[slot];
              const v = studio[slot];
              return (
                <div key={slot} className="space-y-3 rounded-xl border border-line bg-white p-4">
                  <div>
                    <h3 className="text-sm font-medium">{def.label}</h3>
                    <p className="text-xs text-ink-mute">Shape {def.ratio.replace("/", ":")} · {v ? "Custom image" : "Example image"}</p>
                  </div>
                  {/* eslint-disable-next-line @next/next/no-img-element -- admin preview of arbitrary uploads */}
                  <img src={v ? siteImageUrl(slot, v) : def.fallback} alt={def.label} style={{ aspectRatio: def.ratio }} className="w-full rounded-lg bg-slate-100 object-cover" />
                  <FileInput disabled={!!busy} onFile={(f) => void uploadStudio(slot, f)} />
                  {v && <button type="button" disabled={!!busy} onClick={() => void resetStudio(slot)} className="min-h-[44px] text-xs text-ink-soft underline lg:min-h-0">Reset to example</button>}
                  {busy === slot && <p className="text-sm">Saving…</p>}
                </div>
              );
            })}
          </div>
        </section>
      ))}

      <section className="space-y-4">
        <h2 className="text-lg font-medium">Welcome page · hero</h2>
        <div className="grid gap-6 sm:grid-cols-3">{heroSlots.map(([slot, label]) => <div key={slot} className="space-y-3 rounded-xl border border-line bg-white p-4">
          <h3 className="font-medium">{label}</h3>
          {/* eslint-disable-next-line @next/next/no-img-element -- admin preview of arbitrary uploads */}
          {hero[slot] ? <img src={`${API_URL}/v1/homepage/hero/${slot}?v=${version}`} alt={label} className="aspect-[3/4] w-full rounded-lg object-cover" /> : <div className="grid aspect-[3/4] place-items-center rounded-lg bg-slate-100 text-sm text-ink-soft">Using example image</div>}
          <FileInput disabled={!!busy} onFile={(f) => void uploadHero(slot, f)} />
          {busy === `hero-${slot}` && <p className="text-sm">Uploading…</p>}
        </div>)}</div>
      </section>
    </>}
  </div>;
}
