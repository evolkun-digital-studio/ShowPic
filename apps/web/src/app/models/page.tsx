"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Building2, UserRoundPlus, Users, type LucideIcon } from "lucide-react";
import { StudioShell, cx } from "@/components/studio/StudioShell";
import { BottomSheet } from "@/components/mobile/Sheet";
import { MobileFooter } from "@/components/mobile/MobileHome";
import { getModels } from "@/lib/studio-api";
import { BLUR } from "@/config/mobile";
import { toolPath } from "@/config/studio";
import type { AiModel } from "@/lib/types";

type Filter = "brand" | "stock";
const isStock = (m: AiModel) => m.id.startsWith("mock-model-");

function CategoryTile({ icon: Icon, label, active, onClick, href }: { icon: LucideIcon; label: string; active?: boolean; onClick?: () => void; href?: string }) {
  const cls = cx("m-tap flex h-[84px] flex-col items-center justify-center gap-1.5 rounded-[16px] text-[13px] font-medium transition-colors",
    active ? "bg-sp-sidebar-active text-[#0F1113]" : "bg-white/70 text-sp-onpage");
  const inner = <><Icon size={24} strokeWidth={1.7} aria-hidden />{label}</>;
  return href ? <Link href={href} className={cls}>{inner}</Link> : <button type="button" aria-pressed={active} onClick={onClick} className={cls}>{inner}</button>;
}

/** AI models tab (mobile). Desktop keeps the /brand-models screen. */
export default function ModelsPage() {
  const router = useRouter();
  useEffect(() => {
    if (matchMedia("(min-width: 768px)").matches) router.replace("/brand-models");
  }, [router]);
  const models = useQuery({ queryKey: ["ai-models"], queryFn: getModels });
  const [filter, setFilter] = useState<Filter>("brand");
  const [picked, setPicked] = useState<AiModel | null>(null);
  const all = models.data ?? [];
  const brand = all.filter((m) => !isStock(m));
  const list = filter === "brand" && brand.length ? brand : all.filter((m) => (filter === "stock" ? isStock(m) : true));
  return (
    <StudioShell mobile="tab">
      <div className="px-4 pt-2 md:hidden">
        <h1 className="sr-only">AI models</h1>
        <div className="grid grid-cols-3 gap-3">
          <CategoryTile icon={Building2} label="Brand models" active={filter === "brand"} onClick={() => setFilter("brand")} />
          <CategoryTile icon={Users} label="Stock models" active={filter === "stock"} onClick={() => setFilter("stock")} />
          <CategoryTile icon={UserRoundPlus} label="Create model" href="/brand-models" />
        </div>
        {filter === "brand" && models.data && !brand.length && (
          <p className="mt-3 text-[13px] text-sp-onpage2">No brand models yet. Showing stock models; create your own with “Create model”.</p>
        )}
        <div className="mt-4 columns-2 gap-3">
          {models.isLoading && Array.from({ length: 6 }, (_, i) => <div key={i} className="m-shimmer mb-3 aspect-[3/4] break-inside-avoid rounded-[16px]" />)}
          {list.map((m, i) => (
            <button key={m.id} type="button" onClick={() => setPicked(m)}
              className={cx("m-tap relative mb-3 block w-full break-inside-avoid overflow-hidden rounded-[16px] bg-sp-inset text-left", i % 3 === 1 ? "aspect-[3/4.4]" : "aspect-[3/4]")}>
              <Image src={m.thumbnailUrl} alt="" fill sizes="50vw" placeholder="blur" blurDataURL={BLUR} className="object-cover" />
              <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent px-3 pb-2.5 pt-8 text-[14px] font-semibold text-white">{m.name}</span>
            </button>
          ))}
        </div>
        <MobileFooter />
      </div>
      <BottomSheet open={!!picked} onClose={() => setPicked(null)} title={picked?.name ?? "Model"}>
        {picked && (
          <div className="flex flex-col gap-4 pb-2">
            <div className="relative mx-auto aspect-[3/4] w-[60%] overflow-hidden rounded-[18px] bg-sp-inset">
              <Image src={picked.thumbnailUrl} alt={picked.name} fill sizes="60vw" className="object-cover" />
            </div>
            <p className="text-center text-[13px] text-sp-secondary">{isStock(picked) ? "Stock AI model" : "Your brand model"}</p>
            <button type="button" onClick={() => router.push(toolPath("try-on") + (isStock(picked) ? "" : "?brand_model=" + picked.id))}
              className="m-tap h-[52px] rounded-full bg-sp-sidebar-active text-[15px] font-semibold text-[#0F1113]">
              Use this model
            </button>
          </div>
        )}
      </BottomSheet>
    </StudioShell>
  );
}
