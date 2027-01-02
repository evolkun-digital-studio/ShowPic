import type { Metadata } from "next";
import { AuthRoute, type AuthSearchParams } from "@/components/auth/AuthRoute";

export const metadata: Metadata = { title: "Create an account — Drapecam" };

export default function Page({ searchParams }: { searchParams: AuthSearchParams }) {
  return <AuthRoute searchParams={searchParams} />;
}
