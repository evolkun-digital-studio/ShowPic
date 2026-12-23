import { useState } from "react";
import { View } from "react-native";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, newIdempotencyKey, uploadFiles, type BrandModel, type PickedImage } from "@/lib/api";
import { useBrandModels } from "@/lib/queries";
import { C, R, useLayout } from "@/lib/theme";
import { PhotoStrip, RemoteImage, usePhotoPicker } from "@/components/Media";
import { Sheet } from "@/components/Sheet";
import {
  Button,
  Card,
  Check,
  Empty,
  ErrorNote,
  Field,
  FieldLabel,
  Grid,
  haptic,
  Note,
  Row,
  ScreenHeader,
  Skeleton,
  T,
} from "@/components/ui";
import { TabScroll, type TabProps } from "./shared";

const ATTRS: [key: string, label: string, placeholder: string][] = [
  ["age_range", "Age range", "25-30"],
  ["hair", "Hair", "short, dark"],
  ["build", "Build", "athletic"],
  ["look", "Look", "natural makeup"],
];
const MAX_PHOTOS = 6;

export function BrandModelsTab({ chrome }: TabProps) {
  const models = useBrandModels();
  const [adding, setAdding] = useState(false);
  const list = models.data;
  return (
    <TabScroll chrome={chrome} refreshing={models.isRefetching && !models.isLoading} onRefresh={() => void models.refetch()}>
      <ScreenHeader title="Models" action={<Button title="New" icon="plus" compact onPress={() => setAdding(true)} />} />
      <ErrorNote error={models.error} />
      {models.isLoading && (
        <Grid items={[0, 1, 2]} min={280} keyOf={String} render={() => <Skeleton style={{ height: 190, borderRadius: R.lg }} />} />
      )}
      {list?.length === 0 && (
        <Empty
          icon="users"
          title="No models yet"
          action={<Button title="New model" kind="glass" icon="plus" onPress={() => setAdding(true)} />}
        />
      )}
      {list && list.length > 0 && (
        <Grid items={list} min={280} max={4} keyOf={(m) => m.id} render={(m) => <ModelCard model={m} />} />
      )}
      <NewModelSheet visible={adding} onClose={() => setAdding(false)} />
    </TabScroll>
  );
}

function ModelCard({ model: m }: { model: BrandModel }) {
  const attrs = Object.entries(m.attributes)
    .map(([k, v]) => `${k.replace("_", " ")}: ${v}`)
    .join(" · ");
  const refs = m.reference_urls.slice(0, 3);
  return (
    <Card>
      <Row gap={8}>
        {refs.length > 0 ? (
          refs.map((u, i) => <RemoteImage key={i} uri={u} cacheKey={`bm-${m.id}-${m.version}-${i}`} style={{ width: 64, height: 84, borderRadius: 10 }} />)
        ) : (
          <View style={{ width: 64, height: 84, borderRadius: 10, backgroundColor: C.surface, alignItems: "center", justifyContent: "center" }}>
            <T v="title" style={{ color: C.red }}>
              {m.name.charAt(0).toUpperCase()}
            </T>
          </View>
        )}
      </Row>
      <T v="title" style={{ marginTop: 14 }}>
        {m.name}
      </T>
      {attrs ? (
        <T v="small" style={{ marginTop: 4 }}>
          {attrs}
        </T>
      ) : null}
    </Card>
  );
}

function NewModelSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const { isCompact } = useLayout();
  const pick = usePhotoPicker();
  const [name, setName] = useState("");
  const [attrs, setAttrs] = useState<Record<string, string>>({});
  const [photos, setPhotos] = useState<(PickedImage & { id: string })[]>([]);
  const [realPerson, setRealPerson] = useState(false);
  const [consent, setConsent] = useState(false);

  const reset = () => {
    setName("");
    setAttrs({});
    setPhotos([]);
    setRealPerson(false);
    setConsent(false);
  };

  const create = useMutation({
    mutationFn: async () => {
      const keys = photos.length ? await uploadFiles(photos) : [];
      const attributes: Record<string, string> = {};
      for (const [k] of ATTRS) {
        const v = (attrs[k] ?? "").trim();
        if (v) attributes[k] = v;
      }
      return api.createBrandModel({
        name: name.trim(),
        reference_keys: keys,
        attributes,
        real_person: photos.length > 0 && realPerson,
        consent_confirmed: photos.length > 0 && realPerson && consent,
      });
    },
    onSuccess: () => {
      haptic.success();
      void qc.invalidateQueries({ queryKey: ["brand-models"] });
      reset();
      onClose();
    },
    onError: () => haptic.error(),
  });

  const needsConsent = photos.length > 0 && realPerson && !consent;

  return (
    <Sheet
      visible={visible}
      onClose={() => !create.isPending && onClose()}
      title="New model"
      footer={
        <Button
          title="Create"
          full
          loading={create.isPending}
          disabled={!name.trim() || needsConsent}
          onPress={() => create.mutate()}
        />
      }
    >
      <Field value={name} onChangeText={(v) => setName(v.slice(0, 200))} placeholder="Name" autoCapitalize="words" accessibilityLabel="Name" />
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {ATTRS.map(([k, label]) => (
          <Field
            key={k}
            value={attrs[k] ?? ""}
            onChangeText={(v) => setAttrs((a) => ({ ...a, [k]: v }))}
            placeholder={label}
            accessibilityLabel={label}
            containerStyle={{ flexBasis: isCompact ? "46%" : "47%", flexGrow: 1 }}
          />
        ))}
      </View>
      <View>
        <FieldLabel right={<T v="caption">{`${photos.length}/${MAX_PHOTOS}`}</T>}>Photos</FieldLabel>
        <PhotoStrip
          photos={photos}
          max={MAX_PHOTOS}
          onAdd={async () => {
            const picked = await pick(MAX_PHOTOS - photos.length);
            setPhotos((xs) => [...xs, ...picked.map((p) => ({ ...p, id: newIdempotencyKey() }))].slice(0, MAX_PHOTOS));
          }}
          onRemove={(id) => setPhotos((xs) => xs.filter((x) => x.id !== id))}
          disabled={create.isPending}
          addLabel="Add photos"
        />
      </View>
      {photos.length > 0 && (
        <View style={{ gap: 4 }}>
          <Check label="Real person" checked={realPerson} onChange={setRealPerson} />
          {realPerson && (
            <Check
              label="I have their written consent"
              checked={consent}
              onChange={setConsent}
              tone="warn"
            />
          )}
        </View>
      )}
      <ErrorNote error={create.error} />
    </Sheet>
  );
}
