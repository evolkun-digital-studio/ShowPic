"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Camera, Trash2 } from "lucide-react";
import { Card, IconCircle, StudioShell, TwoTone, btnPrimary, cx } from "@/components/studio/StudioShell";
import { ProtectedImage } from "@/components/ProtectedImage";
import { getSavedLooks, toggleSavedLook, type SavedLook } from "@/lib/studio-api";

export default function MyLooksPage() {
  // Read after mount: saved looks live in localStorage, which the server can't see.
  const [looks, setLooks] = useState<SavedLook[] | null>(null);
  useEffect(() => setLooks(getSavedLooks()), []);

  function remove(l: SavedLook) {
    toggleSavedLook(l);
    setLooks(getSavedLooks());
  }

  return (
    <StudioShell sidebar>
      <div className="mx-auto flex max-w-[1120px] flex-col gap-6 px-4 py-6 sm:px-8">
        <TwoTone as="h1" a="My" b="looks" className="!text-[30px]" />
        {looks && looks.length === 0 && (
          <Card className="items-center text-center">
            <IconCircle icon={Camera} size={52} iconSize={22} />
            <p className="text-[20px] font-semibold">No saved looks yet</p>
            <p className="text-[14px] text-sp-text2">Run a model shoot, open a look and tap Save to keep it here.</p>
            <Link href="/shoot" className={cx(btnPrimary, "w-full sm:w-auto")}>Start a shoot</Link>
          </Card>
        )}
        {looks && looks.length > 0 && (
          <div className="grid gap-[18px] [grid-template-columns:repeat(auto-fill,minmax(200px,1fr))]">
            {looks.map((l) => (
              <div key={l.imageId} className="card-glow flex flex-col gap-3 rounded-[22px] p-3">
                <Link href={`/looks/${l.shootId}?image=${l.imageId}`} aria-label={`Open ${l.title}`}>
                  <ProtectedImage src={l.url} alt={l.title} preview={l.preview ?? true} ratio="3/4" className="rounded-[14px] bg-sp-inset" />
                </Link>
                <div className="flex items-start gap-2 px-1 pb-1">
                  <p className="min-w-0 flex-1 break-words text-[14px] font-semibold">{l.title}</p>
                  <button type="button" onClick={() => remove(l)} aria-label={`Remove ${l.title}`} className="-m-1 rounded-full p-1">
                    <IconCircle icon={Trash2} size={36} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        <p className="text-[12px] text-sp-text3">Saved looks are kept in this browser.</p>
      </div>
    </StudioShell>
  );
}
