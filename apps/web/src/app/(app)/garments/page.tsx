"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Input, PageHeader, Select, statusTone } from "@/components/ui";
import { api, uploadFiles } from "@/lib/api";

const CATEGORIES = ["top", "shirt", "tshirt", "dress", "jacket", "coat", "trousers", "jeans", "skirt", "knitwear", "other"];
const ACCEPT = "image/jpeg,image/png,image/webp";

export default function ApparelsPage() {
  const qc = useQueryClient();
  const Apparels = useQuery({
    queryKey: ["Apparels"],
    queryFn: api.Apparels,
    refetchInterval: (q) => (q.state.data?.some((g) => g.status === "analysing") ? 2000 : false),
  });
  const [files, setFiles] = useState<File[]>([]);
  const [progress, setProgress] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);

  const create = useMutation({
    mutationFn: async (f: FormData) => {
      const keys = await uploadFiles(files, setProgress);
      return api.createApparel({ name: String(f.get("name")), category: String(f.get("category")), source_keys: keys });
    },
    onSuccess: () => {
      setFiles([]);
      setProgress(0);
      formRef.current?.reset();
      qc.invalidateQueries({ queryKey: ["Apparels"] });
    },
  });

  return (
    <>
      <PageHeader title="Apparels" subtitle="Upload a product once, then shoot it in any preset." />
      <div className="grid gap-6 sm:gap-8 lg:grid-cols-[360px_1fr]">
        <Card className="h-fit p-4 sm:p-6">
          <h2 className="font-medium">Add a Apparel</h2>
          <form
            ref={formRef}
            className="mt-4 space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate(new FormData(e.currentTarget));
            }}
          >
            <Input name="name" label="Name" placeholder="Navy linen shirt" required />
            <Select name="category" label="Category" defaultValue="top">
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Photos</span>
              <input
                type="file"
                accept={ACCEPT}
                multiple
                onChange={(e) => setFiles(Array.from(e.target.files ?? []).slice(0, 5))}
                className="block w-full text-sm text-ink-soft file:mr-3 file:rounded-md file:border-0 file:bg-paper file:min-h-[44px] file:px-3 file:py-2 file:text-sm file:font-medium file:text-ink lg:file:min-h-0"
              />
              <span className="mt-1.5 block text-xs text-ink-mute">
                Front shot first, then back and close-ups of logos or prints. Plain background, even light, ideally
                768 px or more on the short side (400 px minimum).
              </span>
            </label>
            {files.length > 0 && (
              <p className="text-xs text-ink-soft">
                {files.length} file(s){create.isPending && ` · uploaded ${progress}/${files.length}`}
              </p>
            )}
            <ErrorNote error={create.error} />
            <Button type="submit" className="w-full" loading={create.isPending} disabled={!files.length}>
              Upload and analyse
            </Button>
          </form>
        </Card>

        <div>
          {Apparels.data?.length === 0 && <Empty title="No Apparels yet">Upload your first product on the left.</Empty>}
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3">
            {Apparels.data?.map((g) => (
              <Link key={g.id} href={`/garments/${g.id}`}>
                <Card className="overflow-hidden transition hover:border-ink-mute">
                  <div className="aspect-[3/4] visual-card">
                    {(g.clean_url ?? g.image_url) && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={g.clean_url ?? g.image_url ?? ""} alt={g.name} loading="lazy" className="h-full w-full object-cover" />
                    )}
                  </div>
                  <div className="space-y-2 p-3">
                    <p className="truncate text-sm font-medium">{g.name}</p>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge tone={statusTone(g.status)}>{g.status}</Badge>
                      {g.status === "ready" && (
                        <Badge tone={g.confirmed ? "good" : "warn"}>{g.confirmed ? "confirmed" : "needs confirming"}</Badge>
                      )}
                      {(g.input_quality.warnings?.length ?? 0) > 0 && <Badge tone="warn">warnings</Badge>}
                    </div>
                  </div>
                </Card>
              </Link>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
