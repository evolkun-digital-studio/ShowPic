"use client";

import Link from "next/link";
import { collections, inCollection } from "@/lib/workspace";
import { EmptyState, LoadingCards, ModelCard, useLibrary, WorkspaceError, WorkspaceHeading } from "./Workspace";

export function Gallery({ collection = "" }: { collection?: string }) {
  const library = useLibrary();
  const models = library.data?.filter((entry) => inCollection(entry.subject_gender, collection));
  return <>
    <WorkspaceHeading title="Model library" description="Choose a reference photograph. Its original framing, pose and setting guide your photoshoot." />
    <nav aria-label="Model collections" className="dc-tabs">
      {collections.map(({ slug, label }) => <Link key={label} className="dc-textlink px-2" aria-current={slug === collection ? "page" : undefined} href={slug ? "/gallery/" + slug : "/gallery"}>{label}</Link>)}
    </nav>
    {library.isPending ? <LoadingCards label="Loading model references" /> : library.isError ? <WorkspaceError retry={library.refetch}>Could not load the model library.</WorkspaceError> :
      models?.length ? <div className="dc-grid">{models.map((entry) => <ModelCard key={entry.id} entry={entry} />)}</div> : <EmptyState title="No references in this collection" />}
  </>;
}
