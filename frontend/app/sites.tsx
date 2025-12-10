import React, { useEffect, useState } from "react";
import { View, Text, ActivityIndicator, Alert, Platform, Button } from "react-native";

const API_URL = process.env.EXPO_PUBLIC_API_URL || "http://127.0.0.1:8000";

type Site = { slug: string; url: string; created_at: string };

export default function Sites() {
  const [loading, setLoading] = useState(true);
  const [sites, setSites] = useState<Site[]>([]);

  useEffect(() => {
    const load = async () => {
      try {
        setLoading(true);
        let username = "";
        let password = "";
        if (Platform.OS === "web" && typeof window !== "undefined" && window.localStorage) {
          username = window.localStorage.getItem("menu_user") || "";
          password = window.localStorage.getItem("menu_pass") || "";
        }
        if (!username || !password) {
          throw new Error("Not signed in");
        }
        const resp = await fetch(`${API_URL}/api/ocr/sites/list/`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ username, password }),
        });
        if (!resp.ok) {
          const t = await resp.text();
          throw new Error(t);
        }
        const data = await resp.json();
        setSites((data?.sites || []) as Site[]);
      } catch (e: any) {
        Alert.alert("Failed to load", e?.message || String(e));
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  return (
    <View style={{ padding: 16, gap: 12 }}>
      <Text style={{ fontSize: 24, fontWeight: "700" }}>My Webpages</Text>
      {loading ? (
        <ActivityIndicator />
      ) : sites.length === 0 ? (
        <Text style={{ color: "#666" }}>No webpages yet. Create one from the home screen.</Text>
      ) : (
        <View style={{ gap: 8 }}>
          {sites.map((s) => (
            <View key={s.slug} style={{ padding: 12, borderWidth: 1, borderColor: "#ddd", borderRadius: 8 }}>
              <Text style={{ fontWeight: "600" }}>{s.slug}</Text>
              <Text style={{ color: "#666", marginBottom: 8 }}>{new Date(s.created_at).toLocaleString()}</Text>
              <Button title="Open webpage" onPress={() => {
                if (Platform.OS === "web") {
                  window.open(s.url, "_blank");
                } else {
                  Alert.alert("URL", s.url);
                }
              }} />
            </View>
          ))}
        </View>
      )}
    </View>
  );
}




