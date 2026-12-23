import { useRef, useState } from "react";
import { Animated, StyleSheet, Text, View } from "react-native";
import { signOut, useCredits, useMe } from "@/lib/queries";
import { C, F, MAX_WIDTH, R, useLayout } from "@/lib/theme";
import { Backdrop } from "@/components/Glass";
import { Sheet } from "@/components/Sheet";
import { TOP_BAR } from "@/components/Scaffold";
import { Button, Hairline, Icon, Press, Row, T, type IconName } from "@/components/ui";
import { BrandModelsTab } from "./BrandModelsTab";
import { CreditsTab } from "./CreditsTab";
import { GarmentsTab } from "./GarmentsTab";
import { ShootsTab } from "./ShootsTab";
import type { Chrome, TabKey } from "./shared";

const TABS: { key: TabKey; label: string; icon: IconName }[] = [
  { key: "shoots", label: "Shoots", icon: "aperture" },
  { key: "garments", label: "Garments", icon: "tag" },
  { key: "models", label: "Models", icon: "users" },
  { key: "credits", label: "Credits", icon: "credit-card" },
];

const RAIL = 88;
const TAB_BAR = 58;

export function Home() {
  const { insets, rail, gutter } = useLayout();
  const [tab, setTab] = useState<TabKey>("shoots");
  // Tabs stay mounted once visited: switching back is instant and keeps scroll position.
  const [visited, setVisited] = useState<Set<TabKey>>(new Set(["shoots"]));
  const [account, setAccount] = useState(false);
  const fade = useRef(new Animated.Value(1)).current;

  const goTab = (t: TabKey) => {
    if (t === tab) return;
    fade.setValue(0.5);
    setVisited((v) => new Set(v).add(t));
    setTab(t);
    Animated.timing(fade, { toValue: 1, duration: 180, useNativeDriver: true }).start();
  };

  const chrome: Chrome = {
    top: insets.top + TOP_BAR + 16,
    bottom: rail ? insets.bottom + 32 : insets.bottom + TAB_BAR + 28,
    left: rail ? RAIL + insets.left : 0,
  };

  return (
    <Backdrop>
      <Animated.View style={{ flex: 1, opacity: fade }}>
        {TABS.map(({ key }) =>
          visited.has(key) ? (
            <View key={key} style={[StyleSheet.absoluteFill, { display: key === tab ? "flex" : "none" }]}>
              {key === "shoots" && <ShootsTab chrome={chrome} goTab={goTab} />}
              {key === "garments" && <GarmentsTab chrome={chrome} goTab={goTab} />}
              {key === "models" && <BrandModelsTab chrome={chrome} goTab={goTab} />}
              {key === "credits" && <CreditsTab chrome={chrome} goTab={goTab} />}
            </View>
          ) : null,
        )}
      </Animated.View>

      {/* Top bar: wordmark, credits, account */}
      <View style={[styles.top, { paddingTop: insets.top, paddingLeft: chrome.left }]}>
        <View style={[styles.topInner, { paddingHorizontal: gutter }]}>
          <Text style={styles.wordmark}>
            showpic<Text style={{ color: C.red }}>.</Text>
          </Text>
          <CreditsPill onPress={() => goTab("credits")} />
          <Avatar onPress={() => setAccount(true)} />
        </View>
      </View>

      {/* Navigation: bottom bar on phones and small tablets, side rail on large tablets */}
      {rail ? (
        <View style={[styles.rail, { paddingLeft: insets.left, paddingTop: insets.top + TOP_BAR + 16 }]}>
          {TABS.map((t) => (
            <TabButton key={t.key} label={t.label} icon={t.icon} active={tab === t.key} onPress={() => goTab(t.key)} vertical />
          ))}
        </View>
      ) : (
        <View style={[styles.bar, { paddingBottom: insets.bottom }]}>
          <View style={styles.barInner}>
            {TABS.map((t) => (
              <TabButton key={t.key} label={t.label} icon={t.icon} active={tab === t.key} onPress={() => goTab(t.key)} />
            ))}
          </View>
        </View>
      )}

      <AccountSheet visible={account} onClose={() => setAccount(false)} />
    </Backdrop>
  );
}

