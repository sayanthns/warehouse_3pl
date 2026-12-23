<script setup lang="ts">
import { Check, CircleCheck } from "lucide-vue-next";
import { get, post } from "@/app/api";
import { formatQty } from "@/app/format";
import { useAction, useData } from "@/app/load";
import type { Task } from "@/app/types";
import ContentsList from "@/components/ContentsList.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";

const props = defineProps<{ name: string }>();
const { busy, run } = useAction();
const { data: task, error, loading, load } = useData(() => get<Task>("get_task", { kind: "ship", name: props.name }));

const ship = () =>
  run(async () => {
    const { delivery_note } = await post<{ delivery_note: string }>("create_delivery_note", { name: props.name });
    task.value!.delivery_note = delivery_note;
  });
</script>

<template>
  <ScreenFrame title="Ship" :subtitle="task?.client_order" back="/list/ship" :loading="loading" :error="error" @retry="load">
    <template v-if="task">
      <section class="card summary">
        <div v-if="task.delivery_note" class="shipped" role="status">
          <CircleCheck :size="56" aria-hidden="true" />
          <h2>Shipped</h2>
          <p>Delivery Note {{ task.delivery_note }}</p>
        </div>
        <h2>{{ task.client }}</h2>
        <p v-if="task.client_ref">Client reference {{ task.client_ref }}</p>
      </section>
      <ol class="track" aria-label="Order steps">
        <li v-for="step in ['Picked', 'Packed', 'Shipped']" :key="step" :class="{ done: step !== 'Shipped' || task.delivery_note }">
          <i><Check :size="18" :stroke-width="3" aria-hidden="true" /></i>{{ step }}
        </li>
      </ol>
      <section class="card group">
        <h2>Contents</h2>
        <ContentsList :lines="task.items" />
        <dl class="facts">
          <div><dt>Cartons</dt><dd class="num">{{ formatQty(task.carton_count) }}</dd></div>
          <div><dt>Weight</dt><dd class="num">{{ task.total_weight_kg ? `${formatQty(task.total_weight_kg)} kg` : "Not weighed" }}</dd></div>
        </dl>
      </section>
    </template>

    <template #footer>
      <RouterLink v-if="task?.delivery_note" class="button primary" :to="{ name: 'list', params: { kind: 'ship' } }" replace>Next order</RouterLink>
      <button v-else type="button" class="button primary" :disabled="busy" @click="ship">{{ busy ? "Creating" : "Create Delivery Note" }}</button>
    </template>
  </ScreenFrame>
</template>
