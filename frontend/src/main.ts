import "@fontsource/familjen-grotesk/600.css";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "./styles/app.css";
import { App as AndroidApp } from "@capacitor/app";
import { createApp } from "vue";
import App from "./App.vue";
import { whenSignedOut } from "./app/api";
import { isAndroidApp, loadStoredSettings, saveToken } from "./app/platform";
import router from "./app/router";
import { session } from "./app/session";

whenSignedOut(async () => {
  if (isAndroidApp()) await saveToken(null);
  session.profile = null;
  router.replace({ name: "login" });
});

loadStoredSettings().finally(() => createApp(App).use(router).mount("#app"));

if (isAndroidApp()) {
  AndroidApp.addListener("backButton", () => {
    const dialog = document.querySelector<HTMLDialogElement>("dialog[open]");
    if (dialog) return dialog.close();
    const { name } = router.currentRoute.value;
    if (name === "home" || name === "login" || name === "setup") AndroidApp.exitApp();
    else router.back();
  });
}
