import { notFound } from "next/navigation";
import { Gallery } from "@/components/workspace/Gallery";
import { collections } from "@/lib/workspace";

export function generateStaticParams() {
  return collections.filter(({ slug }) => slug).map(({ slug }) => ({ collection: slug }));
}

export default async function CollectionPage({ params }: { params: Promise<{ collection: string }> }) {
  const { collection } = await params;
  if (collection !== "male" && collection !== "female") notFound();
  return <Gallery collection={collection} />;
}
