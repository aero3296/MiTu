<script setup lang="ts">
import type { DayPlan } from "../../types";

defineProps<{
  days: DayPlan[];
  editing: boolean;
}>();

const editScope = defineModel<string>("editScope", { required: true });
const editInstruction = defineModel<string>("editInstruction", { required: true });

const emit = defineEmits<{
  submit: [];
}>();
</script>

<template>
  <div class="ios-card ios-card--full">
    <div class="ios-card__header">智能调整行程</div>
    <div class="ios-edit-row">
      <select v-model="editScope" class="ios-select">
        <option v-for="day in days" :key="day.day_index" :value="`day_${day.day_index}`">
          第{{ day.day_index }}天 · {{ day.theme || "" }}
        </option>
      </select>
      <button class="ios-btn ios-btn--primary ios-btn--sm" :disabled="editing" @click="emit('submit')">
        {{ editing ? "调整中..." : "智能调整" }}
      </button>
    </div>
    <textarea
      v-model="editInstruction"
      class="ios-textarea"
      rows="2"
      placeholder="例如：第二天轻松一点，不要安排太满。"
    />
  </div>
</template>

<style scoped>
.ios-card {
  padding: 20px;
  border-radius: 12px;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.ios-card--full {
  grid-column: 1 / -1;
}

.ios-card__header {
  font-size: 15px;
  font-weight: 600;
  color: #1C1C1E;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-edit-row {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}

.ios-select {
  flex: 1;
  height: 36px;
  padding: 0 12px;
  border: 1px solid #D1D1D6;
  border-radius: 8px;
  font-size: 14px;
  color: #1C1C1E;
  background: #FFFFFF;
  outline: none;
}

.ios-select:focus {
  border-color: #007AFF;
}

.ios-textarea {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid #D1D1D6;
  border-radius: 8px;
  font-size: 14px;
  color: #1C1C1E;
  background: #FFFFFF;
  outline: none;
  resize: vertical;
  font-family: inherit;
}

.ios-textarea:focus {
  border-color: #007AFF;
}

.ios-btn {
  border: none;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s ease;
}

.ios-btn:active {
  transform: scale(0.97);
}

.ios-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.ios-btn--primary {
  background: #007AFF;
  color: #FFFFFF;
}

.ios-btn--sm {
  padding: 8px 16px;
  font-size: 13px;
}
</style>
