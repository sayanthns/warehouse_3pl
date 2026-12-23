<script setup lang="ts">
import { Warehouse } from "lucide-vue-next";
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAction } from "@/app/load";
import { getSite, isAndroidApp } from "@/app/platform";
import { signIn } from "@/app/session";

const route = useRoute();
const router = useRouter();
const user = ref("");
const password = ref("");
const { busy, run } = useAction();

const submit = () =>
  run(async () => {
    await signIn(user.value.trim(), password.value);
    const next = String(route.query.next ?? "/");
    await router.replace(next.startsWith("/") ? next : "/");
    // The page holds the security token of the old session
    if (!isAndroidApp()) location.reload();
  });
</script>

<template>
  <header class="entry-top">
    <Warehouse :size="44" aria-hidden="true" />
    <h1>Warehouse 3PL</h1>
  </header>
  <main class="entry">
    <form @submit.prevent="submit">
      <label class="field">
        <span>Email or user name</span>
        <input v-model="user" type="text" name="username" autocomplete="username" autocapitalize="off" spellcheck="false" required />
      </label>
      <label class="field">
        <span>Password</span>
        <input v-model="password" type="password" name="password" autocomplete="current-password" required />
      </label>
      <button type="submit" class="button primary" :disabled="busy">{{ busy ? "Signing in" : "Sign in" }}</button>
    </form>
    <p v-if="isAndroidApp()" class="note">
      {{ getSite().replace("https://", "") }}
      <RouterLink :to="{ name: 'setup' }">Change site</RouterLink>
    </p>
  </main>
</template>
