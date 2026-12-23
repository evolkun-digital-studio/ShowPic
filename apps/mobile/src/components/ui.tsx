import { forwardRef, useEffect, useRef, useState, type ComponentProps, type ComponentRef, type ReactNode } from "react";
import {
  ActivityIndicator,
  Animated,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type PressableProps,
  type StyleProp,
  type TextInputProps,
  type TextProps,
  type TextStyle,
  type ViewStyle,
} from "react-native";
import * as Haptics from "expo-haptics";
import { Feather } from "@expo/vector-icons";
import { errorMessage } from "@/lib/api";
import { C, F, R, statusTone, TONE, useLayout, type Tone } from "@/lib/theme";

export type IconName = ComponentProps<typeof Feather>["name"];
export const Icon = ({ name, size = 18, color = C.white }: { name: IconName; size?: number; color?: string }) => (
  <Feather name={name} size={size} color={color} />
);

export const haptic = {
  tap: () => void Haptics.selectionAsync().catch(() => undefined),
  press: () => void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => undefined),
  success: () => void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined),
  error: () => void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => undefined),
};

// ------------------------------------------------------------------------------------------- type
type Variant = "hero" | "display" | "title" | "heading" | "body" | "small" | "caption" | "eyebrow" | "label";

const VARIANTS: Record<Variant, TextStyle> = {
  hero: { fontFamily: F.bold, fontSize: 34, lineHeight: 40, letterSpacing: -1, color: C.white },
  display: { fontFamily: F.bold, fontSize: 26, lineHeight: 32, letterSpacing: -0.6, color: C.white },
  title: { fontFamily: F.semibold, fontSize: 18, lineHeight: 24, letterSpacing: -0.2, color: C.white },
  heading: { fontFamily: F.semibold, fontSize: 15, lineHeight: 20, color: C.white },
  body: { fontFamily: F.body, fontSize: 14, lineHeight: 21, color: C.soft },
  small: { fontFamily: F.body, fontSize: 13, lineHeight: 19, color: C.soft },
  caption: { fontFamily: F.body, fontSize: 12, lineHeight: 16, color: C.mute },
  eyebrow: { fontFamily: F.semibold, fontSize: 10, lineHeight: 14, letterSpacing: 1.6, textTransform: "uppercase", color: C.mute },
  label: { fontFamily: F.medium, fontSize: 13, lineHeight: 18, color: C.white },
};

export function T({ v = "body", style, ...props }: TextProps & { v?: Variant }) {
  const { display } = useLayout();
  const base = VARIANTS[v];
  const scaled =
    v === "hero" || v === "display" ? { fontSize: display(base.fontSize!), lineHeight: display(base.lineHeight!) } : null;
  return <Text maxFontSizeMultiplier={1.4} {...props} style={[base, scaled, style]} />;
}

/** Heading with one word in red, e.g. <Headline pre="Your" em="shoots" />. */
export function Headline({ pre, em, post, v = "display" }: { pre?: string; em: string; post?: string; v?: Variant }) {
  return (
    <T v={v}>
      {pre ? `${pre} ` : ""}
      <Text style={{ color: C.red }}>{em}</Text>
      {post ? ` ${post}` : ""}
    </T>
  );
}

// ------------------------------------------------------------------------------------------- press
/** Pressable with a quick spring scale and a light haptic. */
export function Press({
  children,
  style,
  scaleTo = 0.97,
  disabled,
  onPress,
  haptics = true,
  ...props
}: Omit<PressableProps, "style" | "children"> & {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  scaleTo?: number;
  haptics?: boolean;
}) {
  const scale = useRef(new Animated.Value(1)).current;
  const to = (v: number) => Animated.spring(scale, { toValue: v, useNativeDriver: true, speed: 40, bounciness: 4 }).start();
  // Layout props (flex, width, alignSelf, margins) must sit on the Pressable itself, otherwise the tap
  // target collapses to its content inside a row and `flex: 1` siblings bunch up on one side.
  const { outer, inner } = splitLayout(style);
  return (
    <Pressable
      {...props}
      style={outer}
      disabled={disabled}
      onPressIn={(e) => {
        to(scaleTo);
        props.onPressIn?.(e);
      }}
      onPressOut={(e) => {
        to(1);
        props.onPressOut?.(e);
      }}
      onPress={(e) => {
        if (haptics) haptic.tap();
        onPress?.(e);
      }}
    >
      <Animated.View style={[inner, { transform: [{ scale }] }, disabled && { opacity: 0.4 }]}>{children}</Animated.View>
    </Pressable>
  );
}

