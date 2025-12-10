// Allow using process.env with Expo public env vars in TypeScript without @types/node
declare const process: any;
import React, { useEffect, useState } from "react";
import { View, Text, Button, Image, ScrollView, ActivityIndicator, Alert, Platform, TextInput } from "react-native";
import * as ImagePicker from "expo-image-picker";

const API_URL = process.env.EXPO_PUBLIC_API_URL || "http://127.0.0.1:8000";

export default function Index() {
  const [imageUri, setImageUri] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [resultLines, setResultLines] = useState<string[] | null>(null);
  const [bizName, setBizName] = useState<string>("");
  const [bizCity, setBizCity] = useState<string>("");
  const [bizState, setBizState] = useState<string>("");
  const [bizMeta, setBizMeta] = useState<any | null>(null);

  // Auth redirect handled at the layout level
  useEffect(() => {
    // Basic env debug
    // eslint-disable-next-line no-console
    console.log("[env] EXPO_PUBLIC_API_URL =", process?.env?.EXPO_PUBLIC_API_URL);
    // eslint-disable-next-line no-console
    console.log("[env] API_URL (effective) =", API_URL);
  }, []);

  useEffect(() => {
    if (bizMeta) {
      // eslint-disable-next-line no-console
      console.log("[biz-meta] meta set", bizMeta);
    }
  }, [bizMeta]);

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
        form.append(
          "image",
          {
          uri: imageUri,
          type: "image/jpeg",
          name: filename
          } as any
        );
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
      <Text style={{ fontSize: 24, fontWeight: "600" }}>Create a new webpage</Text>
      <View style={{ gap: 8 }}>
        <Text>Restaurant name</Text>
        <TextInput
          value={bizName}
          onChangeText={setBizName}
          placeholder="e.g., Acme Bistro"
          style={{ borderWidth: 1, borderColor: "#ccc", padding: 10, borderRadius: 6 }}
        />
      </View>
      <View style={{ flexDirection: "row", gap: 12 }}>
        <View style={{ flex: 1, gap: 8 }}>
          <Text>City</Text>
          <TextInput
            value={bizCity}
            onChangeText={setBizCity}
            placeholder="City"
            style={{ borderWidth: 1, borderColor: "#ccc", padding: 10, borderRadius: 6 }}
          />
        </View>
        <View style={{ width: 120, gap: 8 }}>
          <Text>State</Text>
          <TextInput
            value={bizState}
            onChangeText={setBizState}
            placeholder="State"
            style={{ borderWidth: 1, borderColor: "#ccc", padding: 10, borderRadius: 6 }}
          />
        </View>
      </View>
      <View style={{ flexDirection: "row", gap: 12 }}>
        <Button
          title="Fetch business details"
          onPress={async () => {
            try {
              if (!bizName || !bizCity || !bizState) {
                Alert.alert("Missing info", "Please enter name, city, and state.");
                return;
              }
              const url = `${API_URL}/api/ocr/business/meta/`;
              const payload = { name: bizName, city: bizCity, state: bizState };
              // eslint-disable-next-line no-console
              console.log("[biz-meta] POST", url, payload);
              const resp = await fetch(url, {
                method: "POST",
                headers: { "Content-Type": "application/json", "Accept": "application/json" },
                body: JSON.stringify(payload),
              });
              // eslint-disable-next-line no-console
              console.log("[biz-meta] response status", resp.status);
              if (!resp.ok) {
                const t = await resp.text();
                // eslint-disable-next-line no-console
                console.error("[biz-meta] error body:", t);
                throw new Error(t);
              }
              const data = await resp.json();
              // eslint-disable-next-line no-console
              console.log("[biz-meta] response json", data);
              const meta = data?.meta || null;
              setBizMeta(meta);
              // Try Google CSE images endpoint if meta is present
              try {
                const imgUrl = `${API_URL}/api/ocr/business/images/`;
                const imgPayload = { name: meta?.name || bizName, city: bizCity, state: bizState };
                // eslint-disable-next-line no-console
                console.log("[biz-images] POST", imgUrl, imgPayload);
                const imgResp = await fetch(imgUrl, {
                  method: "POST",
                  headers: { "Content-Type": "application/json", "Accept": "application/json" },
                  body: JSON.stringify(imgPayload),
                });
                // eslint-disable-next-line no-console
                console.log("[biz-images] response status", imgResp.status);
                if (imgResp.ok) {
                  const imgData = await imgResp.json();
                  // eslint-disable-next-line no-console
                  console.log("[biz-images] response json", imgData);
                  if (Array.isArray(imgData?.images) && imgData.images.length > 0) {
                    // eslint-disable-next-line no-console
                    console.log("[biz-images] using images", imgData.images);
                    setBizMeta((prev: any) => ({ ...(prev || {}), images: imgData.images }));
                  }
                } else {
                  const t = await imgResp.text();
                  // eslint-disable-next-line no-console
                  console.error("[biz-images] error body", t);
                }
              } catch (e) {
                // eslint-disable-next-line no-console
                console.warn("[biz-images] lookup failed", e);
              }
              Alert.alert("Business details fetched", "We found some information for your homepage.");
            } catch (e: any) {
              // eslint-disable-next-line no-console
              console.error("[biz-meta] fetch failed", e);
              Alert.alert("Lookup failed", e?.message || String(e));
            }
          }}
        />
      </View>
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
          {bizMeta && (
            <View style={{ backgroundColor: "#f6f8fa", padding: 12, borderRadius: 8, borderWidth: 1, borderColor: "#e5e7eb" }}>
              <Text style={{ fontWeight: "600", marginBottom: 6 }}>Homepage details</Text>
              <Text>Name: {bizMeta?.name || "-"}</Text>
              {bizMeta?.location ? <Text>Address: {bizMeta.location}</Text> : null}
              {bizMeta?.phone ? <Text>Phone: {bizMeta.phone}</Text> : null}
              {bizMeta?.email ? <Text>Email: {bizMeta.email}</Text> : null}
              {bizMeta?.hours ? <Text>Hours: {bizMeta.hours}</Text> : null}
              {bizMeta?.website ? <Text>Website: {bizMeta.website}</Text> : null}
              {bizMeta?.description ? <Text>Description: {bizMeta.description}</Text> : null}
              {Array.isArray(bizMeta?.images) && bizMeta.images.length > 0 && (
                <View style={{ marginTop: 8, gap: 8 }}>
                  <Text style={{ fontWeight: "600" }}>Images</Text>
                  <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                    {bizMeta.images.slice(0, 3).map((u: string, i: number) => (
                      <Image
                        key={i}
                        source={{ uri: u }}
                        style={{ width: 120, height: 80, borderRadius: 6, backgroundColor: "#eee" }}
                        // eslint-disable-next-line no-console
                        onLoad={() => console.log("[biz-images] preview loaded", u)}
                        // eslint-disable-next-line no-console
                        onError={(e) => console.error("[biz-images] preview load error", u, e?.nativeEvent)}
                      />
                    ))}
                  </View>
                </View>
              )}
            </View>
          )}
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
                    // Optionally fetch meta now if not yet fetched and user filled fields
                    let metaToSend = bizMeta;
                    if (!metaToSend && bizName && bizCity && bizState) {
                      try {
                        const lookUrl = `${API_URL}/api/ocr/business/meta/`;
                        const lookPayload = { name: bizName, city: bizCity, state: bizState };
                        // eslint-disable-next-line no-console
                        console.log("[save] lazy biz-meta POST", lookUrl, lookPayload);
                        const look = await fetch(lookUrl, {
                          method: "POST",
                          headers: { "Content-Type": "application/json", "Accept": "application/json" },
                          body: JSON.stringify(lookPayload),
                        });
                        // eslint-disable-next-line no-console
                        console.log("[save] lazy biz-meta status", look.status);
                        if (look.ok) {
                          const d = await look.json();
                           // eslint-disable-next-line no-console
                           console.log("[save] lazy biz-meta json", d);
                          metaToSend = d?.meta || null;
                          setBizMeta(metaToSend);
                        } else {
                           const t = await look.text();
                           // eslint-disable-next-line no-console
                           console.error("[save] lazy biz-meta error body", t);
                        }
                      } catch {}
                    }
                    const saveUrl = `${API_URL}/api/ocr/site/openai/save/`;
                    const savePayload = { username, password, lines: resultLines, meta: metaToSend || undefined };
                    // eslint-disable-next-line no-console
                    console.log("[save] POST", saveUrl, savePayload);
                    const resp = await fetch(saveUrl, {
                      method: "POST",
                      headers: { "Content-Type": "application/json", "Accept": "application/json" },
                      body: JSON.stringify(savePayload),
                    });
                    // eslint-disable-next-line no-console
                    console.log("[save] response status", resp.status);
                    if (!resp.ok) {
                      const t = await resp.text();
                      // eslint-disable-next-line no-console
                      console.error("[save] error body", t);
                      throw new Error(t);
                    }
                    const data = await resp.json();
                    // eslint-disable-next-line no-console
                    console.log("[save] response json", data);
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




