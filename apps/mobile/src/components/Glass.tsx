import { type ReactNode } from "react";
import { Platform, StyleSheet, View, type StyleProp, type ViewStyle } from "react-native";
import { BlurView } from "expo-blur";
import { C, R } from "@/lib/theme";

/**
 * Floating chrome (top bar, tab bar, docks, sheets): near-solid black with a hairline edge.
 * On iOS a faint blur shows through so content scrolling underneath stays legible. No gradients.
 */
export function Glass({
  children,
  style,
  radius = R.lg,
}: {
  children?: ReactNode;
  style?: StyleProp<ViewStyle>;
  radius?: number;
  intensity?: number;
}) {
  return (
    <View style={[styles.chrome, { borderRadius: radius }, style]}>
      {Platform.OS === "ios" ? (
        <BlurView intensity={30} tint="dark" style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(0,0,0,0.82)" }]} />
      ) : (
        <View style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(0,0,0,0.96)" }]} />
      )}
      {children}
    </View>
  );
}

/** Plain black page. */
export function Backdrop({ children }: { children?: ReactNode }) {
  return <View style={{ flex: 1, backgroundColor: C.black }}>{children}</View>;
}

const styles = StyleSheet.create({
  chrome: {
    overflow: "hidden",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.lineStrong,
  },
});
