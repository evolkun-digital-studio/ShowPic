import { redirect } from "next/navigation";

export default function LegacyBlogRoute() {
  redirect("/admin/blog");
}
