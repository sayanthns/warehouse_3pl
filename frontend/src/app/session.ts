import { reactive } from "vue";
import { get, post } from "./api";
import { isAndroidApp, saveToken, type Token } from "./platform";

interface Profile {
  user: string;
  full_name: string;
  can_assign: boolean;
}

export const session = reactive({ profile: null as Profile | null });

export async function loadProfile(): Promise<void> {
  session.profile = await get<Profile>("get_profile");
}

export async function signIn(usr: string, pwd: string): Promise<void> {
  const android = isAndroidApp();
  const answer = await post<Profile & Token>("login", { usr, pwd, device: android ? "android" : "web" });
  if (android) await saveToken({ api_key: answer.api_key, api_secret: answer.api_secret });
  session.profile = { user: answer.user, full_name: answer.full_name, can_assign: answer.can_assign };
}

export async function signOut(): Promise<void> {
  if (isAndroidApp()) await saveToken(null);
  else await post("logout");
  session.profile = null;
}
