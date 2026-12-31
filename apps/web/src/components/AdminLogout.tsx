"use client";

import { useState } from "react";

export function AdminLogout() {
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" disabled={busy} onClick={async () => {
      setBusy(true);
      try { await fetch("/internal/admin/session", { method: "DELETE" }); }
      finally { window.location.replace("/admin/login"); }
    }} className="btn-dark inline-flex min-h-11 items-center justify-center px-5 text-sm font-semibold md:w-full">
      {busy ? "Signing out…" : "Sign out"}
    </button>
  );
}
