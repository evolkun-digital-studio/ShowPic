import { View } from "react-native";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useFonts } from "expo-font";
import { QueryClientProvider } from "@tanstack/react-query";
import {
  Montserrat_400Regular,
  Montserrat_500Medium,
  Montserrat_600SemiBold,
  Montserrat_700Bold,
} from "@expo-google-fonts/montserrat";
import { queryClient, useToken } from "@/lib/queries";
import { C } from "@/lib/theme";

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts({
    Montserrat_400Regular,
    Montserrat_500Medium,
    Montserrat_600SemiBold,
    Montserrat_700Bold,
  });
  const { token, ready } = useToken();

  if ((!fontsLoaded && !fontError) || !ready) return <View style={{ flex: 1, backgroundColor: C.black }} />;

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: C.black },
          animation: "slide_from_right",
        }}
      >
        {/* Signed out: only the auth screens exist. Signed in (or a 401 clears the token): only the studio. */}
        <Stack.Protected guard={!token}>
          <Stack.Screen name="login" options={{ animation: "fade" }} />
          <Stack.Screen name="signup" options={{ animation: "fade" }} />
        </Stack.Protected>
        <Stack.Protected guard={!!token}>
          <Stack.Screen name="index" options={{ animation: "fade" }} />
          <Stack.Screen name="shoots/new" />
          <Stack.Screen name="shoots/[id]" />
          <Stack.Screen name="garments/[id]" />
        </Stack.Protected>
      </Stack>
    </QueryClientProvider>
  );
}
