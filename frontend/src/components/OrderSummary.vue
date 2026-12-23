<script setup lang="ts">
import { formatDate, isLate } from "@/app/format";
import type { Kind, Task } from "@/app/types";
import AssignBox from "./AssignBox.vue";

defineProps<{ kind: Kind; task: Task }>();
defineEmits<{ change: [task: Task] }>();
</script>

<template>
  <section class="card summary">
    <h2>{{ task.client }}</h2>
    <p>{{ task.client_order }}</p>
    <p class="job-foot">
      <span v-if="task.priority === 'Urgent' || task.priority === 'High'" class="tag" :class="task.priority.toLowerCase()">{{ task.priority }}</span>
      <span v-if="task.ship_by_date" :class="{ late: isLate(task.ship_by_date) }">Ship by {{ formatDate(task.ship_by_date) }}</span>
    </p>
    <AssignBox v-if="task.status !== 'Complete'" :kind="kind" :task="task" @change="$emit('change', $event)" />
  </section>
</template>
