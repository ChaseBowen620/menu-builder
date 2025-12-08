import React, { useState } from "react";
import { View, Text, TextInput, Button, Alert } from "react-native";

const API_URL = process.env.EXPO_PUBLIC_API_URL || "http://127.0.0.1:8000";

export default function Login() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async () => {
    try {
      setLoading(true);
      const resp = await fetch(`${API_URL}/api/ocr/auth/login/`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!resp.ok) {
        const t = await resp.text();
        throw new Error(t);
      }
      if (typeof window !== "undefined" && window.localStorage) {
        window.localStorage.setItem("menu_user", username);
        window.localStorage.setItem("menu_pass", password);
        window.location.href = "/";
      } else {
        Alert.alert("Logged in", "Redirecting...");
      }
    } catch (e: any) {
      Alert.alert("Login failed", e?.message || String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={{ padding: 16, gap: 12, maxWidth: 480, width: "100%" }}>
      <Text style={{ fontSize: 24, fontWeight: "600" }}>Sign in</Text>
      <Text>Enter a username and passcode. If the user doesn't exist, it will be created.</Text>
      <View style={{ gap: 8 }}>
        <Text>Username</Text>
        <TextInput
          value={username}
          onChangeText={setUsername}
          placeholder="username"
          autoCapitalize="none"
          style={{ borderWidth: 1, borderColor: "#ccc", padding: 10, borderRadius: 6 }}
        />
      </View>
      <View style={{ gap: 8 }}>
        <Text>Passcode</Text>
        <TextInput
          value={password}
          onChangeText={setPassword}
          placeholder="passcode"
          secureTextEntry
          style={{ borderWidth: 1, borderColor: "#ccc", padding: 10, borderRadius: 6 }}
        />
      </View>
      <Button title={loading ? "Signing in..." : "Sign in"} onPress={onSubmit} disabled={loading || !username || !password} />
    </View>
  );
}