function TabButton({
  label,
  icon,
  active,
  onPress,
  vertical,
}: {
  label: string;
  icon: IconName;
  active: boolean;
  onPress: () => void;
  vertical?: boolean;
}) {
  return (
    <Press
      onPress={onPress}
      accessibilityRole="tab"
      accessibilityState={{ selected: active }}
      accessibilityLabel={label}
      style={[{ height: vertical ? 64 : TAB_BAR, alignItems: "center", justifyContent: "center", gap: 4 }, vertical ? { width: RAIL } : { flex: 1 }]}
      scaleTo={0.92}
    >
      <Icon name={icon} size={20} color={active ? C.red : C.mute} />
      <Text
        numberOfLines={1}
        maxFontSizeMultiplier={1.2}
        style={{ fontFamily: active ? F.semibold : F.medium, fontSize: 10, color: active ? C.white : C.mute }}
      >
        {label}
      </Text>
    </Press>
  );
}

function CreditsPill({ onPress }: { onPress: () => void }) {
  const credits = useCredits(true);
  return (
    <Press onPress={onPress} accessibilityLabel={`${credits.data?.balance ?? 0} credits`} style={styles.credits}>
      <Icon name="zap" size={13} color={C.red} />
      <Text style={{ fontFamily: F.semibold, fontSize: 13, color: C.white }}>{credits.data?.balance ?? "–"}</Text>
    </Press>
  );
}

function Avatar({ onPress }: { onPress: () => void }) {
  const me = useMe();
  const letter = (me.data?.name || me.data?.email || "?").trim().charAt(0).toUpperCase();
  return (
    <Press onPress={onPress} accessibilityLabel="Account" style={styles.avatar}>
      <Text style={{ fontFamily: F.semibold, fontSize: 14, color: C.black }}>{letter}</Text>
    </Press>
  );
}

function AccountSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const me = useMe();
  const m = me.data;
  const rows: [string, string | undefined][] = [
    ["Email", m?.email],
    ["Workspace", m?.workspace_name],
    ["Plan", m?.plan],
  ];
  return (
    <Sheet
      visible={visible}
      onClose={onClose}
      title={m?.name || "Account"}
      footer={
        <Button
          title="Sign out"
          kind="danger"
          icon="log-out"
          full
          onPress={() => {
            onClose();
            void signOut();
          }}
        />
      }
    >
      <View>
        {rows.map(([k, v], i) => (
          <View key={k}>
            {i > 0 && <Hairline />}
            <Row style={{ justifyContent: "space-between", paddingVertical: 14 }}>
              <T v="small">{k}</T>
              <T v="label" style={{ textTransform: k === "Email" ? "none" : "capitalize" }}>
                {v ?? "…"}
              </T>
            </Row>
          </View>
        ))}
      </View>
    </Sheet>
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
  topInner: {
    width: "100%",
    maxWidth: MAX_WIDTH,
    alignSelf: "center",
    height: TOP_BAR,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  wordmark: { flex: 1, fontFamily: F.bold, fontSize: 20, color: C.white, letterSpacing: -0.6 },
  credits: {
    height: 32,
    paddingHorizontal: 12,
    borderRadius: R.pill,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderColor: C.lineStrong,
  },
  avatar: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: C.white,
  },
  bar: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: C.black,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: C.line,
  },
  barInner: { width: "100%", maxWidth: 560, alignSelf: "center", flexDirection: "row" },
  rail: {
    position: "absolute",
    left: 0,
    top: 0,
    bottom: 0,
    backgroundColor: C.black,
    borderRightWidth: StyleSheet.hairlineWidth,
    borderRightColor: C.line,
    gap: 4,
  },
});
