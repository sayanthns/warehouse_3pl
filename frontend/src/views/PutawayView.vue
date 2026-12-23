<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { get, post } from "@/app/api";
import { formatQty } from "@/app/format";
import { useAction, useData } from "@/app/load";
import { hasCode } from "@/app/scan";
import { showDone } from "@/app/toast";
import type { Place, Task } from "@/app/types";
import AssignBox from "@/components/AssignBox.vue";
import ScanField from "@/components/ScanField.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";

const props = defineProps<{ name: string }>();
const router = useRouter();
const { busy, run } = useAction();
const { data: task, error, loading, load } = useData(() => get<Task>("get_task", { kind: "putaway", name: props.name }));

const chosen = ref<Place>();
const checked = ref(false);
const target = computed(() => chosen.value ?? task.value?.target);
const staysInPlace = computed(() => target.value?.warehouse === task.value?.source?.warehouse);
const isOpen = computed(() => task.value?.status === "Pending" || task.value?.status === "In Progress");

const places = ref<Place[]>([]);
const dialog = ref<HTMLDialogElement>();

const findPlaces = (text: string) => get<Place[]>("find_locations", { client: task.value!.client, text });

const scan = (code: string) =>
  run(async () => {
    if (hasCode(task.value?.target, code)) return choose(task.value!.target!, true);
    const found = await findPlaces(code);
    if (!found.length) throw new Error(`${code} is not a location these goods can go to`);
    if (found.length === 1) choose(found[0], hasCode(found[0], code));
    else showPlaces(found);
  });

function showPlaces(found: Place[]): void {
  places.value = found;
  dialog.value?.showModal();
}

function choose(place: Place, scanned = false): void {
  chosen.value = place;
  checked.value = scanned;
  dialog.value?.close();
  showDone(place.warehouse === task.value?.target?.warehouse ? `${place.label} is the right location` : `Changed to ${place.label}`);
}

const complete = () =>
  run(async () => {
    await post("complete_putaway", { name: props.name, target_location: target.value!.warehouse });
    showDone(`${task.value!.item!.item_name} is in ${target.value!.label}`);
    router.replace({ name: "list", params: { kind: "putaway" } });
  });
</script>

<template>
  <ScreenFrame title="Put away" :subtitle="name" back="/list/putaway" :loading="loading" :error="error" @retry="load">
    <template v-if="task">
      <section class="card summary">
        <div class="count-head">
          <h2>{{ task.item?.item_name }}</h2>
          <p class="job-side"><span class="job-qty num">{{ formatQty(task.qty) }}</span><small>{{ task.item?.uom }}</small></p>
        </div>
        <p>{{ task.item?.item_code }}<template v-if="task.lot_no">, lot {{ task.lot_no }}</template></p>
        <p>{{ task.client }}</p>
        <AssignBox v-if="isOpen" kind="putaway" :task="task" @change="task = $event" />
      </section>

      <section class="card goto">
        <p class="note">Take it from {{ task.source?.label }} to</p>
        <p class="label large">{{ target?.label }}</p>
        <p v-if="checked" class="ok">You scanned this location</p>
      </section>

      <template v-if="isOpen && task.can_work">
        <p v-if="staysInPlace" class="warn">No other location was suggested. Scan or choose where the goods go.</p>
        <ScanField label="Scan or type the location" :busy="busy" @code="scan" />
        <button type="button" class="button" :disabled="busy" @click="run(async () => showPlaces(await findPlaces('')))">Choose from a list</button>
      </template>
      <p v-else-if="isOpen" class="note">{{ task.assigned_name }} is working on this task.</p>
      <p v-else class="note">This task is {{ task.status?.toLowerCase() }}.</p>
    </template>

    <template v-if="isOpen && task?.can_work" #footer>
      <button type="button" class="button primary" :disabled="busy" @click="complete">
        {{ busy ? "Saving" : staysInPlace ? `Leave in ${target?.label}` : `Put in ${target?.label}` }}
      </button>
    </template>
  </ScreenFrame>

  <dialog ref="dialog" class="sheet" aria-label="Choose a location" @click.self="dialog?.close()">
    <div class="sheet-body">
      <h2>Choose a location</h2>
      <ul class="rows">
        <li v-for="place in places" :key="place.warehouse">
          <button type="button" class="choice" :aria-pressed="place.warehouse === target?.warehouse" @click="choose(place)">{{ place.label }}<small>{{ place.codes[2] }}</small></button>
        </li>
      </ul>
      <p v-if="!places.length" class="note">No free location for this client.</p>
      <div class="sheet-actions"><button type="button" class="button" @click="dialog?.close()">Close</button></div>
    </div>
  </dialog>
</template>
