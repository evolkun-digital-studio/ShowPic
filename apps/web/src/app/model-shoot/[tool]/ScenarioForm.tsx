"use client";
// Scenario shoot steps 2–5: model → scenario → refine → summary. Every choice comes from the tagged model
// library through the API (/v1/models/genders, /v1/scenarios, /v1/scenarios/{slug}/options); nothing is hard-coded.
import { useQuery } from "@tanstack/react-query";
import { Check, Sparkles } from "lucide-react";
import { api, type LibraryOption } from "@/lib/api";
import { Chip, Img, cx } from "@/components/studio/StudioShell";
import { ErrorNote } from "@/components/ui";
import type { Fields } from "./Forms";

const REFINE: { key: "time_of_day" | "camera_angle" | "framing"; title: string }[] = [
  { key: "time_of_day", title: "Time of day" },
  { key: "camera_angle", title: "Angle" },
  { key: "framing", title: "Framing" },
];

function Step({ n, title, hint, children }: { n: number; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="mt-5" aria-labelledby={`scenario-step-${n}`}>
      <h2 id={`scenario-step-${n}`} className="flex items-baseline gap-2 text-[15px] font-semibold text-sp-primary">
        <span className="text-[12px] font-medium text-sp-secondary">Step {n}</span>
        {title}
        {hint && <span className="text-[12px] font-normal text-sp-secondary">{hint}</span>}
      </h2>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function PickCard({ selected, onClick, image, title, sub, surprise }: {
  selected: boolean; onClick: () => void; image: string | null; title: string; sub?: string; surprise?: boolean;
}) {
  return (
    <button type="button" aria-pressed={selected} onClick={onClick}
      className={cx("m-tap relative rounded-[16px] text-left transition-shadow", selected && "ring-2 ring-[#8CCB6E] ring-offset-2")}>
      {image ? <Img src={image} alt="" sizes="(max-width: 767px) 45vw, 200px" /> : <div className="aspect-[3/4] rounded-[14px] bg-sp-inset" />}
      {surprise && (
        <span className="absolute inset-0 flex items-center justify-center rounded-[14px] bg-black/35 text-white">
          <Sparkles size={28} aria-hidden />
        </span>
      )}
      {selected && (
        <span className="absolute right-2 top-2 flex h-6 w-6 items-center justify-center rounded-full bg-sp-sidebar-active text-[#0F1113]">
          <Check size={14} aria-hidden />
        </span>
      )}
      <span className="mt-1.5 block truncate text-[13px] font-medium text-sp-primary">{title}</span>
      {sub && <span className="block truncate text-[11px] text-sp-secondary">{sub}</span>}
    </button>
  );
}

function Refine({ options, value, onChange, title }: {
  options: LibraryOption[]; value: string; onChange: (v: string) => void; title: string;
}) {
  return (
    <fieldset className="mt-2">
      <legend className="text-[13px] font-medium text-sp-secondary">{title}</legend>
      <div className="mt-1.5 flex flex-wrap gap-2">
        <Chip active={!value} onClick={() => onChange("")}>Auto</Chip>
        {options.map((o) => (
          <Chip key={o.value} active={value === o.value} onClick={() => onChange(o.value)}>{o.label}</Chip>
        ))}
      </div>
    </fieldset>
  );
}

export function ScenarioForm(f: Fields) {
  const { v, set } = f;
  const gender = v.gender ?? "";
  const slug = v.scenario_slug ?? "";
  const genders = useQuery({ queryKey: ["library-genders"], queryFn: api.libraryGenders });
  const scenarios = useQuery({ queryKey: ["scenarios", gender], queryFn: () => api.scenarios(gender), enabled: !!gender });
  const options = useQuery({
    queryKey: ["scenario-options", slug, gender],
    queryFn: () => api.scenarioOptions(slug, gender),
    enabled: !!gender && !!slug,
  });
  const clearRefine = () => REFINE.forEach((r) => set(r.key, ""));
  const pickGender = (g: string) => {
    if (g === gender) return;
    set("gender", g);
    set("scenario_slug", "");
    clearRefine();
  };
  const pickScenario = (s: string) => {
    if (s === slug) return;
    set("scenario_slug", s);
    clearRefine();
  };
  const genderLabel = genders.data?.find((g) => g.gender === gender)?.label;
  const scenario = scenarios.data?.find((s) => s.slug === slug);
  const label = (k: (typeof REFINE)[number]["key"]) => options.data?.[k].find((o) => o.value === v[k])?.label;
  const summary = [genderLabel, scenario?.title, ...REFINE.map((r) => label(r.key))].filter(Boolean).join(" · ");

  return (
    <div className="scenario-form">
      <Step n={2} title="Choose model">
        {genders.data?.length === 0 ? (
          <p className="text-[13px] text-sp-secondary">The model library is empty. Ask an admin to run the library indexer.</p>
        ) : (
          <div className="grid grid-cols-2 gap-3">
            {genders.data?.map((g) => (
              <PickCard key={g.gender} selected={g.gender === gender} onClick={() => pickGender(g.gender)}
                image={g.cover_url} title={g.label} sub={`${g.count} looks`} />
            ))}
          </div>
        )}
        <ErrorNote error={genders.error} />
      </Step>

      {gender && (
        <Step n={3} title="Choose scenario">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {scenarios.data?.map((s) => (
              <PickCard key={s.slug} selected={s.slug === slug} onClick={() => pickScenario(s.slug)}
                image={s.cover_url} title={s.title} sub={s.surprise ? "Any look" : `${s.count} look${s.count === 1 ? "" : "s"}`}
                surprise={s.surprise} />
            ))}
          </div>
          <ErrorNote error={scenarios.error} />
        </Step>
      )}

      {gender && slug && options.data && (
        <Step n={4} title="Refine" hint="optional">
          {REFINE.map((r) => (
            <Refine key={r.key} title={r.title} options={options.data[r.key]} value={v[r.key] ?? ""}
              onChange={(x) => set(r.key, x)} />
          ))}
        </Step>
      )}
      <ErrorNote error={options.error} />

      {summary && (
        <p className="mt-5 rounded-full bg-sp-inset px-4 py-2 text-center text-[13px] font-medium text-sp-primary" aria-live="polite">
          {summary}
        </p>
      )}
    </div>
  );
}
