import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, Text, View } from "react-native";
import { router } from "expo-router";
import { api } from "@/lib/api";
import { signIn } from "@/lib/queries";
import { C, F, useLayout } from "@/lib/theme";
import { Backdrop } from "@/components/Glass";
import { Button, ErrorNote, Field, haptic, Press, Row, T, type InputRef } from "@/components/ui";

export function AuthScreen({ mode }: { mode: "login" | "signup" }) {
  const { insets, gutter, display } = useLayout();
  const signup = mode === "signup";
  const [brand, setBrand] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const nameRef = useRef<InputRef>(null);
  const emailRef = useRef<InputRef>(null);
  const passRef = useRef<InputRef>(null);

  const valid = email.includes("@") && password.length >= (signup ? 8 : 1) && (!signup || brand.trim().length > 0);

  async function submit() {
    if (!valid || loading) return;
    setLoading(true);
    setError(null);
    try {
      const res = signup
        ? await api.signup({ email: email.trim(), password, brand_name: brand.trim(), name: name.trim() || undefined })
        : await api.login({ email: email.trim(), password });
      haptic.success();
      await signIn(res.access_token); // the root layout's guard swaps to the studio
    } catch (e) {
      haptic.error();
      setError(e);
    } finally {
      setLoading(false);
    }
  }

  return (
    <Backdrop>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            flexGrow: 1,
            justifyContent: "center",
            paddingTop: insets.top + 32,
            paddingBottom: insets.bottom + 32,
            paddingHorizontal: gutter,
          }}
        >
          <View style={{ width: "100%", maxWidth: 400, alignSelf: "center", gap: 14 }}>
            <Text style={{ fontFamily: F.bold, fontSize: display(40), color: C.white, letterSpacing: -1.4, marginBottom: 2 }}>
              showpic<Text style={{ color: C.red }}>.</Text>
            </Text>
            <T v="title" style={{ marginBottom: 14, color: C.soft }}>
              {signup ? "Create account" : "Sign in"}
            </T>

            {signup && (
              <>
                <Field
                  placeholder="Brand name"
                  value={brand}
                  onChangeText={(v) => setBrand(v.slice(0, 200))}
                  autoCapitalize="words"
                  returnKeyType="next"
                  onSubmitEditing={() => nameRef.current?.focus()}
                  submitBehavior="submit"
                  accessibilityLabel="Brand name"
                />
                <Field
                  ref={nameRef}
                  placeholder="Your name (optional)"
                  value={name}
                  onChangeText={setName}
                  autoCapitalize="words"
                  autoComplete="name"
                  returnKeyType="next"
                  onSubmitEditing={() => emailRef.current?.focus()}
                  submitBehavior="submit"
                  accessibilityLabel="Your name"
                />
              </>
            )}
            <Field
              ref={emailRef}
              placeholder="Email"
              value={email}
              onChangeText={setEmail}
              keyboardType="email-address"
              autoCapitalize="none"
              autoCorrect={false}
              autoComplete="email"
              textContentType="emailAddress"
              returnKeyType="next"
              onSubmitEditing={() => passRef.current?.focus()}
              submitBehavior="submit"
              accessibilityLabel="Email"
            />
            <Field
              ref={passRef}
              placeholder={signup ? "Password (8+ characters)" : "Password"}
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              autoCapitalize="none"
              autoComplete={signup ? "new-password" : "current-password"}
              textContentType={signup ? "newPassword" : "password"}
              returnKeyType="go"
              onSubmitEditing={submit}
              accessibilityLabel="Password"
            />
            <ErrorNote error={error} />
            <Button title={signup ? "Create account" : "Sign in"} onPress={submit} loading={loading} disabled={!valid} full style={{ marginTop: 6 }} />
            <Row style={{ justifyContent: "center", marginTop: 8 }} gap={6}>
              <T v="small">{signup ? "Have an account?" : "New here?"}</T>
              <Press onPress={() => router.replace(signup ? "/login" : "/signup")} hitSlop={10}>
                <Text style={{ color: C.red, fontFamily: F.semibold, fontSize: 13 }}>{signup ? "Sign in" : "Create account"}</Text>
              </Press>
            </Row>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Backdrop>
  );
}
