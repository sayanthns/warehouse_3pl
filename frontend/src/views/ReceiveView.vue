<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { get, post } from "@/app/api";
import { count, formatDate, formatQty } from "@/app/format";
import { useAction, useData } from "@/app/load";
import { hasCode } from "@/app/scan";
import { showDone, showError } from "@/app/toast";
import type { Asn, Item, Place, Service } from "@/app/types";
import ProgressLine from "@/components/ProgressLine.vue";
import QtyInput from "@/components/QtyInput.vue";
import ScanField from "@/components/ScanField.vue";
import ScreenFrame from "@/components/ScreenFrame.vue";
import ServicePicker from "@/components/ServicePicker.vue";

const props = defineProps<{ name?: string }>();

interface Line extends Item {
  expected_qty: number;
  received_qty: number;
  lot_no: string;
  damaged: boolean;
}

const router = useRouter();
const { busy, run } = useAction();
const receipt = reactive({ client: "", staging_location: "", warehouse_job: "" });
const lines = ref<Line[]>([]);
const services = ref<Service[]>([]);
const jobs = ref<string[]>([]);
const found = ref<Item[]>([]);
const dialog = ref<HTMLDialogElement>();
const asn = ref<Asn>();
// Sent with every try, so a retry after a lost answer never makes a second receipt
const requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

const { data: options, error, loading, load } = useData(async () => {
  const [choices, expected] = await Promise.all([
    get<{ clients: string[]; staging_locations: Place[] }>("get_receiving_options"),
    props.name ? get<Asn>("get_asn", { name: props.name }) : null,
  ]);
  if (choices.staging_locations.length === 1) receipt.staging_location = choices.staging_locations[0].warehouse;
  if (expected) {
    if (!expected.is_open) throw new Error(`${expected.name} is already received or not open.`);
    asn.value = expected;
    receipt.client = expected.client;
    receipt.warehouse_job = expected.warehouse_job ?? "";
    services.value = expected.services;
    lines.value = expected.items.map((item) => ({ ...item, received_qty: 0, lot_no: item.lot_no ?? "", damaged: false }));
  }
  return choices;
});

const total = computed(() => lines.value.reduce((sum, line) => sum + line.received_qty, 0));
const expected = computed(() => lines.value.reduce((sum, line) => sum + line.expected_qty, 0));
const differences = computed(() => (asn.value ? lines.value.filter((line) => line.received_qty !== line.expected_qty).length : 0));

const chooseClient = () =>
  run(async () => {
    const choices = await get<{ jobs: string[]; services: Service[] }>("get_client_options", { client: receipt.client });
    jobs.value = choices.jobs;
    services.value = choices.services;
    receipt.warehouse_job = "";
  });

function addItem(item: Item): void {
  dialog.value?.close();
  lines.value.unshift({ ...item, expected_qty: 0, received_qty: 1, lot_no: "", damaged: false });
}

function scan(code: string): void {
  // One scan counts one piece. Fill the first line of this item that is not complete.
  const matches = lines.value.filter((line) => hasCode(line, code));
  const line = matches.find((match) => match.received_qty < match.expected_qty) ?? matches[0];
  if (line) {
    line.received_qty += 1;
    return showDone(`${line.item_name}: ${formatQty(line.received_qty)}`);
  }
  if (busy.value) return showError(`${code} was not counted. Scan it again.`);
  run(async () => {
    found.value = await get<Item[]>("find_items", { text: code });
    if (!found.value.length) throw new Error(`No item found for ${code}`);
    if (found.value.length === 1 && hasCode(found.value[0], code) && !asn.value) addItem(found.value[0]);
    else dialog.value?.showModal();
  });
}

const receiveAll = () => lines.value.forEach((line) => (line.received_qty = line.expected_qty));

function submit(): void {
  if (!receipt.client) return showError("Choose the client first");
  if (!receipt.staging_location) return showError("Choose where the goods are now");
  if (!total.value) return showError("Enter the quantity you received");
  run(async () => {
    const result = await post<{ name: string; putaway_tasks: number }>("submit_receipt", {
      ...receipt,
      warehouse_job: receipt.warehouse_job || null,
      request_id: requestId,
      asn: asn.value?.name ?? null,
      items: lines.value.map(({ item_code, expected_qty, received_qty, lot_no, damaged }) => ({ item_code, expected_qty, received_qty, lot_no, damaged })),
      services: services.value.filter((service) => service.selected),
    });
    showDone(`${result.name} received. ${count(result.putaway_tasks, "putaway task")} ready.`);
    router.replace({ name: "list", params: { kind: "putaway" } });
  });
}
</script>

