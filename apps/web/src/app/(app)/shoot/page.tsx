"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { TOOLS, toolPath } from "@/config/studio";
import { EmptyState, LoadingCards } from "@/components/workspace/Workspace";
import { ShootFlow } from "./ShootFlow";

function Entry() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("shoot");
  const tool = TOOLS.find((t) => t.id === params.get("tool"));
  const target = id && !id.startsWith("mock-") ? "/shoots/" + encodeURIComponent(id) : tool && tool.id !== "try-on" ? toolPath(tool.id) : null;
  useEffect(() => { if (target) router.replace(target); }, [target, router]);
  if (target) return <LoadingCards />;
  if (id?.startsWith("mock-")) return <EmptyState title="This link points to a retired demo photoshoot" />;
  return <ShootFlow />;
}

export default function Page() {
  return <Suspense fallback={<LoadingCards />}><Entry /></Suspense>;
}
