"use client";
// The Studio Canvas was replaced by the Scenario shoot (model + scenario from our photo library).
// Old links and bookmarks land here; ?Apparel=<id> carries the chosen garment over.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

const TARGET = "/model-shoot/scenario-shoot";

function Redirect() {
  const router = useRouter();
  const garment = useSearchParams().get("Apparel");
  useEffect(() => {
    router.replace(garment ? `${TARGET}?garment=${encodeURIComponent(garment)}` : TARGET);
  }, [router, garment]);
  return null;
}

export default function Page() {
  return (
    <Suspense>
      <Redirect />
    </Suspense>
  );
}
