import { createRouter, createWebHashHistory } from "vue-router";
import { ConnectionError } from "./api";
import { getSite, getToken, isAndroidApp } from "./platform";
import { loadProfile, session } from "./session";
import { showError } from "./toast";

/** Frappe keeps the user name in a readable cookie. */
const isGuest = () => !/(^|; )user_id=(?!Guest)[^;]/.test(document.cookie);

const router = createRouter({
  // The page address stays /wms, so a refresh always works
  history: createWebHashHistory(),
  scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  routes: [
    { path: "/offline", name: "offline", component: () => import("@/views/OfflineView.vue"), meta: { open: true } },
    { path: "/", name: "home", component: () => import("@/views/HomeView.vue") },
    { path: "/setup", name: "setup", component: () => import("@/views/SetupView.vue"), meta: { open: true } },
    { path: "/login", name: "login", component: () => import("@/views/LoginView.vue"), meta: { open: true } },
    { path: "/receive/new", name: "new-receipt", component: () => import("@/views/ReceiveView.vue") },
    { path: "/receive/:name", name: "receive", component: () => import("@/views/ReceiveView.vue"), props: true },
    { path: "/putaway/:name", name: "putaway", component: () => import("@/views/PutawayView.vue"), props: true },
    { path: "/pick/:name", name: "pick", component: () => import("@/views/PickView.vue"), props: true },
    { path: "/pack/:name", name: "pack", component: () => import("@/views/PackView.vue"), props: true },
    { path: "/ship/:name", name: "ship", component: () => import("@/views/ShipView.vue"), props: true },
    { path: "/list/:kind(receive|putaway|pick|pack|ship)", name: "list", component: () => import("@/views/ListView.vue"), props: true },
    { path: "/:rest(.*)*", redirect: "/" },
  ],
});

router.beforeEach(async (to) => {
  if (isAndroidApp() && !getSite()) return to.name === "setup" || { name: "setup" };
  if (to.meta.open || session.profile) return true;
  if (isAndroidApp() ? !getToken() : isGuest()) return { name: "login", query: { next: to.fullPath } };
  try {
    await loadProfile();
    return true;
  } catch (error) {
    if (error instanceof ConnectionError) return { name: "offline", query: { next: to.fullPath } };
    showError(error);
    return { name: "login", query: { next: to.fullPath } };
  }
});

export default router;
