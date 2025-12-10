import React, { useEffect, useState } from "react";
import { View, Text, Button, Platform } from "react-native";
import { router } from "expo-router";

export default function Home() {
  const [username, setUsername] = useState<string>("");

  useEffect(() => {
    if (Platform.OS === "web" && typeof window !== "undefined" && window.localStorage) {
      const u = window.localStorage.getItem("menu_user") || "";
      setUsername(u);
    }
  }, []);

  return (
    <View style={{ padding: 16, gap: 16, maxWidth: 720, width: "100%" }}>
      <Text style={{ fontSize: 24, fontWeight: "700" }}>{`Hello ${username || "there"}`}</Text>
      <Text style={{ color: "#666" }}>
        Choose an option below to get started.
      </Text>
      <View style={{ flexDirection: "row", gap: 12, flexWrap: "wrap" }}>
        <Button
          title="Create a new webpage (Upload Menu)"
          onPress={() => {
            if (Platform.OS === "web" && typeof window !== "undefined") {
              try {
                window.sessionStorage.setItem("allow_upload", "1");
              } catch {}
            }
            router.push("/");
          }}
        />
        <Button title="View my webpages" onPress={() => router.push("/sites")} />
      </View>
    </View>
  );
}


