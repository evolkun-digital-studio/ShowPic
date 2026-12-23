import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Animated,
  Easing,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { C, F, R, useLayout } from "@/lib/theme";
import { Glass } from "./Glass";
import { FieldLabel, Icon, IconButton, Press, T } from "./ui";

/**
 * Bottom sheet on phones, centred glass dialog on tablets. Used for forms (add garment, new model)
 * and pickers, so long forms never push the page around.
 */
export function Sheet({
  visible,
  onClose,
  title,
  subtitle,
  children,
  footer,
}: {
  visible: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const { isCompact, insets, height } = useLayout();
  const y = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (visible) {
      y.setValue(1);
      Animated.timing(y, { toValue: 0, duration: 320, easing: Easing.out(Easing.cubic), useNativeDriver: true }).start();
    }
  }, [visible, y]);

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose} statusBarTranslucent navigationBarTranslucent>
      <KeyboardAvoidingView
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        style={{ flex: 1, justifyContent: isCompact ? "flex-end" : "center", alignItems: "center" }}
      >
        <Pressable style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(0,0,0,0.62)" }]} onPress={onClose} accessibilityLabel="Close" />
        <Animated.View
          style={{
            width: "100%",
            maxWidth: isCompact ? undefined : 560,
            maxHeight: height * (isCompact ? 0.92 : 0.86),
            paddingHorizontal: isCompact ? 0 : 24,
            transform: [{ translateY: y.interpolate({ inputRange: [0, 1], outputRange: [0, isCompact ? 600 : 40] }) }],
            opacity: isCompact ? 1 : y.interpolate({ inputRange: [0, 1], outputRange: [1, 0] }),
          }}
        >
          <Glass
            radius={R.xl}
            intensity={60}
            style={[
              { maxHeight: "100%" },
              isCompact && { borderBottomLeftRadius: 0, borderBottomRightRadius: 0 },
            ]}
          >
            {isCompact && <View style={styles.grabber} />}
            <View style={styles.head}>
              <View style={{ flex: 1, gap: 4 }}>
                <T v="title">{title}</T>
                {subtitle && <T v="small">{subtitle}</T>}
              </View>
              <IconButton icon="x" label="Close" onPress={onClose} size={36} />
            </View>
            <ScrollView
              keyboardShouldPersistTaps="handled"
              contentContainerStyle={{ paddingHorizontal: 22, paddingBottom: footer ? 12 : 22 + (isCompact ? insets.bottom : 0), gap: 18 }}
              showsVerticalScrollIndicator={false}
            >
              {children}
            </ScrollView>
            {footer && (
              <View
                style={{
                  paddingHorizontal: 22,
                  paddingTop: 12,
                  paddingBottom: 16 + (isCompact ? insets.bottom : 0),
                  borderTopWidth: StyleSheet.hairlineWidth,
                  borderTopColor: C.line,
                  gap: 10,
                }}
              >
                {footer}
              </View>
            )}
          </Glass>
        </Animated.View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

export type Option<T extends string = string> = { value: T; label: string; hint?: string; swatch?: string | null };

/** A field that opens a sheet of choices: thumb-friendly replacement for the web's <select>. */
export function Select<T extends string>({
  label,
  value,
  options,
  onChange,
  disabled,
  placeholder = "Choose…",
}: {
  label?: string;
  value: T;
  options: Option<T>[];
  onChange: (v: T) => void;
  disabled?: boolean;
  placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const current = options.find((o) => o.value === value);
  return (
    <View>
      {label && <FieldLabel>{label}</FieldLabel>}
      <Press
        onPress={() => setOpen(true)}
        disabled={disabled}
        scaleTo={0.99}
        accessibilityRole="button"
        accessibilityLabel={`${label ?? "Choose"}: ${current?.label ?? placeholder}`}
        style={styles.select}
      >
        {current?.swatch ? <View style={[styles.swatch, { backgroundColor: current.swatch }]} /> : null}
        <Text numberOfLines={1} style={{ flex: 1, color: current ? C.white : C.faint, fontFamily: F.body, fontSize: 15 }}>
          {current?.label ?? placeholder}
        </Text>
        <Icon name="chevron-down" size={16} color={C.mute} />
      </Press>
      <Sheet visible={open} onClose={() => setOpen(false)} title={label ?? "Choose"}>
        <View style={{ gap: 4 }}>
          {options.map((o) => {
            const on = o.value === value;
            return (
              <Press
                key={o.value}
                scaleTo={0.99}
                onPress={() => {
                  onChange(o.value);
                  setOpen(false);
                }}
                style={[styles.option, on && { backgroundColor: "rgba(255,0,73,0.10)", borderColor: "rgba(255,0,73,0.35)" }]}
              >
                {o.swatch ? <View style={[styles.swatch, { backgroundColor: o.swatch }]} /> : null}
                <View style={{ flex: 1 }}>
                  <Text style={{ color: C.white, fontFamily: on ? F.semibold : F.body, fontSize: 15 }}>{o.label}</Text>
                  {o.hint && <T v="caption">{o.hint}</T>}
                </View>
                {on && <Icon name="check" size={17} color={C.red} />}
              </Press>
            );
          })}
        </View>
      </Sheet>
    </View>
  );
}

const styles = StyleSheet.create({
  grabber: {
    alignSelf: "center",
    width: 38,
    height: 4,
    borderRadius: 2,
    backgroundColor: C.lineStrong,
    marginTop: 10,
  },
  head: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 12,
    paddingHorizontal: 22,
    paddingTop: 18,
    paddingBottom: 14,
  },
  select: {
    minHeight: 50,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    borderRadius: R.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.lineStrong,
    backgroundColor: "rgba(255,255,255,0.035)",
    paddingHorizontal: 16,
  },
  option: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 14,
    paddingVertical: 13,
    borderRadius: R.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "transparent",
  },
  swatch: {
    width: 16,
    height: 16,
    borderRadius: 8,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "rgba(255,255,255,0.25)",
  },
});
