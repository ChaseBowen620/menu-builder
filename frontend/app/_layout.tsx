import { Stack, usePathname, router } from "expo-router";
import { StatusBar } from "expo-status-bar";
import React, { useEffect } from "react";
import { Platform } from "react-native";

export default function RootLayout() {
  const pathname = usePathname();

  useEffect(() => {
    if (Platform.OS === "web" && typeof window !== "undefined" && window.localStorage) {
      const username = window.localStorage.getItem("menu_user") || "";
      const password = window.localStorage.getItem("menu_pass") || "";
      const isAuthed = Boolean(username && password);
      if (!isAuthed && pathname !== "/login") {
        router.replace("/login");
      }
      if (isAuthed && pathname === "/login") {
        router.replace("/home");
      }
      // If authenticated and landing on "/", redirect to /home unless user explicitly requested upload
      if (isAuthed && pathname === "/") {
        try {
          const allow = window.sessionStorage.getItem("allow_upload") === "1";
          if (!allow) {
            router.replace("/home");
          }
        } catch {}
      }
    }
  }, [pathname]);

  return (
    <>
      <Stack screenOptions={{ headerTitle: "Menu OCR" }}>
        <Stack.Screen name="home" options={{ title: "Home" }} />
        <Stack.Screen name="index" options={{ title: "Upload Menu" }} />
        <Stack.Screen name="sites" options={{ title: "My Webpages" }} />
        <Stack.Screen name="login" options={{ title: "Sign in" }} />
      </Stack>
      <StatusBar style="auto" />
    </>
  );
}







