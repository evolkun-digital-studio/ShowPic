import { useState } from "react";
import { View } from "react-native";
import { router } from "expo-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, newIdempotencyKey, uploadFiles, type Garment, type PickedImage } from "@/lib/api";
import { useGarments } from "@/lib/queries";
import { R } from "@/lib/theme";
import { PhotoStrip, RemoteImage, usePhotoPicker } from "@/components/Media";
import { Sheet } from "@/components/Sheet";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  FieldLabel,
  Grid,
  haptic,
  Note,
  Pill,
  Progress,
  Row,
  ScreenHeader,
  Skeleton,
  StatusBadge,
  T,
} from "@/components/ui";
import { TabScroll, type TabProps } from "./shared";

const CATEGORIES = ["top", "shirt", "tshirt", "dress", "jacket", "coat", "trousers", "jeans", "skirt", "knitwear", "other"];
const CATEGORY_LABEL: Record<string, string> = { tshirt: "T-shirt" };
const MAX_PHOTOS = 5;

export function GarmentsTab({ chrome }: TabProps) {
  const garments = useGarments();
  const [adding, setAdding] = useState(false);
  const list = garments.data;
  return (
    <TabScroll chrome={chrome} refreshing={garments.isRefetching && !garments.isLoading} onRefresh={() => void garments.refetch()}>
      <ScreenHeader title="Garments" action={<Button title="Add" icon="plus" compact onPress={() => setAdding(true)} />} />
      <ErrorNote error={garments.error} />
      {garments.isLoading && (
        <Grid items={[0, 1, 2, 3]} min={160} keyOf={String} render={(_, w) => <Skeleton style={{ height: w * 1.33 + 70, borderRadius: R.lg }} />} />
      )}
      {list?.length === 0 && (
        <Empty
          icon="tag"
          title="No garments yet"
          action={<Button title="Add garment" kind="glass" icon="plus" onPress={() => setAdding(true)} />}
        />
      )}
      {list && list.length > 0 && (
        <Grid items={list} min={160} max={5} keyOf={(g) => g.id} render={(g, w) => <GarmentCard garment={g} width={w} />} />
      )}
      <AddGarmentSheet visible={adding} onClose={() => setAdding(false)} />
    </TabScroll>
  );
}

function GarmentCard({ garment: g, width }: { garment: Garment; width: number }) {
  return (
    <Card onPress={() => router.push(`/garments/${g.id}`)} padded={false}>
      <RemoteImage uri={g.clean_url ?? g.image_url} cacheKey={`g-${g.id}-${g.clean_url ? "c" : "s"}`} style={{ width: "100%", height: width * 1.33 }} />
      <View style={{ padding: 12, gap: 8 }}>
        <T v="heading" numberOfLines={1}>
          {g.name}
        </T>
        <Row gap={5} wrap>
          <StatusBadge status={g.status} />
          {g.status === "ready" && <Badge label={g.confirmed ? "confirmed" : "confirm details"} tone={g.confirmed ? "good" : "warn"} />}
          {(g.input_quality.warnings?.length ?? 0) > 0 && <Badge label="warnings" tone="warn" />}
        </Row>
      </View>
    </Card>
  );
}

function AddGarmentSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const pick = usePhotoPicker();
  const [name, setName] = useState("");
  const [category, setCategory] = useState("top");
  const [photos, setPhotos] = useState<(PickedImage & { id: string })[]>([]);
  const [progress, setProgress] = useState(0);

  const reset = () => {
    setName("");
    setCategory("top");
    setPhotos([]);
    setProgress(0);
  };

  const create = useMutation({
    mutationFn: async () => {
      const keys = await uploadFiles(photos, setProgress);
      return api.createGarment({ name: name.trim(), category, source_keys: keys });
    },
    onSuccess: (g) => {
      haptic.success();
      qc.setQueryData<Garment[]>(["garments"], (xs) => (xs ? [g, ...xs] : [g]));
      void qc.invalidateQueries({ queryKey: ["garments"] });
      reset();
      onClose();
    },
    onError: () => haptic.error(),
  });

  const addPhotos = async () => {
    const picked = await pick(MAX_PHOTOS - photos.length);
    setPhotos((xs) => [...xs, ...picked.map((p) => ({ ...p, id: newIdempotencyKey() }))].slice(0, MAX_PHOTOS));
  };

  return (
    <Sheet
      visible={visible}
      onClose={() => !create.isPending && onClose()}
      title="New garment"
      footer={
        <>
          {create.isPending && <Progress value={photos.length ? progress / photos.length : 0} />}
          <Button
            title={create.isPending ? `${progress}/${photos.length}` : "Upload"}
            icon="upload"
            full
            loading={create.isPending}
            disabled={!name.trim() || photos.length === 0}
            onPress={() => create.mutate()}
          />
        </>
      }
    >
      <Field value={name} onChangeText={(v) => setName(v.slice(0, 200))} placeholder="Name" autoCapitalize="sentences" accessibilityLabel="Name" />
      <View>
        <FieldLabel>Category</FieldLabel>
        <Row gap={8} wrap>
          {CATEGORIES.map((c) => (
            <Pill
              key={c}
              label={CATEGORY_LABEL[c] ?? c.charAt(0).toUpperCase() + c.slice(1)}
              selected={category === c}
              onPress={() => setCategory(c)}
            />
          ))}
        </Row>
      </View>
      <View>
        <FieldLabel right={<T v="caption">{`${photos.length}/${MAX_PHOTOS}`}</T>}>Photos</FieldLabel>
        <PhotoStrip
          photos={photos}
          max={MAX_PHOTOS}
          onAdd={addPhotos}
          onRemove={(id) => setPhotos((xs) => xs.filter((x) => x.id !== id))}
          disabled={create.isPending}
          addLabel="Front photo first"
        />
      </View>
      <ErrorNote error={create.error} />
    </Sheet>
  );
}
