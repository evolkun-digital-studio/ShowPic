import { useEffect, useState } from "react";
import { StyleSheet, View } from "react-native";
import EventSource from "react-native-sse";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type LookOptions, type Output, type RedoReason, type Shoot } from "@/lib/api";
import { shootBusy, useLookOptions, useShoot } from "@/lib/queries";
import { C, formatDateTime, R, useLayout } from "@/lib/theme";
import { DetailScaffold } from "@/components/Scaffold";
import { RemoteImage, Viewer } from "@/components/Media";
import { Sheet } from "@/components/Sheet";
import {
  Badge,
  Button,
  Card,
  ErrorNote,
  Eyebrow,
  Grid,
  haptic,
  Icon,
  LiveDot,
  Note,
  Press,
  Row,
  Skeleton,
  StatusBadge,
  T,
} from "@/components/ui";

const REASONS: { value: RedoReason; label: string }[] = [
  { value: "colour", label: "Colour is wrong" },
  { value: "logo", label: "Logo or text wrong" },
  { value: "print", label: "Print or pattern wrong" },
  { value: "fit", label: "Fit or length changed" },
  { value: "face", label: "Model looks different" },
  { value: "pose", label: "Bad pose or hands" },
  { value: "background", label: "Background" },
  { value: "other", label: "Something else" },
];

const MODE_SUBTITLE: Record<Shoot["prompt_mode"], string> = {
  realistic: "Realistic prompt",
  custom: "Custom prompt",
  reference: "Reference prompt",
};

const REF_GROUPS = [
  ["model", "Model look"],
  ["outfit", "Outfit styling"],
  ["pose", "Pose & scene"],
] as const;

/** Human labels for the shoot's chosen look; defaults ("auto"/"any") are left out. */
function lookBadges(look: Shoot["look"], options?: LookOptions): string[] {
  const label = (field: Exclude<keyof LookOptions, "max_extras">, value: string) =>
    options?.[field].find((o) => o.value === value)?.label ?? value.replace(/_/g, " ");
  const out: string[] = [];
  if (look.style && look.style !== "auto") out.push(label("style", look.style));
  for (const f of ["region", "gender", "age", "skin_tone", "body_type", "hair"] as const) {
    const v = look[f];
    if (v && v !== "any") out.push(f === "skin_tone" ? `${label(f, v)} skin` : f === "age" ? `age ${label(f, v)}` : label(f, v));
  }
  for (const e of look.extras ?? []) out.push(label("extras", e));
  if (look.vary_model) out.push("different person each image");
  return out;
}

/** Live updates via server-sent events; the query's 3 s polling is the fallback. */
function useShootEvents(id: string, active: boolean) {
  const qc = useQueryClient();
  const [live, setLive] = useState(false);
  useEffect(() => {
    if (!active) {
      setLive(false);
      return;
    }
    const es = new EventSource<"ready" | "update">(api.eventsUrl(id), { pollingInterval: 0, timeout: 0 });
    es.addEventListener("ready", () => setLive(true));
    es.addEventListener("update", () => void qc.invalidateQueries({ queryKey: ["shoot", id] }));
    es.addEventListener("error", () => setLive(false));
    return () => {
      es.removeAllEventListeners();
      es.close();
    };
  }, [id, active, qc]);
  return live;
}

