<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { get, post } from "@/app/api";
import { useAction, useData } from "@/app/load";
import { showDone } from "@/app/toast";
import type { Service, Task } from "@/app/types";
import ContentsList from "@/components/ContentsList.vue";
import OrderSummary from "@/components/OrderSummary.vue";
import QtyInput from "@/components/QtyInput.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";
import ServicePicker from "@/components/ServicePicker.vue";

const props = defineProps<{ name: string }>();
const router = useRouter();
const { busy, run } = useAction();

const services = ref<Service[]>([]);
const cartons = ref(0);
const weight = ref(0);
const { data: task, error, loading, load } = useData(async () => {
  const answer = await get<Task>("get_task", { kind: "pack", name: props.name });
  services.value = answer.services ?? [];
  cartons.value = answer.carton_count || 1;
  weight.value = answer.total_weight_kg || 0;
  return answer;
});
const total = computed(() => task.value?.items?.reduce((sum, line) => sum + line.qty, 0) ?? 0);
const isPacking = computed(() => task.value?.status === "In Progress" && task.value.can_work);

const start = () => run(async () => { task.value = await post<Task>("start_task", { kind: "pack", name: props.name }); });

const complete = () =>
  run(async () => {
    await post("complete_pack", {
      name: props.name,
      carton_count: cartons.value,
      total_weight_kg: weight.value,
      services: services.value.filter((service) => service.selected),
    });
    showDone(`${task.value!.client_order} is packed`);
    router.replace({ name: "ship", params: { name: props.name } });
  });
</script>

<template>
  <ScreenFrame title="Pack" :subtitle="name" back="/list/pack" :loading="loading" :error="error" @retry="load">
    <template v-if="task">
      <OrderSummary kind="pack" :task="task" @change="task = $event" />
      <section class="card group">
        <h2>Pack these</h2>
        <ContentsList :lines="task.items" />
      </section>

      <template v-if="isPacking">
        <section class="card group">
          <h2>Parcel</h2>
          <div class="pair"><span>Cartons</span><QtyInput v-model="cartons" label="Cartons" whole /></div>
          <div class="pair"><span>Total weight in kg</span><QtyInput v-model="weight" label="Total weight in kg" /></div>
        </section>
        <ServicePicker v-model="services" :total="total" />
      </template>
      <p v-else-if="task.status === 'Complete'" class="note">This task is complete.</p>
      <p v-else-if="!task.can_work" class="note">{{ task.assigned_name }} is working on this task.</p>
    </template>

    <template v-if="task?.can_work && task.status !== 'Complete'" #footer>
      <button v-if="task.status === 'Pending'" type="button" class="button primary" :disabled="busy" @click="start">Start packing</button>
      <button v-else type="button" class="button primary" :disabled="busy" @click="complete">{{ busy ? "Saving" : "Complete packing" }}</button>
    </template>
  </ScreenFrame>
</template>
