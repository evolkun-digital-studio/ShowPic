import { useEffect, useRef, useState } from "react";
import { Animated, Text, View } from "react-native";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Credits } from "@/lib/api";
import { DEV_TOOLS } from "@/lib/config";
import { useCredits } from "@/lib/queries";
import { C, F, formatDateTime, useLayout } from "@/lib/theme";
import { Button, Card, Empty, ErrorNote, Eyebrow, Hairline, haptic, Row, ScreenHeader, Skeleton, T } from "@/components/ui";
import { TabScroll, type TabProps } from "./shared";

const LABELS: Record<string, string> = {
  grant: "Credits added",
  purchase: "Purchase",
  hold: "Held for shoot",
  capture: "Image kept",
  release: "Returned",
  refund: "Refund",
  adjust: "Adjustment",
};

/** Counts up/down to the new balance so a change is noticed, not just displayed. */
function useCountTo(target: number | undefined) {
  const v = useRef(new Animated.Value(target ?? 0)).current;
  const [shown, setShown] = useState(target ?? 0);
  useEffect(() => {
    const id = v.addListener(({ value }) => setShown(Math.round(value)));
    return () => v.removeListener(id);
  }, [v]);
  useEffect(() => {
    if (target === undefined) return;
    Animated.timing(v, { toValue: target, duration: 700, useNativeDriver: false }).start();
  }, [target, v]);
  return shown;
}

export function CreditsTab({ chrome }: TabProps) {
  const qc = useQueryClient();
  const { isWide, display } = useLayout();
  const credits = useCredits();
  const balance = useCountTo(credits.data?.balance);
  const grant = useMutation({
    mutationFn: () => api.devGrant(50),
    onSuccess: (d) => {
      haptic.success();
      qc.setQueryData<Credits>(["credits"], d);
    },
    onError: () => haptic.error(),
  });

  const balanceCard = (
    <Card>
      {credits.isLoading ? (
        <Skeleton style={{ height: 80, width: 140 }} />
      ) : (
        <Row gap={10} style={{ alignItems: "flex-end" }}>
          <Text style={{ fontFamily: F.bold, fontSize: display(72), lineHeight: display(80), letterSpacing: -2, color: C.white }}>{balance}</Text>
          <T v="small" style={{ marginBottom: display(16) }}>
            credits
          </T>
        </Row>
      )}
      {DEV_TOOLS && (
        <View style={{ marginTop: 18, gap: 10 }}>
          <Button title="Add 50 test credits" kind="glass" icon="zap" loading={grant.isPending} onPress={() => grant.mutate()} />
          <ErrorNote error={grant.error} />
        </View>
      )}
    </Card>
  );

  const entries = credits.data?.entries ?? [];
  const ledger = (
    <Card padded={false}>
      <View style={{ paddingHorizontal: 18, paddingTop: 18, paddingBottom: 10 }}>
        <Eyebrow>History</Eyebrow>
      </View>
      {credits.isLoading && (
        <View style={{ padding: 18, gap: 12 }}>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} style={{ height: 22 }} />
          ))}
        </View>
      )}
      {!credits.isLoading && entries.length === 0 && (
        <View style={{ padding: 18 }}>
          <Empty icon="credit-card" title="No activity yet" />
        </View>
      )}
      {entries.map((e, i) => (
        <View key={e.id}>
          {i > 0 && <Hairline style={{ marginHorizontal: 18 }} />}
          <Row style={{ paddingHorizontal: 18, paddingVertical: 14, justifyContent: "space-between" }} gap={14}>
            <View style={{ flex: 1, gap: 2 }}>
              <T v="label">
                {LABELS[e.type] ?? e.type}
                {e.note ? <T v="small" style={{ color: C.mute }}>{` · ${e.note}`}</T> : null}
              </T>
              <T v="caption">{formatDateTime(e.created_at)}</T>
            </View>
            <Text style={{ fontFamily: F.semibold, fontSize: 15, color: e.amount > 0 ? C.red : C.white }}>
              {e.amount > 0 ? `+${e.amount}` : e.amount}
            </Text>
          </Row>
        </View>
      ))}
    </Card>
  );

  return (
    <TabScroll chrome={chrome} refreshing={credits.isRefetching && !credits.isLoading} onRefresh={() => void credits.refetch()}>
      <ScreenHeader title="Credits" />
      <ErrorNote error={credits.error} />
      <View style={{ flexDirection: isWide ? "row" : "column", alignItems: "flex-start", gap: 16 }}>
        <View style={{ width: isWide ? undefined : "100%", flex: isWide ? 0.8 : undefined }}>{balanceCard}</View>
        <View style={{ width: isWide ? undefined : "100%", flex: isWide ? 1.2 : undefined }}>{ledger}</View>
      </View>
    </TabScroll>
  );
}