const OUTER_KEYS = [
  "flex",
  "flexGrow",
  "flexShrink",
  "flexBasis",
  "alignSelf",
  "width",
  "minWidth",
  "maxWidth",
  "margin",
  "marginTop",
  "marginBottom",
  "marginLeft",
  "marginRight",
  "marginHorizontal",
  "marginVertical",
  "position",
  "top",
  "right",
  "bottom",
  "left",
] as const;

/** Splits a style into what the Pressable needs for layout and what the animated content keeps. */
function splitLayout(style: StyleProp<ViewStyle>) {
  const flat = (StyleSheet.flatten(style) ?? {}) as Record<string, unknown>;
  const outer: Record<string, unknown> = {};
  const inner: Record<string, unknown> = { ...flat };
  for (const k of OUTER_KEYS) {
    if (k in flat) {
      outer[k] = flat[k];
      // The content fills its Pressable instead of re-applying flex/width/margins.
      delete inner[k];
    }
  }
  const grows = "flex" in outer || "flexGrow" in outer;
  if (grows) inner.flexGrow = 1;
  if (grows || "width" in outer || outer.alignSelf === "stretch") inner.alignSelf = "stretch";
  return { outer: outer as ViewStyle, inner: inner as ViewStyle };
}

// ------------------------------------------------------------------------------------------- surfaces
/** Flat card: faint fill, hairline edge. Selected = red edge. */
export function Card({
  children,
  style,
  onPress,
  padded = true,
  selected,
  radius = R.lg,
}: {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  onPress?: () => void;
  padded?: boolean;
  selected?: boolean;
  radius?: number;
}) {
  const body = (
    <View
      style={[
        styles.card,
        { borderRadius: radius },
        padded && { padding: 16 },
        selected && { borderColor: C.red, borderWidth: 1.5 },
        !onPress && style,
      ]}
    >
      {children}
    </View>
  );
  if (!onPress) return body;
  return (
    <Press onPress={onPress} style={style} scaleTo={0.985}>
      {body}
    </Press>
  );
}

export function Hairline({ style }: { style?: StyleProp<ViewStyle> }) {
  return <View style={[{ height: StyleSheet.hairlineWidth, backgroundColor: C.line }, style]} />;
}

// ------------------------------------------------------------------------------------------- buttons
export type ButtonKind = "primary" | "glass" | "ghost" | "danger" | "accent";

const BUTTONS: Record<ButtonKind, { bg: string; fg: string; line: string }> = {
  primary: { bg: C.red, fg: C.white, line: C.red },
  accent: { bg: C.red, fg: C.white, line: C.red },
  glass: { bg: "transparent", fg: C.white, line: C.lineStrong },
  ghost: { bg: "transparent", fg: C.soft, line: "transparent" },
  danger: { bg: "transparent", fg: C.red, line: C.red },
};

