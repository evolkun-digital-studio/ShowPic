import { type ReactNode } from "react";
import { RefreshControl, ScrollView } from "react-native";
import { C } from "@/lib/theme";
import { Frame } from "@/components/Scaffold";

export type TabKey = "shoots" | "garments" | "models" | "credits";

/** Space taken by the floating chrome, so tab content scrolls under it but never hides behind it. */
export type Chrome = { top: number; bottom: number; left: number };

export type TabProps = { chrome: Chrome; goTab: (t: TabKey) => void };

export function TabScroll({
  chrome,
  children,
  refreshing,
  onRefresh,
}: {
  chrome: Chrome;
  children: ReactNode;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  return (
    <ScrollView
      style={{ flex: 1 }}
      contentContainerStyle={{ paddingTop: chrome.top, paddingBottom: chrome.bottom, paddingLeft: chrome.left }}
      scrollIndicatorInsets={{ top: chrome.top - 20, bottom: chrome.bottom }}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={onRefresh}
          tintColor={C.red}
          colors={[C.red]}
          progressBackgroundColor={C.surface}
          progressViewOffset={chrome.top - 20}
        />
      }
    >
      <Frame>{children}</Frame>
    </ScrollView>
  );
}
