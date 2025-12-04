import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import React from "react";

export default function RootLayout() {
  return (
    <>
      <Stack screenOptions={{ headerTitle: "Menu OCR" }}>
        <Stack.Screen name="index" options={{ title: "Upload Menu" }} />
      </Stack>
      <StatusBar style="auto" />
    </>
  );
}







