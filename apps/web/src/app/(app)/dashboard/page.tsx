"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Button, Card, Empty, PageHeader, statusTone } from "@/components/ui";
import { ProtectedImage } from "@/components/ProtectedImage";
import { api } from "@/lib/api";

export default function Dashboard() {
  const shoots = useQuery({
    queryKey: ["shoots"],
    queryFn: api.shoots,
    refetchInterval: (q) => (q.state.data?.some((s) => ["queued", "processing"].includes(s.status)) ? 3000 : false),
  });

  return (
    <>
      <PageHeader
        title="Shoots"
        subtitle="Every shoot, newest first."
        action={
          <Link href="/shoots/new">
            <Button>New shoot</Button>
          </Link>
        }
      />
      {shoots.data?.length === 0 && (
        <Empty title="No shoots yet">
          <Link href="/garments" className="underline">Upload a Apparel</Link> to start your first shoot.
        </Empty>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {shoots.data?.map((s) => {
          const kept = s.outputs.filter((o) => o.kept).length;
          return (
            <Link key={s.id} href={`/shoots/${s.id}`}>
              <Card className="flex gap-3 p-3 transition hover:border-ink-mute sm:gap-4 sm:p-4">
                <div className="grid w-28 shrink-0 grid-cols-2 gap-1 sm:w-40">
                  {s.outputs.slice(0, 4).map((o) => (
                    <div key={o.id} className="relative aspect-[2/3] overflow-hidden rounded visual-card">
                      {o.image_url && (
                        <ProtectedImage src={o.image_url} alt="" preview={o.preview} fill />
                      )}
                    </div>
                  ))}
                </div>
                <div className="min-w-0 space-y-2">
                  <p className="break-words font-medium">{s.preset_name}</p>
                  <div className="flex flex-wrap gap-1.5">
                    <Badge tone={statusTone(s.status)}>{s.status}</Badge>
                    {s.finalized && <Badge>finalised</Badge>}
                  </div>
                  <p className="text-sm text-ink-soft">
                    {s.num_images} images · {kept} kept
                  </p>
                  <p className="text-xs text-ink-mute">{new Date(s.created_at).toLocaleString()}</p>
                </div>
              </Card>
            </Link>
          );
        })}
      </div>
    </>
  );
}
