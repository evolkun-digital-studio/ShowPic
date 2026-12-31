"use client";

import { useQueries, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { EmptyState, GarmentCard, LoadingCards, ModelCard, PhotoshootRow, RecentOutput, useGarments, useLibrary, usePhotoshoots, WorkspaceError, WorkspaceHeading, WorkspaceSection } from "@/components/workspace/Workspace";
import type { Me } from "@/lib/api";

function useVisibleCards<T>(cards: T[], imageUrl: (card: T) => string | null) {
  const urls = [...new Set(cards.map(imageUrl))].filter((src) => src !== null);
  const previews = useQueries({
    queries: urls.map((src) => ({
      queryKey: ["dashboard-image", src],
      staleTime: 60_000,
      queryFn: () => new Promise<boolean>((resolve) => {
        const image = new Image();
        image.onload = () => resolve(true);
        image.onerror = () => resolve(false);
        image.src = src;
      }),
    })),
  });
  const available = new Set(urls.filter((_, index) => previews[index].data === true));
  return cards.filter((card) => available.has(imageUrl(card) ?? ""));
}

export default function Dashboard() {
  const me = useQueryClient().getQueryData<Me>(["me"]);
  const garments = useGarments();
  const shoots = usePhotoshoots();
  const library = useLibrary();
  const recentGarments = useVisibleCards(
    (garments.data ?? []).filter((garment) => garment.image_url).slice(0, 4),
    (garment) => garment.image_url,
  );
  const outputs = (shoots.data ?? []).flatMap((shoot) => shoot.outputs.filter((o) => o.image_url && ["ready", "needs_review"].includes(o.status)).map((output) => ({ shoot, output }))).slice(0, 4);
  const recentResults = useVisibleCards(outputs, ({ output }) => output.image_url);
  return (
    <>
      <WorkspaceHeading title={me?.name ? `Welcome, ${me.name.split(/\s+/)[0]}` : "Welcome to Drapecam"} description="Prepare garments, choose a model reference and review your photos." />
      <div className="flex flex-wrap items-center justify-between gap-4 dc-card px-5 py-5 sm:px-7">
        <div><p className="text-lg font-semibold">Start your next photoshoot</p><p className="mt-1 text-sm text-ink-soft">Bring a garment to an existing model photograph.</p></div>
        <Link href="/shoot" className="dc-primary">Create Photoshoot <ArrowRight size={17} aria-hidden /></Link>
      </div>
      {!!recentGarments.length && <WorkspaceSection title="Recent garments" href="/garments">
        <div className="dc-grid dc-recent-grid">{recentGarments.map((garment) => <GarmentCard key={garment.id} garment={garment} />)}</div>
      </WorkspaceSection>}
      <WorkspaceSection title="Recent photoshoots" href={shoots.data?.length ? "/shoots" : undefined}>
        {shoots.isPending ? <LoadingCards label="Loading photoshoots" /> : shoots.isError ? <WorkspaceError retry={shoots.refetch}>Could not load photoshoots.</WorkspaceError> :
          shoots.data.length ? <div>{shoots.data.slice(0, 4).map((s) => <PhotoshootRow key={s.id} shoot={s} />)}</div> :
            <EmptyState title="No photoshoots yet">Photoshoots will appear here when you start generating.</EmptyState>}
      </WorkspaceSection>
      {!!recentResults.length && <WorkspaceSection title="Recent results">
        <div className="dc-grid dc-recent-grid">{recentResults.map(({ shoot, output }) => <RecentOutput key={output.id} shoot={shoot} output={output} />)}</div>
      </WorkspaceSection>}
      <WorkspaceSection title="Model library" href="/gallery" linkLabel="Browse library">
        {library.isPending ? <LoadingCards label="Loading models" /> : library.isError ? <WorkspaceError retry={library.refetch}>Could not load the model library.</WorkspaceError> :
          library.data.length ? <div className="dc-grid dc-recent-grid">{library.data.slice(0, 4).map((entry) => <ModelCard key={entry.id} entry={entry} />)}</div> : <EmptyState title="No model references available" />}
      </WorkspaceSection>
    </>
  );
}
