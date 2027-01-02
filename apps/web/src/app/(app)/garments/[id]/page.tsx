"use client";

import { use } from "react";
import Link from "next/link";
import { GarmentDetail, useGarment } from "@/components/workspace/GarmentDetail";
import { LoadingCards, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";
import { scanCheck } from "@/lib/garment-scan";
import { shootHref } from "@/lib/workspace";

export default function GarmentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const garment = useGarment(id);
  return <>
    <Link href="/garments" className="dc-textlink dc-crumb">← Garments</Link>
    <WorkspaceHeading title="Garment details" action={garment.data && scanCheck(garment.data).status === "ready" && <Link href={shootHref(id)} className="dc-primary">Use in Photoshoot</Link>} />
    {garment.isPending ? <LoadingCards label="Loading garment" /> : garment.isError ? <WorkspaceError retry={garment.refetch}>{garment.error.message}</WorkspaceError> : <GarmentDetail garment={garment.data} />}
  </>;
}
