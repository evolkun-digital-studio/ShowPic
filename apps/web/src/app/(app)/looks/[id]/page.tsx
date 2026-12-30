import { redirect } from "next/navigation";
import { EmptyState } from "@/components/workspace/Workspace";

export default async function SavedResult({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ image?: string }> }) {
  const { id } = await params;
  const { image } = await searchParams;
  if (id.startsWith("mock-")) return <EmptyState title="This link points to a retired demo photoshoot" />;
  redirect(`/shoots/${encodeURIComponent(id)}${typeof image === "string" ? "#output-" + encodeURIComponent(image) : ""}`);
}
