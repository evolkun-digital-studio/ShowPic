import { useLocalSearchParams } from "expo-router";
import { ShootDetail } from "@/screens/ShootDetail";

export default function ShootRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <ShootDetail id={String(id)} />;
}
