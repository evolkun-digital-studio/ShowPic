import { View } from "react-native";
import { router } from "expo-router";
import type { Shoot } from "@/lib/api";
import { useShoots } from "@/lib/queries";
import { C, formatDateTime, R } from "@/lib/theme";
import { RemoteImage } from "@/components/Media";
import { Badge, Button, Card, Empty, ErrorNote, Grid, LiveDot, Row, ScreenHeader, Skeleton, StatusBadge, T } from "@/components/ui";
import { TabScroll, type TabProps } from "./shared";

export function ShootsTab({ chrome, goTab }: TabProps) {
  const shoots = useShoots();
  const list = shoots.data;
  return (
    <TabScroll chrome={chrome} refreshing={shoots.isRefetching && !shoots.isLoading} onRefresh={() => void shoots.refetch()}>
      <ScreenHeader title="Shoots" action={<Button title="New" icon="plus" compact onPress={() => router.push("/shoots/new")} />} />
      <ErrorNote error={shoots.error} />
      {shoots.isLoading && (
        <Grid items={[0, 1, 2, 3]} min={320} keyOf={String} render={() => <Skeleton style={{ height: 176, borderRadius: R.lg }} />} />
      )}
      {list?.length === 0 && (
        <Empty
          icon="aperture"
          title="No shoots yet"
          action={<Button title="Add a garment" kind="glass" icon="plus" onPress={() => goTab("garments")} />}
        />
      )}
      {list && list.length > 0 && (
        <Grid items={list} min={320} max={3} keyOf={(s) => s.id} render={(s) => <ShootCard shoot={s} />} />
      )}
    </TabScroll>
  );
}

function ShootCard({ shoot: s }: { shoot: Shoot }) {
  const kept = s.outputs.filter((o) => o.kept).length;
  const busy = ["queued", "processing"].includes(s.status);
  const tiles = Array.from({ length: 4 }, (_, i) => s.outputs[i]);
  return (
    <Card onPress={() => router.push(`/shoots/${s.id}`)} padded={false}>
      <Row gap={0} style={{ alignItems: "stretch" }}>
        <View style={{ width: 132, padding: 8, flexDirection: "row", flexWrap: "wrap", gap: 4 }}>
          {tiles.map((o, i) => (
            <RemoteImage
              key={o?.id ?? i}
              uri={o?.image_url}
              cacheKey={o ? `out-${o.id}-${o.redo_count}` : undefined}
              style={{ width: 56, height: 78, borderRadius: 8 }}
            />
          ))}
        </View>
        <View style={{ flex: 1, paddingVertical: 16, paddingRight: 16, paddingLeft: 6, gap: 8 }}>
          <T v="title" numberOfLines={1}>
            {s.preset_name ?? "Shoot"}
          </T>
          <Row gap={6} wrap>
            {busy && <LiveDot />}
            <StatusBadge status={s.status} />
            {s.finalized && <Badge label="finalised" />}
          </Row>
          <T v="small" style={{ marginTop: "auto" }}>
            <T v="small" style={{ color: kept ? C.red : C.soft }}>{kept}</T>
            {`/${s.num_images} kept · ${formatDateTime(s.created_at)}`}
          </T>
        </View>
      </Row>
    </Card>
  );
}
