"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { EmptyState, LoadingCards, WorkspaceHeading } from "@/components/workspace/Workspace";
import { api } from "@/lib/api";
import { getSavedLooks, toggleSavedLook, type SavedLook } from "@/lib/studio-api";
import { useQueryClient } from "@tanstack/react-query";

export default function MyLooksPage() {
  const account = useQueryClient().getQueryData<Awaited<ReturnType<typeof api.me>>>(["me"]);
  const [looks, setLooks] = useState<SavedLook[] | null>(null);
  useEffect(() => setLooks(getSavedLooks().filter((look) => !look.shootId.startsWith("mock-") && (!look.workspaceId || look.workspaceId === account?.workspace_id))), [account?.workspace_id]);
  return <>
    <Link href="/shoots" className="dc-textlink dc-crumb">← Photoshoots</Link>
    <WorkspaceHeading title="Saved looks" description="Looks saved in this browser." />
    {!looks ? <LoadingCards label="Loading saved looks" /> : !looks.length ? <EmptyState title="No saved looks">Save a photo from its photoshoot to find it here.</EmptyState> :
      <ul>{looks.map((look) => <li key={look.imageId} className="dc-row">
        <Link className="dc-textlink min-w-0 flex-1 break-words" href={`/shoots/${look.shootId}#output-${look.imageId}`}>{look.workspaceId ? look.title : "Saved photo"}</Link>
        <button type="button" className="dc-secondary" aria-label={`Remove ${look.workspaceId ? look.title : "saved photo"} from saved looks`} onClick={() => {
          toggleSavedLook(look); setLooks(looks.filter(({ imageId }) => imageId !== look.imageId));
        }}>Remove</button>
      </li>)}</ul>}
  </>;
}
