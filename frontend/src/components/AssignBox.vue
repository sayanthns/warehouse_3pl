<script setup lang="ts">
import { ref } from "vue";
import { get, post } from "@/app/api";
import { useAction } from "@/app/load";
import { session } from "@/app/session";
import { showDone } from "@/app/toast";
import type { Kind, Task } from "@/app/types";

const props = defineProps<{ kind: Kind; task: Task }>();
const emit = defineEmits<{ change: [task: Task] }>();

const dialog = ref<HTMLDialogElement>();
const staff = ref<{ name: string; full_name: string }[]>([]);
const { busy, run } = useAction();

const openStaff = () =>
  run(async () => {
    staff.value = await get("get_staff");
    dialog.value?.showModal();
  });

const assign = (user: string | null) =>
  run(async () => {
    const task = await post<Task>("assign_task", { kind: props.kind, name: props.task.name, user });
    dialog.value?.close();
    emit("change", task);
    showDone(user ? `Assigned to ${task.assigned_name}` : "Nobody is assigned now");
  });
</script>

<template>
  <div class="assign">
    <p>
      <small>Assigned to</small>
      {{ task.assigned_to === session.profile?.user ? "You" : task.assigned_name || "Nobody yet" }}
    </p>
    <button v-if="session.profile?.can_assign" type="button" class="button small" :disabled="busy" @click="openStaff">
      {{ task.assigned_to ? "Change" : "Assign" }}
    </button>
    <button v-else-if="!task.assigned_to" type="button" class="button small" :disabled="busy" @click="assign(session.profile!.user)">Take it</button>
    <button v-else-if="task.assigned_to === session.profile?.user" type="button" class="button small" :disabled="busy" @click="assign(null)">Give back</button>
  </div>

  <dialog ref="dialog" class="sheet" aria-label="Assign to" @click.self="dialog?.close()">
    <div class="sheet-body">
      <h2>Assign to</h2>
      <ul class="rows">
        <li v-for="person in staff" :key="person.name">
          <button type="button" class="choice" :aria-pressed="person.name === task.assigned_to" :disabled="busy" @click="assign(person.name)">
            {{ person.full_name }}<small v-if="person.name === session.profile?.user">You</small>
          </button>
        </li>
      </ul>
      <p v-if="!staff.length" class="note">Nobody has the Warehouse Operator role yet.</p>
      <div class="sheet-actions">
        <button v-if="task.assigned_to" type="button" class="button" :disabled="busy" @click="assign(null)">Remove</button>
        <button type="button" class="button" @click="dialog?.close()">Close</button>
      </div>
    </div>
  </dialog>
</template>