<template>
  <ScreenFrame :title="name ? 'Receive' : 'New receipt'" :subtitle="name" back="/list/receive" :loading="loading" :error="error" @retry="load">
    <section v-if="asn" class="card summary">
      <h2>{{ asn.client }}</h2>
      <p>Expected {{ formatDate(asn.expected_date) }}<template v-if="asn.supplier_ref">, ref {{ asn.supplier_ref }}</template></p>
      <p v-if="asn.notes">{{ asn.notes }}</p>
      <ProgressLine label="Counted" :done="total" :total="expected" />
    </section>
    <template v-else>
      <label class="field">
        <span>Client</span>
        <select v-model="receipt.client" name="client" :disabled="busy || lines.length > 0" @change="chooseClient">
          <option value="" disabled>Choose a client</option>
          <option v-for="client in options?.clients" :key="client">{{ client }}</option>
        </select>
      </label>
      <label v-if="jobs.length" class="field">
        <span>Warehouse job</span>
        <select v-model="receipt.warehouse_job" name="job">
          <option value="">No job</option>
          <option v-for="job in jobs" :key="job">{{ job }}</option>
        </select>
      </label>
    </template>
    <label class="field">
      <span>Goods are at</span>
      <select v-model="receipt.staging_location" name="staging">
        <option value="" disabled>Choose the dock or staging area</option>
        <option v-for="place in options?.staging_locations" :key="place.warehouse" :value="place.warehouse">{{ place.label }}</option>
      </select>
    </label>

    <section v-if="receipt.client" class="group">
      <div class="group-head">
        <h2>Items</h2>
        <button v-if="asn && total === 0" type="button" class="button small" @click="receiveAll">All as expected</button>
      </div>
      <ScanField label="Scan or type an item" :busy="busy" @code="scan" />
      <ul v-if="lines.length" class="cards">
        <li v-for="(line, index) in lines" :key="index" class="card count-line" :class="{ complete: line.expected_qty && line.received_qty === line.expected_qty }">
          <strong>{{ line.item_name }}</strong>
          <div class="count-head">
            <p>
              <small>{{ line.item_code }}</small>
              <small v-if="asn && line.expected_qty">Expected {{ formatQty(line.expected_qty) }} {{ line.uom }}</small>
              <small v-else-if="asn">Not on the ASN</small>
            </p>
            <QtyInput v-model="line.received_qty" :label="`Received ${line.item_name}, ${line.uom}`" />
          </div>
          <details class="extra">
            <summary>{{ line.damaged ? "Damaged" : line.lot_no ? `Lot ${line.lot_no}` : "Lot or damage" }}</summary>
            <div class="count-extra">
              <label class="field inline"><span>Lot</span><input v-model="line.lot_no" type="text" name="lot" autocomplete="off" /></label>
              <label class="tick"><input v-model="line.damaged" type="checkbox" name="damaged" /><span>Damaged</span></label>
              <button v-if="!line.expected_qty" type="button" class="button small" @click="lines.splice(index, 1)">Remove</button>
            </div>
          </details>
        </li>
      </ul>
      <p v-else class="note">Scan the first item to start the count.</p>
    </section>

    <ServicePicker v-if="receipt.client" v-model="services" :total="total" />

    <template #footer>
      <p v-if="total && differences" class="warn">{{ count(differences, "line") }} {{ differences === 1 ? "differs" : "differ" }} from the ASN</p>
      <button type="button" class="button primary" :disabled="busy" @click="submit">
        {{ busy ? "Saving" : total ? `Receive ${formatQty(total)}` : "Receive" }}
      </button>
    </template>
  </ScreenFrame>

  <dialog ref="dialog" class="sheet" aria-label="Choose an item" @click.self="dialog?.close()">
    <div class="sheet-body">
      <h2>{{ asn ? "Not on this ASN. Add it?" : "Choose an item" }}</h2>
      <ul class="rows">
        <li v-for="item in found" :key="item.item_code">
          <button type="button" class="choice" @click="addItem(item)">{{ item.item_name }}<small>{{ item.item_code }}</small></button>
        </li>
      </ul>
      <div class="sheet-actions"><button type="button" class="button" @click="dialog?.close()">Close</button></div>
    </div>
  </dialog>
</template>
