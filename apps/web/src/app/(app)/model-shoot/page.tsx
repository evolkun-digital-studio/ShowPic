"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";
import { WORKSPACE_TOOLS } from "@/lib/workspace";
import { EmptyState, LoadingCards, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";

export default function ToolsPage() {
  const specs = useQuery({ queryKey: ["tools"], queryFn: api.tools });
  const tools = specs.data?.filter((tool) => WORKSPACE_TOOLS.includes(tool.name));
  return <>
    <WorkspaceHeading title="Image tools" description="Run a separate edit on an image or garment." />
    {specs.isPending ? <LoadingCards label="Loading tools" /> : specs.isError ? <WorkspaceError retry={specs.refetch}>Could not load image tools.</WorkspaceError> :
      tools?.length ? <div className="dc-grid">{tools.map((tool) => <Link key={tool.name} className="dc-card dc-card-link p-4" href={"/model-shoot/" + tool.name.replaceAll("_", "-")}><strong>{tool.label}</strong><p className="mt-2 text-sm text-ink-soft">{tool.credits_per_image} {tool.credits_per_image === 1 ? "credit" : "credits"} per image</p></Link>)}</div> :
        <EmptyState title="No image tools available" />}
  </>;
}
