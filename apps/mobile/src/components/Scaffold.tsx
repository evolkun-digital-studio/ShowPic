import { type ReactNode } from "react";
import { KeyboardAvoidingView, Platform, RefreshControl, ScrollView, StyleSheet, View, type StyleProp, type ViewStyle } from "react-native";
import { router } from "expo-router";
import { C, MAX_WIDTH, useLayout } from "@/lib/theme";
import { Backdrop } from "./Glass";
import { IconButton, T } from "./ui";

export const TOP_BAR = 56;
const DOCK = 76;

/** Centres content and caps its width so tablets get a composed column, not stretched lines. */
export function Frame({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const { gutter } = useLayout();
  return <View style={[{ width: "100%", maxWidth: MAX_WIDTH, alignSelf: "center", paddingHorizontal: gutter }, style]}>{children}</View>;
}

/**
 * Detail page: flat top bar (back, title, trailing), scrolling content, and an optional bottom bar
 * holding the primary action within thumb reach.
 */
export function DetailScaffold({
  title,
  trailing,
  dock,
  children,
  refreshing,
  onRefresh,
}: {
  title: string;
  trailing?: ReactNode;
  dock?: ReactNode;
  children: ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
}) {
  const { insets, gutter } = useLayout();
  const top = insets.top + TOP_BAR + 20;
  const bottom = (dock ? DOCK + 24 : 32) + insets.bottom;
  const back = () => (router.canGoBack() ? router.back() : router.replace("/"));

  return (
    <Backdrop>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          contentContainerStyle={{ paddingTop: top, paddingBottom: bottom }}
          scrollIndicatorInsets={{ top: top - 20, bottom }}
          refreshControl={
            onRefresh ? (
              <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} tintColor={C.red} colors={[C.red]} progressViewOffset={top} />
            ) : undefined
          }
        >
          <Frame>{children}</Frame>
        </ScrollView>

        <View style={[styles.top, { paddingTop: insets.top }]}>
          <View style={[styles.inner, { height: TOP_BAR, paddingHorizontal: Math.max(8, gutter - 12), gap: 6 }]}>
            <IconButton icon="chevron-left" label="Back" onPress={back} size={40} />
            <T v="heading" numberOfLines={1} style={{ flex: 1 }}>
              {title}
            </T>
            {trailing}
          </View>
        </View>

        {dock && (
          <View style={[styles.dock, { paddingBottom: insets.bottom }]}>
            <View style={[styles.inner, { minHeight: DOCK, paddingHorizontal: gutter, gap: 14, maxWidth: 760 }]}>{dock}</View>
          </View>
        )}
      </KeyboardAvoidingView>
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  top: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    backgroundColor: C.black,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: C.line,
  },
  dock: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: C.black,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: C.line,
  },
  inner: {
    width: "100%",
    maxWidth: MAX_WIDTH,
    alignSelf: "center",
    flexDirection: "row",
    alignItems: "center",
  },
});
