<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { get } from "@/app/api";
import { count, formatDate, formatQty, isLate } from "@/app/format";
import { useData } from "@/app/load";
import { session } from "@/app/session";
import { findRow, kinds, steps } from "@/app/steps";
import { showError } from "@/app/toast";
import type { Kind, Row } from "@/app/types";
import ScanField from "@/components/ScanField.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";

const props = defineProps<{ kind: Kind }>();

const texts: Record<Kind, { scan: string; empty: string; next: string }> = {
  receive: { scan: "Scan or type an ASN", empty: "No open ASN", next: "An ASN shows here once the office submits it. You can also receive without one." },
  putaway: { scan: "Scan or type a task, item or receipt", empty: "Nothing to put away", next: "Tasks show here as soon as a receipt is submitted." },
  pick: { scan: "Scan or type a task or order", empty: "Nothing to pick", next: "Pick tasks show here when a wave is released." },
  pack: { scan: "Scan or type a task or order", empty: "Nothing to pack", next: "Orders show here as soon as they are picked." },
  ship: { scan: "Scan or type an order", empty: "Nothing to ship", next: "Orders show here as soon as they are packed." },
};
const text = texts[props.kind];

const route = useRoute();
const router = useRouter();
const { data: rows, error, loading, load } = useData(() => get<Row[]>("get_list", { kind: props.kind }));

const canAssign = ["putaway", "pick", "pack"].includes(props.kind);
const filters = [
  { value: "all", label: "All", keep: () => true },
  { value: "mine", label: "Mine", keep: (row: Row) => row.assigned_to === session.profile?.user },
  { value: "free", label: "Not assigned", keep: (row: Row) => !row.assigned_to },
];
const filter = computed(() => filters.find(({ value }) => value === route.query.show) ?? filters[0]);
const shown = computed(() => (rows.value ?? []).filter(filter.value.keep));

const open = (row: Row) => router.push({ name: props.kind, params: { name: row.name } });

function find(code: string): void {
  const best = findRow(rows.value ?? [], code, session.profile?.user);
  if (best) open(best);
  else showError(`${code} is not in this list`);
}
</script>

<template>
  <ScreenFrame :title="steps[kind].label" back="/" :loading="loading" :error="error" @retry="load">
    <template v-if="rows?.length">
      <ScanField :label="text.scan" @code="find" />
      <div v-if="canAssign" class="tabs" role="group" aria-label="Show">
        <button v-for="option in filters" :key="option.value" type="button" :aria-pressed="option === filter" @click="router.replace({ query: { show: option.value } })">
          {{ option.label }} <span class="num">{{ rows.filter(option.keep).length }}</span>
        </button>
      </div>

      <ul v-if="shown.length" class="cards">
        <li v-for="row in shown" :key="row.name">
          <RouterLink class="card job" :to="{ name: kind, params: { name: row.name } }">
            <span class="job-main">
              <strong>{{ row.item?.item_name ?? row.client }}</strong>
              <small v-if="row.item">{{ row.client }}</small>
              <small v-else-if="row.client_order">{{ row.client_order }}</small>
              <small v-else>{{ row.name }}<template v-if="row.supplier_ref">, ref {{ row.supplier_ref }}</template></small>
              <small v-if="kind === 'receive'" :class="{ late: isLate(row.expected_date) }">Expected {{ formatDate(row.expected_date) }}</small>
              <small v-else-if="kind === 'ship' && row.carton_count">{{ count(row.carton_count, "carton") }}</small>
              <small v-else-if="row.ship_by_date" :class="{ late: isLate(row.ship_by_date) }">Ship by {{ formatDate(row.ship_by_date) }}</small>
              <span class="job-foot">
                <span v-if="kind === 'putaway'" class="label">{{ row.target?.label }}</span>
                <span v-if="row.priority === 'Urgent' || row.priority === 'High'" class="tag" :class="row.priority.toLowerCase()">{{ row.priority }}</span>
                <span v-if="row.status === 'In Progress'" class="tag">Started</span>
                <span v-if="canAssign && row.assigned_to" class="tag" :class="{ you: row.assigned_to === session.profile?.user }">{{ row.assigned_to === session.profile?.user ? "You" : row.assigned_name }}</span>
              </span>
            </span>
            <span class="job-side">
              <span class="job-qty num">{{ formatQty(row.qty) }}</span>
              <small v-if="row.item">{{ row.item.uom }}</small>
              <small v-else>{{ count(row.lines ?? 0, "line") }}</small>
            </span>
          </RouterLink>
        </li>
      </ul>
      <p v-else class="note">{{ filter.value === "mine" ? "Nothing is assigned to you." : "Every task has somebody." }}</p>
    </template>

    <div v-else class="state">
      <component :is="steps[kind].icon" :size="40" aria-hidden="true" />
      <h2>{{ text.empty }}</h2>
      <p>{{ text.next }}</p>
      <button type="button" class="button" @click="load">Refresh</button>
    </div>

    <template v-if="kind === 'receive'" #footer>
      <RouterLink class="button primary" :to="{ name: 'new-receipt' }">Receive without an ASN</RouterLink>
    </template>

    <template #tabs>
      <nav class="step-tabs" aria-label="Steps">
        <RouterLink v-for="step in kinds" :key="step" :to="{ name: 'list', params: { kind: step } }" :aria-current="step === kind ? 'page' : undefined" replace>
          <component :is="steps[step].icon" :size="24" aria-hidden="true" />{{ steps[step].label }}
        </RouterLink>
      </nav>
    </template>
  </ScreenFrame>
</template>
