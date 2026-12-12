"use client";

import { usePathname } from "next/navigation";
import { StudioShell } from "@/components/studio/StudioShell";
import type { Me } from "@/lib/api";

// Older (app) routes share the studio shell: sidebar, header (credits, Get credits, profile menu) and breadcrumb.
const LABELS: [prefix: string, label: string][] = [
  ["/garments", "Apparel"],
  ["/brand-models", "AI models"],
  ["/dashboard", "Shoots"],
  ["/shoots/new", "Studio canvas"],
  ["/shoots", "Shoots"],
  ["/credits", "Credits"],
  ["/admin/homepage", "Site images"],
];

export function AppShell({ children }: { me: Me; children: React.ReactNode }) {
  const path = usePathname();
  const label = LABELS.find(([p]) => path.startsWith(p))?.[1];
  return (
    <StudioShell breadcrumb={label ? [{ label: "Home", href: "/" }, { label }] : undefined}>
      <div className="mx-auto max-w-[1120px] px-4 py-4 sm:px-8 sm:py-6">{children}</div>
    </StudioShell>
  );
}
