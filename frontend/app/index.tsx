import React, { useEffect, useState } from "react";
import { View, Text, Button, Image, ScrollView, ActivityIndicator, Alert, Platform } from "react-native";
import * as ImagePicker from "expo-image-picker";

const API_URL = process.env.EXPO_PUBLIC_API_URL || "http://127.0.0.1:8000";

export default function Index() {
  const [imageUri, setImageUri] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [resultLines, setResultLines] = useState<string[] | null>(null);

  useEffect(() => {
    if (Platform.OS === "web" && typeof window !== "undefined" && window.localStorage) {
      const username = window.localStorage.getItem("menu_user") || "";
      const password = window.localStorage.getItem("menu_pass") || "";
      if (!username || !password) {
        window.location.href = "/login";
      }
    }
  }, []);

  const pickImage = async () => {
    const { status } = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (status !== "granted") {
      Alert.alert("Permission required", "We need access to your photos to continue.");
      return;
    }
    const res = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ImagePicker.MediaTypeOptions.Images,
      allowsEditing: false,
      quality: 1
    });
    if (!res.canceled && res.assets && res.assets.length > 0) {
      setImageUri(res.assets[0].uri);
      setResultLines(null);
    }
  };

  const uploadImage = async () => {
    if (!imageUri) {
      Alert.alert("No image", "Please select an image first.");
      return;
    }
    try {
      setUploading(true);
      const form = new FormData();
      const filename = imageUri.split("/").pop() || "menu.jpg";
      if (Platform.OS === "web") {
        // On web, FormData needs a Blob/File, not a { uri } object
        const res = await fetch(imageUri);
        const blob = await res.blob();
        const fileType = (blob as any)?.type || "image/jpeg";
        form.append("image", blob, filename);
      } else {
        form.append("image", {
          // @ts-ignore - React Native FormData file
          uri: imageUri,
          type: "image/jpeg",
          name: filename
        });
      }
      const resp = await fetch(`${API_URL}/api/ocr/openai/`, {
        method: "POST",
        headers: {
          "Accept": "application/json"
        },
        body: form
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(`Server error (${resp.status}): ${text}`);
      }
      const data = await resp.json();
      setResultLines(data?.lines || []);
    } catch (err: any) {
      Alert.alert("Upload failed", err.message || String(err));
    } finally {
      setUploading(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={{ padding: 16, gap: 16 }}>
      <Text style={{ fontSize: 24, fontWeight: "600" }}>Import menu from image</Text>
      <View style={{ flexDirection: "row", gap: 12 }}>
        <Button title="Pick Image" onPress={pickImage} />
        <Button title="Extract Text" onPress={uploadImage} disabled={!imageUri || uploading} />
      </View>

      {imageUri && (
        <Image
          source={{ uri: imageUri }}
          style={{ width: "100%", height: 280, borderRadius: 8, backgroundColor: "#f2f2f2" }}
          resizeMode="cover"
        />
      )}

      {uploading && (
        <View style={{ paddingVertical: 12 }}>
          <ActivityIndicator size="large" />
        </View>
      )}

      {resultLines && (
        <View style={{ gap: 8 }}>
          <Text style={{ fontSize: 18, fontWeight: "600" }}>Extracted text</Text>
          <View style={{ backgroundColor: "#fafafa", padding: 12, borderRadius: 8 }}>
            {resultLines.length === 0 ? (
              <Text style={{ color: "#666" }}>No text detected.</Text>
            ) : (
              resultLines.map((line, idx) => (
                <Text key={idx} style={{ marginBottom: 6 }}>{line}</Text>
              ))
            )}
          </View>
          {Platform.OS === "web" && (
            <View style={{ marginTop: 12 }}>
              <Button
                title="Save and Open Link"
                onPress={async () => {
                  try {
                    let username = "";
                    let password = "";
                    if (typeof window !== "undefined" && window.localStorage) {
                      username = window.localStorage.getItem("menu_user") || "";
                      password = window.localStorage.getItem("menu_pass") || "";
                    }
                    if (!username || !password) {
                      if (typeof window !== "undefined") {
                        window.location.href = "/login";
                      } else {
                        alert("Please sign in first.");
                      }
                      return;
                    }
                    const resp = await fetch(`${API_URL}/api/ocr/site/openai/save/`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json", "Accept": "application/json" },
                      body: JSON.stringify({ username, password, lines: resultLines }),
                    });
                    if (!resp.ok) {
                      const t = await resp.text();
                      throw new Error(t);
                    }
                    const data = await resp.json();
                    const url = data?.site_url;
                    if (url) {
                      window.open(url, "_blank");
                    } else {
                      alert("Saved, but no URL returned.");
                    }
                  } catch (e: any) {
                    alert(`Save failed: ${e?.message || String(e)}`);
                  }
                }}
              />
            </View>
          )}
        </View>
      )}
    </ScrollView>
  );
}




