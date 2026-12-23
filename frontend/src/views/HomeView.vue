<script setup lang="ts">
import { ArrowRight } from "lucide-vue-next";
import { ref } from "vue";
import { useRouter } from "vue-router";
import { get } from "@/app/api";
import { formatQty } from "@/app/format";
import { useAction, useData } from "@/app/load";
import { session, signOut } from "@/app/session";
import { findRow, kinds, steps } from "@/app/steps";
import type { Kind, Row } from "@/app/types";
import ScanField from "@/components/ScanField.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";

const groups: { title: string; kinds: Kind[] }[] = [
  { title: "Inbound", kinds: ["receive", "putaway"] },
  { title: "Outbound", kinds: ["pick", "pack", "ship"] },
];

type Counts = Record<Kind, { open: number; mine?: number }>;
type Job = Row & { kind: Kind };

const getJobs = async (kind: Kind): Promise<Job[]> => (await get<Row[]>("get_list", { kind })).map((row) => ({ ...row, kind }));

const { data, error, loading, load } = useData(async () => {
  const counts = await get<Counts>("get_home");
  // The job this person is on: started work first, then what is assigned and waiting
  const own = (await Promise.all(kinds.filter((kind) => counts[kind].mine).map(getJobs)))
    .flat()
    .filter((job) => job.assigned_to === session.profile?.user);
  return { counts, next: own.find((job) => job.status === "In Progress") ?? own[0] };
});
const router = useRouter();
const { busy, run } = useAction();
const dialog = ref<HTMLDialogElement>();
const version = __APP_VERSION__;

const scan = (code: string) =>
  run(async () => {
    const jobs = await Promise.all(kinds.filter((kind) => data.value!.counts[kind].open).map(getJobs));
    const job = findRow(jobs.flat(), code, session.profile?.user);
    if (!job) throw new Error(`No open job for ${code}`);
    router.push({ name: job.kind, params: { name: job.name } });
  });

const getInitials = (name = "") => name.split(/\s+/).map((word) => word[0]).slice(0, 2).join("").toUpperCase();

const leave = () =>
  run(async () => {
    await signOut();
    router.replace({ name: "login" });
  });
</script>

<template>
  <ScreenFrame title="Today's work" :subtitle="session.profile?.full_name" :loading="loading" :error="error" @retry="load">
    <template #action>
      <button type="button" class="avatar" aria-label="Your account" @click="dialog?.showModal()">{{ getInitials(session.profile?.full_name) }}</button>
    </template>

    <template v-if="data">
      <ScanField label="Scan or type any job, order or item" :busy="busy" @code="scan" />

      <RouterLink v-if="data.next" class="next" :to="{ name: data.next.kind, params: { name: data.next.name } }">
        <small>{{ data.next.status === "In Progress" ? "You are working on" : "Next for you" }}</small>
        <strong>{{ steps[data.next.kind].label }}: {{ data.next.item?.item_name ?? data.next.client }}</strong>
        <span class="next-go">
          <span v-if="data.next.target" class="label">{{ data.next.target.label }}</span>
          <span v-else>{{ data.next.client_order }}</span>
          <span class="num">{{ formatQty(data.next.qty) }} {{ data.next.item?.uom ?? "pieces" }}</span>
          <ArrowRight :size="24" aria-hidden="true" />
        </span>
      </RouterLink>

      <section v-for="group in groups" :key="group.title" class="group">
        <h2>{{ group.title }}</h2>
        <div class="steps" :class="{ three: group.kinds.length === 3 }">
          <RouterLink v-for="kind in group.kinds" :key="kind" class="step" :class="{ idle: !data.counts[kind].open }" :to="{ name: 'list', params: { kind } }">
            <span class="step-count">{{ data.counts[kind].open }}<component :is="steps[kind].icon" :size="28" aria-hidden="true" /></span>
            <span>
              <strong>{{ steps[kind].label }}</strong>
              <small v-if="data.counts[kind].mine">{{ data.counts[kind].mine }} yours</small>
            </span>
          </RouterLink>
        </div>
      </section>
    </template>

    <template #footer>
      <RouterLink class="button" :to="{ name: 'new-receipt' }">Receive without an ASN</RouterLink>
    </template>
  </ScreenFrame>

  <dialog ref="dialog" class="sheet" aria-label="Your account" @click.self="dialog?.close()">
    <div class="sheet-body">
      <h2>{{ session.profile?.full_name }}</h2>
      <p class="note">{{ session.profile?.can_assign ? "Supervisor" : "Operator" }}, app version {{ version }}</p>
      <div class="sheet-actions">
        <button type="button" class="button" :disabled="busy" @click="leave">Sign out</button>
        <button type="button" class="button" @click="dialog?.close()">Close</button>
      </div>
    </div>
  </dialog>
</template>
