import { useState } from "react";
import { ActivityIndicator, Alert, Modal, ScrollView, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { ACCEPTED_MIMES, type PickedImage } from "@/lib/api";
import { C, F, R, useLayout } from "@/lib/theme";
import { Icon, IconButton, Press } from "./ui";

/**
 * Network image. File URLs carry a fresh signed token on every API response, so pass a stable
 * `cacheKey` (e.g. the output id): polling then never re-downloads or flickers an image.
 */
export function RemoteImage({
  uri,
  cacheKey,
  style,
  fit = "cover",
  dim,
}: {
  uri: string | null | undefined;
  cacheKey?: string;
  style?: StyleProp<ViewStyle>;
  fit?: "cover" | "contain";
  dim?: boolean;
}) {
  return (
    <View style={[{ backgroundColor: C.surface, overflow: "hidden" }, style]}>
      {uri ? (
        <Image
          source={cacheKey ? { uri, cacheKey } : { uri }}
          recyclingKey={cacheKey ?? uri}
          contentFit={fit}
          transition={260}
          style={[StyleSheet.absoluteFill, dim && { opacity: 0.45 }]}
        />
      ) : (
        <View style={[StyleSheet.absoluteFill, { alignItems: "center", justifyContent: "center" }]}>
          <Icon name="image" size={20} color={C.faint} />
        </View>
      )}
    </View>
  );
}

/** Opens the system photo picker (no permission prompt needed on modern iOS/Android). */
export function usePhotoPicker() {
  return async (max: number): Promise<PickedImage[]> => {
    if (max <= 0) return [];
    const res = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ["images"],
      allowsMultipleSelection: max > 1,
      selectionLimit: max,
      quality: 0.92,
      exif: false,
    });
    if (res.canceled) return [];
    const ok = res.assets.filter((a) => !a.mimeType || ACCEPTED_MIMES.includes(a.mimeType));
    if (ok.length < res.assets.length) {
      Alert.alert("Some photos were skipped", "Use JPEG, PNG or WebP images (HEIC and videos aren't supported).");
    }
    return ok.slice(0, max).map((a) => ({ uri: a.uri, mimeType: a.mimeType, fileSize: a.fileSize, fileName: a.fileName }));
  };
}

export type ThumbState = "idle" | "uploading" | "done" | "error";

export function Thumb({
  uri,
  onRemove,
  state = "idle",
  width = 72,
}: {
  uri: string;
  onRemove?: () => void;
  state?: ThumbState;
  width?: number;
}) {
  return (
    <View style={{ width, height: width * 1.3, borderRadius: R.sm + 2, overflow: "hidden", backgroundColor: C.surface }}>
      <Image source={{ uri }} contentFit="cover" style={[StyleSheet.absoluteFill, state === "uploading" && { opacity: 0.45 }]} />
      {state === "uploading" && (
        <View style={[StyleSheet.absoluteFill, { alignItems: "center", justifyContent: "center" }]}>
          <ActivityIndicator color={C.white} />
        </View>
      )}
      {state === "error" && (
        <View style={styles.failed}>
          <Text style={{ color: C.white, fontFamily: F.semibold, fontSize: 10 }}>FAILED</Text>
        </View>
      )}
      {onRemove && (
        <Press onPress={onRemove} hitSlop={8} accessibilityLabel="Remove photo" style={styles.remove}>
          <Icon name="x" size={12} color={C.white} />
        </Press>
      )}
    </View>
  );
}

/** Row of picked photos with an "add" tile; wraps on narrow screens. */
export function PhotoStrip({
  photos,
  onAdd,
  onRemove,
  max,
  states,
  disabled,
  addLabel = "Add photos",
}: {
  photos: { id: string; uri: string }[];
  onAdd: () => void;
  onRemove: (id: string) => void;
  max: number;
  states?: Record<string, ThumbState>;
  disabled?: boolean;
  addLabel?: string;
}) {
  const { isCompact } = useLayout();
  const w = isCompact ? 72 : 88;
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
      {photos.map((p) => (
        <Thumb key={p.id} uri={p.uri} width={w} state={states?.[p.id] ?? "idle"} onRemove={() => onRemove(p.id)} />
      ))}
      {photos.length < max && !disabled && (
        <Press onPress={onAdd} accessibilityLabel={addLabel} style={[styles.add, { width: photos.length ? w : undefined, height: w * 1.3, flexGrow: photos.length ? 0 : 1 }]}>
          <Icon name="plus" size={20} color={C.red} />
          <Text style={{ color: C.soft, fontFamily: F.medium, fontSize: 12, textAlign: "center" }}>
            {photos.length ? "Add" : addLabel}
          </Text>
        </Press>
      )}
    </View>
  );
}

/** Full-screen photo viewer with pinch-to-zoom (iOS) so logos and prints can be checked before keeping. */
export function Viewer({ uri, cacheKey, onClose }: { uri: string | null; cacheKey?: string; onClose: () => void }) {
  const { insets, width, height } = useLayout();
  const [zoomed, setZoomed] = useState(false);
  return (
    <Modal visible={!!uri} transparent animationType="fade" onRequestClose={onClose} statusBarTranslucent>
      <View style={{ flex: 1, backgroundColor: "rgba(0,0,0,0.97)" }}>
        <ScrollView
          maximumZoomScale={4}
          minimumZoomScale={1}
          centerContent
          showsHorizontalScrollIndicator={false}
          showsVerticalScrollIndicator={false}
          onScroll={(e) => setZoomed((e.nativeEvent.zoomScale ?? 1) > 1.01)}
          scrollEventThrottle={64}
          contentContainerStyle={{ width, height, alignItems: "center", justifyContent: "center" }}
        >
          {uri && (
            <Image
              source={cacheKey ? { uri, cacheKey } : { uri }}
              contentFit="contain"
              style={{ width, height: height - insets.top - insets.bottom }}
            />
          )}
        </ScrollView>
        <View style={{ position: "absolute", top: insets.top + 12, right: 16, flexDirection: "row", gap: 10 }}>
          {!zoomed && (
            <View style={styles.hint}>
              <Text style={{ color: C.soft, fontFamily: F.body, fontSize: 12 }}>Pinch to zoom</Text>
            </View>
          )}
          <IconButton icon="x" label="Close" onPress={onClose} />
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  failed: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    paddingVertical: 3,
    alignItems: "center",
    backgroundColor: "rgba(255,0,73,0.9)",
  },
  remove: {
    position: "absolute",
    top: 5,
    right: 5,
    width: 22,
    height: 22,
    borderRadius: 11,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(0,0,0,0.72)",
  },
  add: {
    minWidth: 72,
    borderRadius: R.sm + 2,
    borderWidth: 1,
    borderStyle: "dashed",
    borderColor: C.lineStrong,
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    paddingHorizontal: 10,
    backgroundColor: "rgba(255,255,255,0.025)",
  },
  hint: {
    height: 40,
    paddingHorizontal: 14,
    borderRadius: 20,
    justifyContent: "center",
    backgroundColor: "rgba(255,255,255,0.08)",
  },
});
