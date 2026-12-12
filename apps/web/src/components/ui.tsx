import { useRef, useState } from "react";
import { CloudUpload } from "lucide-react";
import { IconBadge } from "@/components/studio/StudioShell";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Button({
  variant = "primary",
  loading,
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; loading?: boolean }) {
  const styles = {
    primary: "btn-dark",
    secondary: "bg-white text-sp-primary border border-sp-border hover:border-sp-secondary",
    ghost: "text-sp-text2 hover:text-sp-text hover:bg-black/5",
    danger: "bg-white text-red-700 border border-red-200 hover:bg-red-50",
  }[variant];
  return (
    <button
      className={cx(
        "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full px-6 py-3 text-sm font-semibold transition",
        "disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#0F1113]",
        styles,
        className,
      )}
      disabled={loading || props.disabled}
      {...props}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
}

export function Input({ label, hint, className, ...props }: InputHTMLAttributes<HTMLInputElement> & { label?: string; hint?: string }) {
  return (
    <label className="block">
      {label && <span className="mb-1.5 block text-sm font-semibold text-sp-primary">{label}</span>}
      <input
        className={cx(
          "min-h-[44px] w-full rounded-full border border-sp-border bg-white px-4 py-2 text-sm text-sp-primary placeholder:text-sp-secondary focus:border-sp-primary focus:outline-none",
          className,
        )}
        {...props}
      />
      {hint && <span className="mt-1 block text-xs text-sp-secondary">{hint}</span>}
    </label>
  );
}

export function Select({ label, children, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { label?: string }) {
  return (
    <label className="block">
      {label && <span className="mb-1.5 block text-sm font-semibold text-sp-primary">{label}</span>}
      <select
        className="min-h-[44px] w-full rounded-full border border-sp-border bg-white px-4 py-2 text-sm text-sp-primary placeholder:text-sp-secondary focus:border-sp-primary focus:outline-none"
        {...props}
      >
        {children}
      </select>
    </label>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("ui-card card-glow no-glow rounded-[24px]", className)}>{children}</div>;
}

const badgeTones = {
  neutral: "bg-[#E4E6E9] text-[#2B2F33] border-transparent",
  good: "bg-[#D8FFC4] text-[#1F5A1A] border-transparent",
  warn: "bg-[#FFE4D6] text-[#9A3B0E] border-transparent",
  analysing: "bg-[#FFF4D6] text-[#8A6100] border-transparent",
  bad: "bg-red-50 text-red-700 border-red-200",
  busy: "bg-sky-50 text-sky-800 border-sky-200",
};

export function Badge({ tone = "neutral", children }: { tone?: keyof typeof badgeTones; children: ReactNode }) {
  return (
    <span className={cx("inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium", badgeTones[tone])}>
      {children}
    </span>
  );
}

export function statusTone(status: string): keyof typeof badgeTones {
  if (["ready", "done"].includes(status)) return "good";
  if (status === "analysing") return "analysing";
  if (status === "needs_review") return "warn";
  if (["failed", "rejected"].includes(status)) return "bad";
  if (["queued", "processing", "generating", "pending"].includes(status)) return "busy";
  return "neutral";
}

export function Spinner() {
  return <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />;
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: string; action?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="font-jakarta text-[30px] font-normal text-sp-onpage">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-sp-onpage2">{subtitle}</p>}
      </div>
      {/* Phones: the action row takes the full width and each button in it does too. */}
      {action && (
        <div className="flex w-full flex-wrap gap-2 sm:w-auto [&>*]:w-full sm:[&>*]:w-auto [&_button]:w-full sm:[&_button]:w-auto">
          {action}
        </div>
      )}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return <p className="break-words rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{msg}</p>;
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: import("lucide-react").LucideIcon }) {
  return (
    <div className="ui-card card-glow no-glow flex flex-col items-center gap-3 rounded-[24px] px-6 py-14 text-center">
      <IconBadge icon={icon ?? CloudUpload} size={52} />
      <p className="text-[18px] font-semibold text-sp-primary">{title}</p>
      {children && <div className="text-sm text-sp-secondary">{children}</div>}
    </div>
  );
}

/** Dashed upload dropzone (click or drop). Matches the /shoot apparel dropzone. */
export function FileDropzone({ label, hint, multiple, accept, max, files, onFiles }: {
  label: string; hint?: string; multiple?: boolean; accept: string; max: number; files: File[]; onFiles: (f: File[]) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const take = (list: FileList | null) => onFiles(Array.from(list ?? []).slice(0, max));
  return (
    <div>
      <span className="mb-1.5 block text-sm font-semibold text-sp-primary">{label}</span>
      <button
        type="button"
        onClick={() => ref.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); take(e.dataTransfer.files); }}
        data-dragging={dragging}
        className="dropzone flex min-h-[130px] w-full flex-col items-center justify-center gap-2 rounded-[14px] px-4 py-5 text-center text-[13px]"
      >
        <IconBadge icon={CloudUpload} size={40} />
        {files.length ? <span className="text-sp-primary">{files.map((f) => f.name).join(", ")}</span> : <span>Drop images here or click to choose{multiple ? ` (up to ${max})` : ""}</span>}
      </button>
      <input ref={ref} type="file" accept={accept} multiple={multiple} className="hidden" onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      {hint && <span className="mt-1.5 block text-xs text-sp-secondary">{hint}</span>}
    </div>
  );
}
