<script setup lang="ts">
import type { DayPlan } from "../../types";

defineProps<{
  days: DayPlan[];
}>();

function formatShortDate(dateText?: string | null): string {
  if (!dateText) return "待定";
  const parts = dateText.split("-");
  return parts.length !== 3 ? dateText : `${parts[1]}-${parts[2]}`;
}
</script>

<template>
  <div class="ios-card ios-card--full">
    <div class="ios-card__header">每日行程</div>
    <div class="ios-day-list">
      <details v-for="day in days" :key="day.day_index" class="ios-day" :open="day.day_index === 1">
        <summary class="ios-day__head">
          <span>第{{ day.day_index }}天 · {{ day.theme || "" }}</span>
          <span class="ios-muted">{{ formatShortDate(day.date) }}</span>
        </summary>
        <div class="ios-day__body">
          <div v-if="day.spots.length" class="ios-day__group">
            <div class="ios-muted">景点安排</div>
            <ul class="ios-day__items">
              <li v-for="(spot, idx) in day.spots" :key="`${day.day_index}-spot-${idx}-${spot.name}`">
                <strong>{{ spot.name }}</strong>
                <span v-if="spot.start_time || spot.end_time" class="ios-muted">
                  （{{ spot.start_time || "待定" }} - {{ spot.end_time || "待定" }}）
                </span>
                <span v-if="spot.address || spot.location" class="ios-muted">
                  · {{ spot.address || spot.location }}
                </span>
              </li>
            </ul>
          </div>
          <div v-else><span class="ios-muted">景点安排：</span>未安排</div>

          <div v-if="day.meals.length" class="ios-day__group">
            <div class="ios-muted">餐饮建议</div>
            <ul class="ios-day__items">
              <li v-for="(meal, idx) in day.meals" :key="`${day.day_index}-meal-${idx}-${meal.name}`">
                <strong>{{ meal.meal_type }}：{{ meal.name }}</strong>
                <span v-if="meal.address" class="ios-muted"> · {{ meal.address }}</span>
                <span v-else-if="meal.notes" class="ios-muted"> · {{ meal.notes }}</span>
              </li>
            </ul>
          </div>
          <div v-else><span class="ios-muted">餐饮建议：</span>未安排</div>

          <div>
            <span class="ios-muted">住宿安排：</span>
            {{ day.hotel?.name || "未安排" }}
            <span v-if="day.hotel?.address || day.hotel?.location" class="ios-muted">
              （{{ day.hotel?.address || day.hotel?.location }}）
            </span>
          </div>

          <div v-if="day.transport.length" class="ios-day__group">
            <div class="ios-muted">交通衔接</div>
            <ul class="ios-day__items">
              <li v-for="(item, idx) in day.transport" :key="`${day.day_index}-tr-${idx}`">
                {{ item.from_place || "出发点" }} → {{ item.to_place || "目的地" }}（{{ item.mode }} ·
                {{
                  item.distance_km != null
                    ? `${item.distance_km.toFixed(2)} km / ${item.estimated_minutes ?? 0} 分钟`
                    : item.duration || "待补充"
                }}）
              </li>
            </ul>
          </div>
          <div v-else><span class="ios-muted">交通衔接：</span>无</div>

          <div><span class="ios-muted">备注：</span>{{ day.notes[day.notes.length - 1] || "无" }}</div>
        </div>
      </details>
    </div>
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

.ios-muted {
  color: #8E8E93;
  font-size: 13px;
}

.ios-day-list {
  display: grid;
  gap: 8px;
}

.ios-day {
  border-radius: 10px;
  border: 0.5px solid rgba(0, 0, 0, 0.06);
  overflow: hidden;
}

.ios-day__head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 14px;
  background: #F2F2F7;
  font-size: 14px;
  font-weight: 600;
  color: #1C1C1E;
  cursor: pointer;
  list-style: none;
}

.ios-day__head::-webkit-details-marker {
  display: none;
}

.ios-day__head::after {
  content: "▸";
  font-size: 14px;
  color: #8E8E93;
  transition: transform 0.2s ease;
}

.ios-day[open] .ios-day__head::after {
  transform: rotate(90deg);
}

.ios-day__body {
  display: grid;
  gap: 8px;
  padding: 14px;
  font-size: 14px;
  color: #3C3C43;
  line-height: 1.7;
  border-top: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-day__group {
  display: grid;
  gap: 4px;
}

.ios-day__items {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 4px;
}
</style>
