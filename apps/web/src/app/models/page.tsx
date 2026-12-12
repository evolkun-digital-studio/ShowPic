import { redirect } from "next/navigation";

// Sidebar alias for the existing /brand-models screen.
export default function Page() {
  redirect("/brand-models");
}
