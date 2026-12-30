"use client";

import Link from "next/link";
import { EmptyState, LoadingCards, PhotoshootRow, usePhotoshoots, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";

export default function PhotoshootsPage() {
  const shoots = usePhotoshoots();
  return <>
    <WorkspaceHeading title="Photoshoots" description="Review generation progress and download kept photos." action={<Link className="dc-secondary" href="/looks">Saved looks</Link>} />
    {shoots.isPending ? <LoadingCards label="Loading photoshoots" /> : shoots.isError ? <WorkspaceError retry={shoots.refetch}>Could not load photoshoots.</WorkspaceError> :
      shoots.data.length ? <div>{shoots.data.map((s) => <PhotoshootRow key={s.id} shoot={s} />)}</div> :
        <EmptyState title="No photoshoots yet"><Link href="/shoot" className="dc-textlink">Start your first photoshoot</Link></EmptyState>}
  </>;
}
