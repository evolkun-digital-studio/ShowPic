"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Button, Card, Empty, ErrorNote, Input, PageHeader } from "@/components/ui";
import { api, uploadFiles } from "@/lib/api";

export default function BrandModelsPage() {
  const qc = useQueryClient();
  const models = useQuery({ queryKey: ["brand-models"], queryFn: api.brandModels });
  const [files, setFiles] = useState<File[]>([]);
  const [realPerson, setRealPerson] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);

  const create = useMutation({
    mutationFn: async (f: FormData) => {
      const keys = files.length ? await uploadFiles(files) : [];
      const attributes: Record<string, string> = {};
      for (const k of ["age_range", "hair", "build", "look"]) {
        const v = String(f.get(k) || "").trim();
        if (v) attributes[k] = v;
      }
      return api.createBrandModel({
        name: String(f.get("name")),
        reference_keys: keys,
        attributes,
        real_person: realPerson,
        consent_confirmed: f.get("consent") === "on",
      });
    },
    onSuccess: () => {
      setFiles([]);
      setRealPerson(false);
      formRef.current?.reset();
      qc.invalidateQueries({ queryKey: ["brand-models"] });
    },
  });

  return (
    <>
      <PageHeader title="Brand models" subtitle="A consistent face for your brand across every shoot." />
      <div className="grid gap-6 sm:gap-8 lg:grid-cols-[360px_1fr]">
        <Card className="h-fit p-4 sm:p-6">
          <h2 className="font-medium">New brand model</h2>
          <form
            ref={formRef}
            className="mt-4 space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate(new FormData(e.currentTarget));
            }}
          >
            <Input name="name" label="Name" placeholder="Maya" required />
            <div className="grid grid-cols-2 gap-3">
              <Input name="age_range" label="Age range" placeholder="25-30" />
              <Input name="hair" label="Hair" placeholder="short, dark" />
              <Input name="build" label="Build" placeholder="athletic" />
              <Input name="look" label="Look" placeholder="natural makeup" />
            </div>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Reference photos (optional)</span>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                onChange={(e) => setFiles(Array.from(e.target.files ?? []).slice(0, 6))}
                className="block w-full text-sm text-ink-soft file:mr-3 file:rounded-md file:border-0 file:bg-paper file:min-h-[44px] file:px-3 file:py-2 file:text-sm lg:file:min-h-0"
              />
            </label>
            {files.length > 0 && (
              <div className="space-y-2 rounded-lg bg-paper p-3 text-sm">
                <label className="flex min-h-[44px] items-center gap-2 lg:min-h-0 lg:items-stretch">
                  <input type="checkbox" checked={realPerson} onChange={(e) => setRealPerson(e.target.checked)} />
                  These photos show a real person
                </label>
                {realPerson && (
                  <label className="flex min-h-[44px] items-center gap-2 text-amber-800 lg:min-h-0 lg:items-stretch">
                    <input type="checkbox" name="consent" required />
                    I have their written consent to use their likeness
                  </label>
                )}
              </div>
            )}
            <ErrorNote error={create.error} />
            <Button type="submit" className="w-full" loading={create.isPending}>
              Create brand model
            </Button>
          </form>
        </Card>
        <div>
          {models.data?.length === 0 && <Empty title="No brand models yet">Shoots will use a different adult model each time.</Empty>}
          <div className="grid gap-4 sm:grid-cols-2">
            {models.data?.map((m) => (
              <Card key={m.id} className="visual-card p-4">
                <div className="flex gap-2">
                  {m.reference_urls.slice(0, 3).map((u) => (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img key={u} src={u} alt="" className="h-20 w-16 rounded visual-frosted object-cover" />
                  ))}
                </div>
                <p className="mt-3 break-words font-medium">{m.name}</p>
                <p className="mt-1 break-words text-xs text-ink-soft">
                  {Object.entries(m.attributes).map(([k, v]) => `${k.replace("_", " ")}: ${v}`).join(" · ") || "No attributes"}
                </p>
              </Card>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
