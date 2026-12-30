"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { EmptyState, GarmentCard, LoadingCards, ModelCard, PhotoshootRow, RecentOutput, useGarments, useLibrary, usePhotoshoots, WorkspaceError, WorkspaceHeading, WorkspaceSection } from "@/components/workspace/Workspace";
import type { Me } from "@/lib/api";

export default function Dashboard() {
  const me = useQueryClient().getQueryData<Me>(["me"]);
  const garments = useGarments();
  const shoots = usePhotoshoots();
  const library = useLibrary();
  const outputs = (shoots.data ?? []).flatMap((shoot) => shoot.outputs.filter((o) => o.image_url && ["ready", "needs_review"].includes(o.status)).map((output) => ({ shoot, output }))).slice(0, 4);
  return (
    <>
      <WorkspaceHeading title={me?.name ? `Welcome, ${me.name.split(/\s+/)[0]}` : "Welcome to Drapecam"} description="Prepare garments, choose a model reference and review your photos." />
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#dedcd3] bg-[#eeeae1] px-5 py-5 sm:px-7">
        <div><p className="text-lg font-semibold">Start your next photoshoot</p><p className="mt-1 text-sm text-ink-soft">Bring a garment to an existing model photograph.</p></div>
        <Link href="/shoot" className="dc-primary">Create Photoshoot <ArrowRight size={17} aria-hidden /></Link>
      </div>
      <WorkspaceSection title="Recent garments" href={garments.data?.length ? "/garments" : undefined}>
        {garments.isPending ? <LoadingCards label="Loading garments" /> : garments.isError ? <WorkspaceError retry={garments.refetch}>Could not load garments.</WorkspaceError> :
          garments.data.length ? <div className="dc-grid dc-recent-grid">{garments.data.slice(0, 4).map((g) => <GarmentCard key={g.id} garment={g} />)}</div> :
            <EmptyState title="Your garment library is empty"><Link className="dc-textlink" href="/garments?upload=1">Upload a garment</Link></EmptyState>}
      </WorkspaceSection>
      <WorkspaceSection title="Recent photoshoots" href={shoots.data?.length ? "/shoots" : undefined}>
        {shoots.isPending ? <LoadingCards label="Loading photoshoots" /> : shoots.isError ? <WorkspaceError retry={shoots.refetch}>Could not load photoshoots.</WorkspaceError> :
          shoots.data.length ? <div>{shoots.data.slice(0, 4).map((s) => <PhotoshootRow key={s.id} shoot={s} />)}</div> :
            <EmptyState title="No photoshoots yet">Photoshoots will appear here when you start generating.</EmptyState>}
      </WorkspaceSection>
      {!!outputs.length && <WorkspaceSection title="Recent results"><div className="dc-grid dc-recent-grid">{outputs.map(({ shoot, output }) => <RecentOutput key={output.id} shoot={shoot} output={output} />)}</div></WorkspaceSection>}
      <WorkspaceSection title="Model library" href="/gallery" linkLabel="Browse library">
        {library.isPending ? <LoadingCards label="Loading models" /> : library.isError ? <WorkspaceError retry={library.refetch}>Could not load the model library.</WorkspaceError> :
          library.data.length ? <div className="dc-grid dc-recent-grid">{library.data.slice(0, 4).map((entry) => <ModelCard key={entry.id} entry={entry} />)}</div> : <EmptyState title="No model references available" />}
      </WorkspaceSection>
    </>
  );
}