export function Button({
  title,
  onPress,
  kind = "primary",
  disabled,
  loading,
  icon,
  compact,
  style,
  full,
}: {
  title: string;
  onPress?: () => void;
  kind?: ButtonKind;
  disabled?: boolean;
  loading?: boolean;
  icon?: IconName;
  compact?: boolean;
  style?: StyleProp<ViewStyle>;
  full?: boolean;
}) {
  const p = BUTTONS[kind];
  const off = disabled || loading;
  return (
    <Press
      onPress={onPress}
      disabled={off}
      haptics={!off}
      accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ disabled: !!off, busy: !!loading }}
      style={[
        styles.button,
        { backgroundColor: p.bg, borderColor: p.line, height: compact ? 36 : 48, paddingHorizontal: compact ? 14 : 22 },
        full && { alignSelf: "stretch" },
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={p.fg} />
      ) : icon ? (
        <Icon name={icon} size={compact ? 14 : 16} color={p.fg} />
      ) : null}
      <Text
        numberOfLines={1}
        maxFontSizeMultiplier={1.3}
        style={{ color: p.fg, fontFamily: F.semibold, fontSize: compact ? 13 : 14, letterSpacing: 0.1 }}
      >
        {title}
      </Text>
    </Press>
  );
}

export function IconButton({
  icon,
  onPress,
  label,
  style,
  size = 40,
}: {
  icon: IconName;
  onPress: () => void;
  label: string;
  style?: StyleProp<ViewStyle>;
  size?: number;
}) {
  return (
    <Press
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={8}
      style={[{ width: size, height: size, borderRadius: size / 2, alignItems: "center", justifyContent: "center" }, style]}
    >
      <Icon name={icon} size={size * 0.5} />
    </Press>
  );
}

/** Selectable chip: outlined, white when selected. */
export function Pill({
  label,
  selected,
  onPress,
  disabled,
  leading,
  style,
}: {
  label: string;
  selected?: boolean;
  onPress?: () => void;
  disabled?: boolean;
  leading?: ReactNode;
  style?: StyleProp<ViewStyle>;
}) {
  return (
    <Press
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityState={{ selected: !!selected, disabled: !!disabled }}
      style={[
        styles.pill,
        selected ? { backgroundColor: C.white, borderColor: C.white } : { backgroundColor: "transparent", borderColor: C.lineStrong },
        style,
      ]}
    >
      {leading}
      <Text maxFontSizeMultiplier={1.3} style={{ fontFamily: F.medium, fontSize: 13, color: selected ? C.black : C.soft }}>
        {label}
      </Text>
    </Press>
  );
}

// ------------------------------------------------------------------------------------------- status
export function Badge({ label, tone = "neutral", style }: { label: string; tone?: Tone; style?: StyleProp<ViewStyle> }) {
  const t = TONE[tone];
  return (
    <View style={[styles.badge, { backgroundColor: t.bg, borderColor: t.line }, style]}>
      <Text maxFontSizeMultiplier={1.2} style={{ color: t.fg, fontFamily: F.semibold, fontSize: 10, letterSpacing: 0.6, textTransform: "uppercase" }}>
        {label}
      </Text>
    </View>
  );
}

export const StatusBadge = ({ status, label }: { status: string; label?: string }) => (
  <Badge label={label ?? status.replace(/_/g, " ")} tone={statusTone(status)} />
);

/** Pulsing dot for "live" / in-progress states. */
export function LiveDot({ color = C.red }: { color?: string }) {
  const v = useRef(new Animated.Value(0.3)).current;
  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(v, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(v, { toValue: 0.3, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [v]);
  return <Animated.View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: color, opacity: v }} />;
}

export function Note({ children, tone = "neutral", icon }: { children: ReactNode; tone?: Tone; icon?: IconName }) {
  const t = TONE[tone];
  return (
    <View style={[styles.note, { backgroundColor: t.bg, borderColor: t.line }]}>
      {icon && <Icon name={icon} size={14} color={t.fg} />}
      <Text style={{ flex: 1, color: tone === "neutral" ? C.soft : t.fg, fontFamily: F.body, fontSize: 13, lineHeight: 19 }}>
        {children}
      </Text>
    </View>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <Note tone="bad" icon="alert-triangle">
      {errorMessage(error)}
    </Note>
  );
}

