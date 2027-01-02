import type { ReactNode } from "react";
import { BlogNavigation } from "./_components/BlogNavigation";

export default function BlogLayout({ children }: { children: ReactNode }) {
  return <div className="space-y-6">
    <BlogNavigation />
    {children}
  </div>;
}
