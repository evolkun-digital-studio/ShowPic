import { redirect } from "next/navigation";

// Sidebar alias for the existing /garments screen.
export default function Page() {
  redirect("/garments");
}