export function ShootDetail({ id }: { id: string }) {
  const qc = useQueryClient();
  const shoot = useShoot(id);
  const s = shoot.data;
  const lookOptions = useLookOptions();
  const busy = shootBusy(s);
  const live = useShootEvents(id, busy);
  const [viewing, setViewing] = useState<Output | null>(null);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["shoot", id] });
    void qc.invalidateQueries({ queryKey: ["credits"] });
    void qc.invalidateQueries({ queryKey: ["shoots"] });
  };
  const finalize = useMutation({
    mutationFn: () => api.finalize(id),
    onSuccess: (data) => {
      haptic.success();
      qc.setQueryData(["shoot", id], data);
      refresh();
    },
    onError: () => haptic.error(),
  });

  const kept = s ? s.outputs.filter((o) => o.kept).length : 0;
  const perImage = s && s.num_images ? s.credits_held / s.num_images : 1;
  const returning = s ? Math.max(0, s.num_images - kept) * perImage : 0;
  const badges = s ? lookBadges(s.look ?? {}, lookOptions.data) : [];

  return (
    <DetailScaffold
      title={s?.preset_name ?? "Shoot"}
      refreshing={shoot.isRefetching && !busy}
      onRefresh={refresh}
      trailing={s ? <StatusBadge status={s.status} /> : undefined}
      dock={
        s && !s.finalized && s.status !== "failed" ? (
          <>
            <View style={{ flex: 1 }}>
              <T v="label" numberOfLines={1}>{`${kept}/${s.num_images} kept`}</T>
              {!busy && returning > 0 && <T v="caption" numberOfLines={1}>{`+${returning} credits back`}</T>}
            </View>
            <Button
              title="Finish"
              icon="check"
              kind="accent"
              loading={finalize.isPending}
              disabled={busy}
              onPress={() => finalize.mutate()}
            />
          </>
        ) : undefined
      }
    >
      <ErrorNote error={shoot.error} />
      {!s && shoot.isLoading && (
        <View style={{ gap: 16 }}>
          <Skeleton style={{ height: 90 }} />
          <Grid items={[0, 1, 2, 3]} min={160} keyOf={String} render={(_, w) => <Skeleton style={{ height: w * 1.5, borderRadius: R.lg }} />} />
        </View>
      )}
      {s && (
        <View style={{ gap: 18 }}>
          <View style={{ gap: 8 }}>
            <T v="display">{s.preset_name ?? "Shoot"}</T>
            <T v="caption">{`${formatDateTime(s.created_at)} · ${MODE_SUBTITLE[s.prompt_mode] ?? s.prompt_mode}`}</T>
            <Row gap={8} wrap>
              {busy && <LiveDot color={live ? C.red : C.mute} />}
              {s.finalized && <Badge label="finalised" />}
              <Badge label={`${kept}/${s.num_images} kept`} tone={kept ? "accent" : "neutral"} />
            </Row>
          </View>

          {badges.length > 0 && (
            <Row gap={6} wrap>
              {badges.map((b) => (
                <Badge key={b} label={b} />
              ))}
            </Row>
          )}

          <References shoot={s} />

          {s.prompt_mode === "custom" && s.custom_prompt && (
            <T v="body" style={{ color: C.white }}>
              {`“${s.custom_prompt}”`}
            </T>
          )}
          {s.error && <ErrorNote error={new Error(s.error)} />}
          <ErrorNote error={finalize.error} />

          <Grid
            items={s.outputs}
            min={160}
            max={4}
            gap={12}
            keyOf={(o) => o.id}
            render={(o, w) => <OutputCard shoot={s} output={o} width={w} onChange={refresh} onView={() => setViewing(o)} />}
          />
        </View>
      )}
      <Viewer
        uri={viewing?.image_url ?? null}
        cacheKey={viewing ? `out-${viewing.id}-${viewing.redo_count}` : undefined}
        onClose={() => setViewing(null)}
      />
    </DetailScaffold>
  );
}

function References({ shoot }: { shoot: Shoot }) {
  const refs = shoot.references ?? [];
  if (shoot.prompt_mode !== "reference" || !refs.length) return null;
  return (
    <Card>
      <View style={{ gap: 16 }}>
        {REF_GROUPS.map(([role, title]) => {
          const mine = refs.filter((r) => r.role === role);
          if (!mine.length) return null;
          return (
            <View key={role} style={{ gap: 8 }}>
              <Eyebrow>{title}</Eyebrow>
              <Row gap={8} wrap>
                {mine.map((r) => (
                  <RemoteImage key={r.key} uri={r.url} cacheKey={`ref-${r.key}`} style={{ width: 56, height: 74, borderRadius: 10 }} />
                ))}
              </Row>
            </View>
          );
        })}
        {shoot.custom_prompt && (
          <T v="small">{`“${shoot.custom_prompt}”`}</T>
        )}
      </View>
    </Card>
  );
}

