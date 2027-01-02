import { BlogListing, listingMetadata, type Search } from "../../_components/Listing";

type Props = { searchParams: Search; params: Promise<{ slug: string }> };
export async function generateMetadata({ params, searchParams }: Props) {
  return listingMetadata(searchParams, { kind: "category", slug: (await params).slug });
}

export default async function Page({ params, searchParams }: Props) {
  return <BlogListing searchParams={searchParams} scope={{ kind: "category", slug: (await params).slug }} />;
}
