<script setup lang="ts">
import { showError } from "@/app/toast";

const props = defineProps<{ label: string; max?: number; whole?: boolean; disabled?: boolean }>();
const qty = defineModel<number>({ required: true });

// A handheld scanner types a barcode into this field when it has the focus
const MAX_QTY = 9_999_999;

const limit = (value: number) => Math.min(Math.max(0, value || 0), props.max ?? Infinity);
const change = (step: number) => (qty.value = limit(qty.value + step));

function type(event: Event): void {
  const input = event.target as HTMLInputElement;
  const value = Number(input.value.replace(",", "."));
  if (value > MAX_QTY) showError("That was a barcode, not a quantity. Scan it again.");
  else qty.value = limit(props.whole ? Math.round(value) : value);
  input.value = String(qty.value);
}
</script>

<template>
  <div class="qty" role="group" :aria-label="label">
    <button type="button" aria-label="One less" :disabled="disabled || qty <= 0" @click="change(-1)">−</button>
    <input
      type="text"
      :inputmode="whole ? 'numeric' : 'decimal'"
      name="qty"
      autocomplete="off"
      :aria-label="label"
      :value="qty"
      :disabled="disabled"
      @focus="($event.target as HTMLInputElement).select()"
      @change="type"
      @keydown.enter="($event.target as HTMLInputElement).blur()"
    />
    <button type="button" aria-label="One more" :disabled="disabled || (max !== undefined && qty >= max)" @click="change(1)">+</button>
  </div>
</template>
