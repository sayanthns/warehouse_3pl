import { onMounted, ref, type Ref } from "vue";
import { showError } from "./toast";

/** Data of a screen, with its loading and error state. */
export function useData<T>(fetchData: () => Promise<T>) {
  const data = ref(null) as Ref<T | null>;
  const error = ref("");
  const loading = ref(true);
  async function load(): Promise<void> {
    loading.value = true;
    error.value = "";
    try {
      data.value = await fetchData();
    } catch (problem) {
      error.value = (problem as Error).message;
    } finally {
      loading.value = false;
    }
  }
  onMounted(load);
  return { data, error, loading, load };
}

/** Run one action at a time and show what went wrong. */
export function useAction() {
  const busy = ref(false);
  async function run(action: () => Promise<void>): Promise<void> {
    if (busy.value) return;
    busy.value = true;
    try {
      await action();
    } catch (problem) {
      showError(problem);
    } finally {
      busy.value = false;
    }
  }
  return { busy, run };
}
