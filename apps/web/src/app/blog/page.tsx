import { BlogListing, listingMetadata, type Search } from "./_components/Listing";

export function generateMetadata({ searchParams }: { searchParams: Search }) {
  return listingMetadata(searchParams);
}

export default function Page({ searchParams }: { searchParams: Search }) {
  return <BlogListing searchParams={searchParams} />;
}
