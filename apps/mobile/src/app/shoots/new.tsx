import { useLocalSearchParams } from "expo-router";
import { NewShoot } from "@/screens/NewShoot";

export default function NewShootRoute() {
  const { garment } = useLocalSearchParams<{ garment?: string }>();
  return <NewShoot initialGarment={typeof garment === "string" ? garment : undefined} />;
}
