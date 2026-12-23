import { useEffect, useState } from "react";
import { View } from "react-native";
import { router } from "expo-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Garment } from "@/lib/api";
import { useGarment } from "@/lib/queries";
import { C, formatDate, R, useLayout } from "@/lib/theme";
import { DetailScaffold } from "@/components/Scaffold";
import { RemoteImage, Viewer } from "@/components/Media";
import { Select } from "@/components/Sheet";
import {
  Badge,
  Button,
  Card,
  ErrorNote,
  Eyebrow,
  Field,
  FieldLabel,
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

const ISSUE_TEXT: Record<string, string> = {
  too_small: "Image is too small (under 400 px). Upload a larger photo.",
  very_blurry: "Image is too blurry to read details.",
  low_resolution: "Image is smaller than 768 px; fine details like logos may be less accurate.",
  blurry: "Image looks blurry. Retake with the garment in focus.",
  too_dark: "Image is too dark.",
  too_bright: "Image is overexposed.",
  clipped_exposure: "Large areas are pure black or white; details may be lost.",
  moderation: "This image was blocked by content moderation.",
  unreadable_image: "This file could not be read as an image.",
};

const PATTERNS = ["", "solid", "stripes", "check", "print", "logo", "other"].map((p) => ({
  value: p,
  label: p ? p.charAt(0).toUpperCase() + p.slice(1) : "Not set",
}));

export function GarmentDetail({ id }: { id: string }) {
  const { isWide, content } = useLayout();
  const garment = useGarment(id);
  const g = garment.data;
  const [viewing, setViewing] = useState(false);

  const image = g ? g.clean_url ?? g.image_url : null;
  const cacheKey = g ? `g-${g.id}-${g.clean_url ? "c" : "s"}` : undefined;
  const imageW = isWide ? Math.min(460, content * 0.42) : content;

  return (
    <DetailScaffold
      title={g?.name ?? "Garment"}
      refreshing={garment.isRefetching}
      onRefresh={() => void garment.refetch()}
      dock={
        g?.status === "ready" ? (
          <Button title="New shoot" icon="aperture" full style={{ flex: 1 }} onPress={() => router.push(`/shoots/new?garment=${g.id}`)} />
        ) : undefined
      }
    >
      <ErrorNote error={garment.error} />
      {!g && garment.isLoading && (
        <View style={{ flexDirection: isWide ? "row" : "column", gap: 20 }}>
          <Skeleton style={{ width: imageW, height: imageW * 1.25, borderRadius: R.xl }} />
          <View style={{ flex: 1, gap: 14 }}>
            <Skeleton style={{ height: 140 }} />
            <Skeleton style={{ height: 320 }} />
          </View>
        </View>
      )}
      {g && (
        <>
          <View style={{ gap: 4, marginBottom: 20 }}>
            <T v="display">{g.name}</T>
            <T v="caption" style={{ textTransform: "capitalize" }}>{`${g.category} · ${formatDate(g.created_at)}`}</T>
          </View>
          <View style={{ flexDirection: isWide ? "row" : "column", alignItems: "flex-start", gap: 20 }}>
            <Press onPress={() => image && setViewing(true)} scaleTo={0.99} accessibilityLabel="View photo full screen">
              <RemoteImage uri={image} cacheKey={cacheKey} fit="cover" style={{ width: imageW, height: imageW * 1.25, borderRadius: R.xl }} />
              {image && (
                <View style={{ position: "absolute", right: 12, bottom: 12, padding: 8, borderRadius: 16, backgroundColor: "rgba(0,0,0,0.6)" }}>
                  <Icon name="maximize-2" size={14} />
                </View>
              )}
            </Press>
            <View style={{ flex: isWide ? 1 : undefined, width: isWide ? undefined : "100%", gap: 16 }}>
              <InputCheck garment={g} />
              {g.status === "ready" && <ConfirmCard garment={g} />}
            </View>
          </View>
        </>
      )}
      <Viewer uri={viewing ? image : null} cacheKey={cacheKey} onClose={() => setViewing(false)} />
    </DetailScaffold>
  );
}

function InputCheck({ garment: g }: { garment: Garment }) {
  const qc = useQueryClient();
  const reanalyse = useMutation({
    mutationFn: () => api.reanalyse(g.id),
    onSuccess: (data) => {
      qc.setQueryData(["garment", g.id], data);
      void qc.invalidateQueries({ queryKey: ["garments"] });
    },
  });
  const issues = g.input_quality.issues ?? [];
  const warnings = g.input_quality.warnings ?? [];
  return (
    <Card>
      <Row style={{ justifyContent: "space-between" }}>
        <T v="title">Photo</T>
        <StatusBadge status={g.status} />
      </Row>
      <View style={{ gap: 10, marginTop: 14 }}>
        {g.status === "analysing" && (
          <Row gap={8}>
            <LiveDot color={C.red} />
            <T v="small">Analysing…</T>
          </Row>
        )}
        {issues.map((i) => (
          <Note key={i} tone="bad" icon="x">
            {ISSUE_TEXT[i] ?? i}
          </Note>
        ))}
        {warnings.length > 0 && (
          <Note tone="warn" icon="alert-triangle">
            {warnings.map((w) => ISSUE_TEXT[w] ?? w).join("\n")}
          </Note>
        )}
        {g.status === "rejected" && (
          <>
            <Button title="Check again" kind="glass" icon="refresh-cw" loading={reanalyse.isPending} onPress={() => reanalyse.mutate()} />
            <ErrorNote error={reanalyse.error} />
          </>
        )}
        {g.garment_json.colours && g.garment_json.colours.length > 0 && (
          <View style={{ marginTop: 4 }}>
            <Row gap={14} wrap>
              {g.garment_json.colours.map((col) => (
                <Row key={col.hex} gap={8}>
                  <View
                    style={{ width: 26, height: 26, borderRadius: 13, backgroundColor: col.hex, borderWidth: 1, borderColor: C.lineStrong }}
                  />
                  <View>
                    <T v="label">{col.hex.toUpperCase()}</T>
                    <T v="caption">{`${Math.round(col.share * 100)}%`}</T>
                  </View>
                </Row>
              ))}
            </Row>
          </View>
        )}
      </View>
    </Card>
  );
}

function ConfirmCard({ garment: g }: { garment: Garment }) {
  const qc = useQueryClient();
  const c = g.garment_json.confirmed ?? {};
  const [colours, setColours] = useState(c.colour_names?.join(", ") ?? "");
  const [material, setMaterial] = useState(c.material ?? "");
  const [pattern, setPattern] = useState(c.pattern ?? "");
  const [notes, setNotes] = useState(c.notes ?? "");
  const [mustKeep, setMustKeep] = useState<string[]>(c.must_keep ?? []);
  const [draft, setDraft] = useState("");

  // Keep the form in sync if the server copy changes (e.g. confirmed from the web meanwhile).
  useEffect(() => {
    if (c.must_keep) setMustKeep(c.must_keep);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(c.must_keep)]);

  const addDraft = () => {
    const v = draft.trim();
    if (v && !mustKeep.includes(v)) setMustKeep([...mustKeep, v]);
    setDraft("");
  };

  const confirm = useMutation({
    mutationFn: () =>
      api.confirmGarment(g.id, {
        colour_names: colours.split(",").map((s) => s.trim()).filter(Boolean),
        material: material.trim() || undefined,
        pattern: pattern || undefined,
        must_keep: draft.trim() ? [...mustKeep, draft.trim()] : mustKeep,
        notes: notes.trim() || undefined,
      }),
    onSuccess: (data) => {
      haptic.success();
      setDraft("");
      qc.setQueryData(["garment", g.id], data);
      void qc.invalidateQueries({ queryKey: ["garments"] });
    },
    onError: () => haptic.error(),
  });

  return (
    <Card>
      <Row style={{ justifyContent: "space-between" }}>
        <T v="title">Details</T>
        {g.confirmed && <Badge label="confirmed" tone="good" />}
      </Row>
      <View style={{ gap: 16, marginTop: 18 }}>
        <Field label="Colours" value={colours} onChangeText={setColours} placeholder="navy, white" autoCapitalize="none" />
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Material" value={material} onChangeText={setMaterial} placeholder="linen" containerStyle={{ flex: 1 }} />
          <View style={{ flex: 1 }}>
            <Select label="Pattern" value={pattern} options={PATTERNS} onChange={setPattern} />
          </View>
        </View>
        <View>
          <FieldLabel>Must keep</FieldLabel>
          {mustKeep.length > 0 && (
            <Row gap={8} wrap style={{ marginBottom: 10 }}>
              {mustKeep.map((m) => (
                <Press
                  key={m}
                  onPress={() => setMustKeep(mustKeep.filter((x) => x !== m))}
                  accessibilityLabel={`Remove ${m}`}
                  style={{
                    flexDirection: "row",
                    alignItems: "center",
                    gap: 6,
                    paddingLeft: 12,
                    paddingRight: 9,
                    height: 32,
                    borderRadius: 16,
                    borderWidth: 1,
                    borderColor: C.red,
                  }}
                >
                  <T v="label">{m}</T>
                  <Icon name="x" size={13} color={C.red} />
                </Press>
              ))}
            </Row>
          )}
          <Row gap={8}>
            <Field
              value={draft}
              onChangeText={setDraft}
              placeholder="e.g. chest logo"
              returnKeyType="done"
              onSubmitEditing={addDraft}
              submitBehavior="submit"
              containerStyle={{ flex: 1 }}
            />
            <Button title="Add" kind="glass" compact onPress={addDraft} disabled={!draft.trim()} style={{ height: 48 }} />
          </Row>
        </View>
        <Field label="Notes" value={notes} onChangeText={setNotes} placeholder="Worn untucked" />
        <ErrorNote error={confirm.error} />
        <Button
          title={g.confirmed ? "Update" : "Confirm"}
          icon="check"
          loading={confirm.isPending}
          onPress={() => confirm.mutate()}
        />
      </View>
    </Card>
  );
}
