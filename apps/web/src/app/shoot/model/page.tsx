"use client";

import { Suspense } from "react";
import { SubscriptionPopup } from "@/components/subscription/SubscriptionPopup";
import { ModelShootFlow } from "./ModelShootFlow";

/** /shoot/model: garment → model → library photo → generate. */
export default function ModelShootPage() {
  return (
    <Suspense fallback={null}>
      <ModelShootFlow />
      <SubscriptionPopup />
    </Suspense>
  );
}
