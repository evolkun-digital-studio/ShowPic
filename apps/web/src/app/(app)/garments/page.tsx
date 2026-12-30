"use client";

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { GarmentUpload } from "@/components/workspace/GarmentUpload";
import { EmptyState, GarmentCard, LoadingCards, useGarments, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";

function Garments() {
  const router = useRouter();
  const upload = useSearchParams().get("upload") === "1";
  const garments = useGarments();
  return <>
    <WorkspaceHeading title={upload ? "Upload garment" : "Garments"} description={upload ? "Use a clear photo that shows the full garment." : "Manage the garment photos you use in photoshoots."}
      action={<Link className={upload ? "dc-secondary" : "dc-primary"} href={upload ? "/garments" : "/garments?upload=1"}>{upload ? "Back to garments" : "Upload Garment"}</Link>} />
    {upload ? <GarmentUpload onUploaded={(g) => router.replace(`/garments/${g.id}`)} /> :
      garments.isPending ? <LoadingCards label="Loading garments" /> : garments.isError ? <WorkspaceError retry={garments.refetch}>Could not load garments.</WorkspaceError> :
        garments.data.length ? <div className="dc-grid">{garments.data.map((g) => <GarmentCard key={g.id} garment={g} />)}</div> :
          <EmptyState title="No garments yet">Upload a garment to see its analysis and use it in a photoshoot.</EmptyState>}
  </>;
}

export default function Page() {
  return <Suspense fallback={<LoadingCards />}><Garments /></Suspense>;
}
