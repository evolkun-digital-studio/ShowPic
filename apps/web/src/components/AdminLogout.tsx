"use client";

import { useState } from "react";

export function AdminLogout() {
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" disabled={busy} onClick={async () => {
      setBusy(true);
      try { await fetch("/internal/admin/session", { method: "DELETE" }); }
      finally { window.location.replace("/admin/login"); }
    }} className="min-h-10 rounded-full bg-[#2C2C2C] px-5 text-sm font-semibold text-white disabled:opacity-60">
      {busy ? "Signing out…" : "Sign out"}
    </button>
  );
}