export function Empty({ icon, title, body, action }: { icon: IconName; title: string; body?: string; action?: ReactNode }) {
  return (
    <View style={styles.empty}>
      <Icon name={icon} size={22} color={C.red} />
      <T v="title" style={{ textAlign: "center" }}>
        {title}
      </T>
      {body && (
        <T v="small" style={{ textAlign: "center", maxWidth: 320 }}>
          {body}
        </T>
      )}
      {action && <View style={{ marginTop: 8 }}>{action}</View>}
    </View>
  );
}

/** Breathing placeholder while data loads. */
export function Skeleton({ style }: { style?: StyleProp<ViewStyle> }) {
  const v = useRef(new Animated.Value(0.5)).current;
  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(v, { toValue: 1, duration: 800, useNativeDriver: true }),
        Animated.timing(v, { toValue: 0.5, duration: 800, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [v]);
  return <Animated.View style={[{ backgroundColor: C.surfaceHi, borderRadius: R.md, opacity: v }, style]} />;
}

export function Progress({ value }: { value: number }) {
  const w = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(w, { toValue: Math.max(0, Math.min(1, value)), duration: 260, useNativeDriver: false }).start();
  }, [value, w]);
  return (
    <View style={{ height: 2, backgroundColor: C.line, overflow: "hidden" }}>
      <Animated.View
        style={{ height: 2, backgroundColor: C.red, width: w.interpolate({ inputRange: [0, 1], outputRange: ["0%", "100%"] }) }}
      />
    </View>
  );
}

// ------------------------------------------------------------------------------------------- headers
export function Eyebrow({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return (
    <T v="eyebrow" style={style}>
      {children}
    </T>
  );
}

/** Page title (optionally one red word) with an action on the right. */
export function ScreenHeader({
  title,
  em,
  action,
}: {
  title: string;
  em?: string;
  action?: ReactNode;
  /** @deprecated kept for call-site compatibility; not rendered */
  eyebrow?: string;
  /** @deprecated kept for call-site compatibility; not rendered */
  subtitle?: string;
}) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 16, marginBottom: 20 }}>
      <View style={{ flexShrink: 1 }}>{em ? <Headline pre={title} em={em} /> : <T v="display">{title}</T>}</View>
      {action}
    </View>
  );
}

export function SectionTitle({ index, title, right }: { index?: string; title: string; hint?: string; right?: ReactNode }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 12 }}>
      <View style={{ flexDirection: "row", alignItems: "baseline", gap: 10, flexShrink: 1 }}>
        {index && <Text style={{ fontFamily: F.bold, fontSize: 13, color: C.red }}>{index}</Text>}
        <T v="title">{title}</T>
      </View>
      {right}
    </View>
  );
}

// ------------------------------------------------------------------------------------------- inputs
export function FieldLabel({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
      <T v="label">{children}</T>
      {right}
    </View>
  );
}

/** Instance type of <TextInput> (focus(), blur()); RN 0.88 no longer uses the class type for refs. */
export type InputRef = ComponentRef<typeof TextInput>;

export const Field = forwardRef<
  InputRef,
  TextInputProps & { label?: string; hint?: string; count?: { value: number; max: number }; containerStyle?: StyleProp<ViewStyle> }
>(function Field({ label, hint, count, containerStyle, style, multiline, ...props }, ref) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={containerStyle}>
      {label && <FieldLabel right={count && <T v="caption">{`${count.value}/${count.max}`}</T>}>{label}</FieldLabel>}
      <TextInput
        ref={ref}
        placeholderTextColor={C.faint}
        selectionColor={C.red}
        cursorColor={C.red}
        keyboardAppearance="dark"
        multiline={multiline}
        maxFontSizeMultiplier={1.3}
        {...props}
        onFocus={(e) => {
          setFocused(true);
          props.onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocused(false);
          props.onBlur?.(e);
        }}
        style={[
          styles.input,
          multiline && { minHeight: 110, paddingTop: 14, textAlignVertical: "top" },
          focused && { borderColor: C.red },
          style,
        ]}
      />
      {hint && <T v="caption" style={{ marginTop: 6 }}>{hint}</T>}
    </View>
  );
});

