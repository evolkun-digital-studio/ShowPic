import { useLocalSearchParams } from "expo-router";
import { GarmentDetail } from "@/screens/GarmentDetail";

export default function GarmentRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <GarmentDetail id={String(id)} />;
}