function OutputCard({
  shoot,
  output: o,
  width,
  onChange,
  onView,
}: {
  shoot: Shoot;
  output: Output;
  width: number;
  onChange: () => void;
  onView: () => void;
}) {
  const { isCompact } = useLayout();
  const [askReason, setAskReason] = useState(false);
  const keep = useMutation({
    mutationFn: () => api.keep(shoot.id, o.id),
    onSuccess: () => {
      haptic.success();
      onChange();
    },
    onError: () => haptic.error(),
  });
  const redo = useMutation({
    mutationFn: (r: RedoReason) => api.redo(shoot.id, o.id, r),
    onSuccess: () => {
      setAskReason(false);
      onChange();
    },
    onError: () => haptic.error(),
  });
  const generating = ["pending", "generating"].includes(o.status);
  const canAct = !shoot.finalized && !o.kept && ["ready", "needs_review", "failed"].includes(o.status);
  const h = width * 1.5;

  return (
    <View
      style={[
        styles.output,
        o.kept && { borderColor: C.red, borderWidth: 1.5 },
      ]}
    >
      <Press onPress={() => o.image_url && !generating && onView()} scaleTo={0.985} accessibilityLabel={`Output ${o.position + 1}, open full screen`}>
        {generating ? (
          <Skeleton style={{ width: "100%", height: h, borderRadius: 0 }} />
        ) : (
          <RemoteImage uri={o.image_url} cacheKey={`out-${o.id}-${o.redo_count}`} style={{ width: "100%", height: h }} />
        )}
        {generating && (
          <View style={[StyleSheet.absoluteFill, { alignItems: "center", justifyContent: "center" }]}>
            <LiveDot color={C.red} />
          </View>
        )}
        {o.kept && (
          <View style={styles.kept}>
            <Icon name="check" size={12} color={C.white} />
            <T v="caption" style={{ color: C.white, fontFamily: "Montserrat_600SemiBold" }}>
              Kept
            </T>
          </View>
        )}
      </Press>
      <View style={{ padding: 10, gap: 8 }}>
        <Row gap={6} wrap>
          <StatusBadge status={o.status} label={o.status === "needs_review" ? "check closely" : undefined} />
          {o.qa_score !== null && <T v="caption">{`${Math.round(o.qa_score * 100)}%`}</T>}
        </Row>
        {o.status === "failed" && o.qa_details.error && (
          <T v="caption" style={{ color: C.red }}>
            {o.qa_details.error}
          </T>
        )}
        {o.status !== "failed" && o.qa_details.low_confidence && (
          <T v="caption" style={{ color: C.red }}>
            Low accuracy, check before keeping.
          </T>
        )}
        {canAct && (
          <View style={{ flexDirection: isCompact && width < 175 ? "column" : "row", gap: 6 }}>
            {o.status !== "failed" && (
              <Button title="Keep" compact loading={keep.isPending} onPress={() => keep.mutate()} style={{ flex: 1 }} />
            )}
            <Button
              title={`Redo (${o.redos_left})`}
              kind="glass"
              compact
              disabled={o.redos_left === 0}
              onPress={() => setAskReason(true)}
              style={{ flex: 1 }}
            />
          </View>
        )}
        <ErrorNote error={keep.error || redo.error} />
      </View>

      <Sheet
        visible={askReason}
        onClose={() => !redo.isPending && setAskReason(false)}
        title="What's wrong?"
      >
        <View style={{ gap: 6 }}>
          {REASONS.map((r) => (
            <Press
              key={r.value}
              disabled={redo.isPending}
              onPress={() => redo.mutate(r.value)}
              scaleTo={0.99}
              style={styles.reason}
            >
              <T v="label" style={{ flex: 1 }}>
                {r.label}
              </T>
              {redo.isPending && redo.variables === r.value ? (
                <LiveDot color={C.red} />
              ) : (
                <Icon name="rotate-ccw" size={15} color={C.mute} />
              )}
            </Press>
          ))}
        </View>
        <ErrorNote error={redo.error} />
      </Sheet>
    </View>
  );
}

const styles = StyleSheet.create({
  output: {
    borderRadius: R.lg,
    overflow: "hidden",
    backgroundColor: C.fill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.lineStrong,
  },
  kept: {
    position: "absolute",
    top: 10,
    left: 10,
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: 12,
    backgroundColor: C.red,
  },
  reason: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 15,
    borderRadius: R.md,
    backgroundColor: C.fill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
  },
});
