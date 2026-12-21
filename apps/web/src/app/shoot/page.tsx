"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { TOOLS, toolPath } from "@/config/studio";
import { ShootFlow } from "./ShootFlow";

/** /shoot is the guided 4-step photoshoot (upload → model → scene → photos). Links to the other tools
 *  (?tool=change-pose …) still open their tool page. */
function Entry() {
  const params = useSearchParams();
  const router = useRouter();
  const tool = TOOLS.find((t) => t.id === params.get("tool"));
  const other = tool && tool.id !== "try-on";
  useEffect(() => {
    if (other) router.replace(toolPath(tool.id));
  }, [other, tool, router]);
  return other ? null : <ShootFlow />;
}

export default function ShootPage() {
  return (
    <Suspense fallback={null}>
      <Entry />
    </Suspense>
  );
}