export function Check({
  label,
  checked,
  onChange,
  disabled,
  tone,
  hint,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  tone?: Tone;
  hint?: string;
}) {
  const color = tone ? TONE[tone].fg : C.white;
  return (
    <Press
      onPress={() => onChange(!checked)}
      disabled={disabled}
      scaleTo={0.99}
      accessibilityRole="checkbox"
      accessibilityState={{ checked, disabled: !!disabled }}
      style={{ flexDirection: "row", alignItems: "flex-start", gap: 12, paddingVertical: 6 }}
    >
      <View style={[styles.box, checked ? { backgroundColor: C.red, borderColor: C.red } : { borderColor: C.lineStrong }]}>
        {checked && <Icon name="check" size={13} color={C.white} />}
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={{ color, fontFamily: F.medium, fontSize: 14, lineHeight: 20 }}>{label}</Text>
        {hint && <T v="caption">{hint}</T>}
      </View>
    </Press>
  );
}

export function Radio({ label, selected, onPress }: { label: string; selected: boolean; onPress: () => void }) {
  return (
    <Press
      onPress={onPress}
      scaleTo={0.99}
      accessibilityRole="radio"
      accessibilityState={{ selected }}
      style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 6 }}
    >
      <View style={[styles.radio, { borderColor: selected ? C.red : C.lineStrong }]}>
        {selected && <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: C.red }} />}
      </View>
      <Text style={{ flex: 1, color: C.white, fontFamily: F.body, fontSize: 14 }}>{label}</Text>
    </Press>
  );
}

// ------------------------------------------------------------------------------------------- layout
/** Responsive grid: as many columns of at least `min` dp as fit, capped at `max`. */
export function Grid<T>({
  items,
  min,
  max,
  gap = 14,
  render,
  keyOf,
}: {
  items: T[];
  min: number;
  max?: number;
  gap?: number;
  render: (item: T, width: number, index: number) => ReactNode;
  keyOf: (item: T) => string;
}) {
  const { columns, itemWidth } = useLayout();
  const cols = columns(min, gap, max);
  const w = itemWidth(cols, gap);
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap }}>
      {items.map((it, i) => (
        <View key={keyOf(it)} style={{ width: w }}>
          {render(it, w, i)}
        </View>
      ))}
    </View>
  );
}

export function Row({ children, gap = 10, wrap, style }: { children: ReactNode; gap?: number; wrap?: boolean; style?: StyleProp<ViewStyle> }) {
  return <View style={[{ flexDirection: "row", alignItems: "center", gap, flexWrap: wrap ? "wrap" : "nowrap" }, style]}>{children}</View>;
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: C.fill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    overflow: "hidden",
  },
  button: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    borderRadius: R.pill,
    borderWidth: 1,
  },
  pill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 7,
    paddingHorizontal: 14,
    height: 34,
    borderRadius: R.pill,
    borderWidth: 1,
  },
  badge: {
    alignSelf: "flex-start",
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: R.pill,
    borderWidth: 1,
  },
  note: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderRadius: R.md,
    borderWidth: 1,
  },
  empty: {
    borderRadius: R.xl,
    borderWidth: 1,
    borderStyle: "dashed",
    borderColor: C.lineStrong,
    paddingVertical: 40,
    paddingHorizontal: 24,
    alignItems: "center",
    gap: 10,
  },
  input: {
    minHeight: 48,
    borderRadius: R.md,
    borderWidth: 1,
    borderColor: C.lineStrong,
    backgroundColor: "transparent",
    paddingHorizontal: 16,
    color: C.white,
    fontFamily: F.body,
    fontSize: 15,
  },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 1,
  },
  radio: {
    width: 20,
    height: 20,
    borderRadius: 10,
    borderWidth: 1.5,
    alignItems: "center",
    justifyContent: "center",
  },
});
