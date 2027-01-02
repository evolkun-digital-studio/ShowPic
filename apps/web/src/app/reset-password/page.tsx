import type { Metadata } from "next";
import { AuthRoute, type AuthSearchParams } from "@/components/auth/AuthRoute";

export const metadata: Metadata = { title: "Choose a new password — Drapecam", robots: { index: false }, referrer: "no-referrer" };

export default function Page({ searchParams }: { searchParams: AuthSearchParams }) {
  return <AuthRoute searchParams={searchParams} />;
}
