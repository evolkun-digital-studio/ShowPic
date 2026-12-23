"use client";
// The Studio tab (mobile Studio Canvas) now opens the Scenario shoot.
import { useRouter } from "next/navigation";
import { useEffect } from "react";

export default function StudioPage() {
  const router = useRouter();
  useEffect(() => router.replace("/model-shoot/scenario-shoot"), [router]);
  return null;
}
