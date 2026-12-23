<script setup lang="ts">
import { formatService } from "@/app/format";
import type { Service } from "@/app/types";
import QtyInput from "./QtyInput.vue";

const props = defineProps<{ total: number; disabled?: boolean }>();
const services = defineModel<Service[]>({ required: true });

function toggle(service: Service): void {
  service.selected = !service.selected;
  if (service.selected && !service.qty) service.qty = service.uom === "Per Unit" ? props.total : 1;
}
</script>

<template>
  <section v-if="services.length" class="card group">
    <h2>Extra services</h2>
    <ul class="rows">
      <li v-for="service in services" :key="service.activity_type + service.uom" class="service">
        <label class="tick">
          <input type="checkbox" name="service" :checked="service.selected" :disabled="disabled" @change="toggle(service)" />
          <span>{{ formatService(service.activity_type) }}<small>{{ service.uom }}</small></span>
        </label>
        <QtyInput v-if="service.selected" v-model="service.qty" :label="`${formatService(service.activity_type)}, ${service.uom}`" :disabled="disabled" />
      </li>
    </ul>
  </section>
</template>
