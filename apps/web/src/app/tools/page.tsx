"use client";

import { StudioShell } from "@/components/studio/StudioShell";
import { MobileFooter, ToolGrid } from "@/components/mobile/MobileHome";
import { MOBILE_TOOLS, UTILITY_TOOLS } from "@/config/mobile";

/** Tools tab: utility tools (same card style as the Home grid), then every tool. */
export default function ToolsPage() {
  const utilities = MOBILE_TOOLS.filter((t) => UTILITY_TOOLS.includes(t.id));
  const shoots = MOBILE_TOOLS.filter((t) => !UTILITY_TOOLS.includes(t.id));
  return (
    <StudioShell mobile="tab">
      <div className="mx-auto max-w-[900px] pt-2 md:px-4">
        <h1 className="px-4 text-[22px] font-semibold text-sp-onpage">Tools</h1>
        <h2 className="mb-2 mt-4 px-4 text-[13px] font-semibold uppercase tracking-wider text-sp-onpage2">Utilities</h2>
        <ToolGrid tools={utilities} />
        <h2 className="mb-2 mt-6 px-4 text-[13px] font-semibold uppercase tracking-wider text-sp-onpage2">Model shoot</h2>
        <ToolGrid tools={shoots} />
        <div className="md:hidden"><MobileFooter /></div>
      </div>
    </StudioShell>
  );
}
