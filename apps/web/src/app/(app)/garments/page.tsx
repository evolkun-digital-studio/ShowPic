"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import { Shirt } from "lucide-react";
import { Badge, Button, Card, Empty, ErrorNote, FileDropzone, Input, PageHeader, Select, statusTone } from "@/components/ui";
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
      <PageHeader title="Apparel" subtitle="Upload a product once, then shoot it in any preset." />
      <div className="grid gap-8 lg:grid-cols-[360px_1fr]">
        <Card className="h-fit p-5 sm:p-[30px]">
          <h2 className="text-[20px] font-semibold text-sp-primary">Add apparel</h2>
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
            <FileDropzone
              label="Photos"
              accept={ACCEPT}
              multiple
              max={5}
              files={files}
              onFiles={setFiles}
              hint="Front shot first, then back and close-ups of logos or prints. Plain background, even light, ideally 768 px or more on the short side (400 px minimum)."
            />
            {files.length > 0 && (
              <p className="text-xs text-sp-secondary">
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
          {Apparels.data?.length === 0 && <Empty icon={Shirt} title="No apparel yet">Upload your first product on the left.</Empty>}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
            {Apparels.data?.map((g) => (
              <Link key={g.id} href={`/garments/${g.id}`}>
                <Card className="overflow-hidden p-3 transition hover:border-sp-secondary">
                  <div className="aspect-[3/4] overflow-hidden rounded-[14px] bg-sp-inset">
                    {(g.clean_url ?? g.image_url) && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={g.clean_url ?? g.image_url ?? ""} alt={g.name} loading="lazy" className="h-full w-full object-cover" />
                    )}
                  </div>
                  <div className="space-y-2 px-1 pb-1 pt-3">
                    <p className="truncate text-sm font-semibold text-sp-primary">{g.name}</p>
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
