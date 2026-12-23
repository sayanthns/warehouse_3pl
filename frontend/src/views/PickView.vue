<script setup lang="ts">
import { CircleCheck } from "lucide-vue-next";
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { get, post } from "@/app/api";
import { count, formatQty } from "@/app/format";
import { useAction, useData } from "@/app/load";
import { hasCode } from "@/app/scan";
import { showDone, showError } from "@/app/toast";
import type { Service, Task, TaskLine } from "@/app/types";
import OrderSummary from "@/components/OrderSummary.vue";
import ProgressLine from "@/components/ProgressLine.vue";
import QtyInput from "@/components/QtyInput.vue";
import ScanField from "@/components/ScanField.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";
import ServicePicker from "@/components/ServicePicker.vue";

const props = defineProps<{ name: string }>();
const router = useRouter();
const { busy, run } = useAction();

const services = ref<Service[]>([]);
const picked = ref<Record<string, number>>({});
const confirmed = ref<Record<string, boolean>>({});
const { data: task, error, loading, load } = useData(async () => {
  const answer = await get<Task>("get_task", { kind: "pick", name: props.name });
  services.value = answer.services ?? [];
  picked.value = Object.fromEntries(answer.items!.map((line) => [line.row, line.qty]));
  return answer;
});

const total = computed(() => Object.values(picked.value).reduce((sum, qty) => sum + qty, 0));
const left = computed(() => task.value?.items?.filter((line) => !confirmed.value[line.row]).length ?? 0);
const isPicking = computed(() => task.value?.status === "In Progress" && task.value.can_work);
// The first line that is not picked
const current = computed(() => task.value?.items?.find((line) => !confirmed.value[line.row]));
// While picking, the current line has its own place at the top, and finished lines go last
const otherLines = computed(() => {
  const lines = (task.value?.items ?? []).filter((line) => !isPicking.value || line !== current.value);
  return [...lines.filter((line) => !confirmed.value[line.row]), ...lines.filter((line) => confirmed.value[line.row])];
});
const short = computed(() => task.value?.items?.filter((line) => picked.value[line.row] < line.qty).length ?? 0);

const start = () => run(async () => { task.value = await post<Task>("start_task", { kind: "pick", name: props.name }); });

function scan(code: string): void {
  const lines = task.value!.items!;
  const matches = lines.filter((line) => hasCode(line, code) || hasCode(line.place, code));
  const line = matches.find((match) => !confirmed.value[match.row]) ?? matches[0];
  if (!line) return showError(`${code} is not on this pick task`);
  confirm(line);
  showDone(`${line.item_name} checked`);
}

function confirm(line: TaskLine): void {
  confirmed.value[line.row] = true;
}

const complete = () =>
  run(async () => {
    await post("complete_pick", {
      name: props.name,
      lines: Object.entries(picked.value).map(([row, picked_qty]) => ({ row, picked_qty })),
      services: services.value.filter((service) => service.selected),
    });
    showDone(`${task.value!.client_order} is picked`);
    router.replace({ name: "list", params: { kind: "pick" } });
  });
</script>

<template>
  <ScreenFrame title="Pick" :subtitle="task?.client_order ?? name" back="/list/pick" :loading="loading" :error="error" @retry="load">
    <template v-if="task">
      <template v-if="isPicking">
        <ProgressLine label="Lines picked" :done="task.items!.length - left" :total="task.items!.length" />
        <section v-if="current" class="card count-line now">
          <p class="goto"><span class="note">Go to</span><span class="label large">{{ current.place?.label ?? "No location" }}</span></p>
          <strong>{{ current.item_name }}</strong>
          <div class="count-head">
            <p>
              <small>{{ current.item_code }}<template v-if="current.lot_no">, lot {{ current.lot_no }}</template></small>
              <small>Pick {{ formatQty(current.qty) }} {{ current.uom }}</small>
            </p>
            <QtyInput v-model="picked[current.row]" :max="current.qty" :label="`Picked ${current.item_name}, ${current.uom}`" />
          </div>
        </section>
        <ScanField v-if="current" label="Scan the location or item" @code="scan" />
      </template>
      <OrderSummary v-else kind="pick" :task="task" @change="task = $event" />

      <ul class="cards">
        <li v-for="line in otherLines" :key="line.row">
          <button v-if="confirmed[line.row]" type="button" class="card count-line done" :aria-label="`${line.item_name}, picked. Change it`" @click="confirmed[line.row] = false">
            <CircleCheck :size="28" aria-hidden="true" />
            <span class="job-main"><strong>{{ line.item_name }}</strong><small>{{ line.place?.label }}</small></span>
            <span class="job-side"><span class="job-qty num">{{ formatQty(picked[line.row]) }}</span><small v-if="picked[line.row] < line.qty">of {{ formatQty(line.qty) }}</small></span>
          </button>
          <div v-else class="card count-line waiting">
            <p class="job-main">
              <strong>{{ line.item_name }}</strong>
              <small>{{ line.item_code }}<template v-if="line.lot_no">, lot {{ line.lot_no }}</template></small>
              <span class="job-foot"><span class="label">{{ line.place?.label ?? "No location" }}</span></span>
            </p>
            <p class="job-side"><span class="job-qty num">{{ formatQty(line.qty) }}</span><small>{{ line.uom }}</small></p>
          </div>
        </li>
      </ul>

      <ServicePicker v-if="isPicking" v-model="services" :total="total" />
      <OrderSummary v-if="isPicking" kind="pick" :task="task" @change="task = $event" />
      <p v-if="task.status === 'Complete'" class="note">This task is complete.</p>
      <p v-else-if="!task.can_work" class="note">{{ task.assigned_name }} is working on this task.</p>
    </template>

    <template v-if="task?.can_work && task.status !== 'Complete'" #footer>
      <button v-if="task.status === 'Pending'" type="button" class="button primary" :disabled="busy" @click="start">Start picking</button>
      <template v-else>
        <button v-if="current" type="button" class="button primary" @click="confirm(current)">Picked {{ formatQty(picked[current.row]) }}</button>
        <template v-else>
          <p v-if="short" class="warn">{{ count(short, "line") }} short</p>
          <button type="button" class="button primary" :disabled="busy" @click="complete">{{ busy ? "Saving" : `Complete, ${formatQty(total)} picked` }}</button>
        </template>
      </template>
    </template>
  </ScreenFrame>
</template>
