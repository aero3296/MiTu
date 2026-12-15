<script setup lang="ts">
import { computed } from "vue";

import type { Itinerary } from "../../types";

const props = defineProps<{
  itinerary: Itinerary;
}>();

const budgetItems = computed(() => {
  const b = props.itinerary.budget_breakdown;
  return [
    { label: "景点门票", value: `¥${b.tickets.toFixed(2)}` },
    { label: "酒店住宿", value: `¥${b.hotel.toFixed(2)}` },
    { label: "餐饮费用", value: `¥${b.meals.toFixed(2)}` },
    { label: "交通费用", value: `¥${b.transport.toFixed(2)}` },
    { label: "预留费用", value: `¥${b.other.toFixed(2)}` },
  ];
});

const dayBudgetItems = computed(() =>
  props.itinerary.days.map((day) => {
    const tickets = day.spots.reduce((s, sp) => s + (sp.estimated_cost ?? 0), 0);
    const meals = day.meals.reduce((s, m) => s + (m.estimated_cost ?? 0), 0);
    const transport = day.transport.reduce((s, t) => s + (t.estimated_cost ?? 0), 0);
    const hotel = day.hotel?.estimated_cost ?? 0;
    return {
      key: day.day_index,
      title: `第${day.day_index}天`,
      subtitle: day.theme || "",
      tickets,
      meals,
      transport,
      hotel,
      total: tickets + meals + transport + hotel,
    };
  }),
);
</script>

<template>
  <!-- 总预算明细 -->
  <div class="ios-card">
    <div class="ios-card__header">预算明细</div>
    <p v-if="itinerary.budget_limit != null" class="ios-budget-meta">
      共 {{ itinerary.travelers }} 人 · 预算 ¥{{ itinerary.budget_limit.toFixed(2) }} · 费用仅供参考
    </p>
    <div class="ios-budget-grid">
      <div v-for="item in budgetItems" :key="item.label" class="ios-budget-item">
        <span class="ios-budget-item__label">{{ item.label }}</span>
        <span class="ios-budget-item__value">{{ item.value }}</span>
      </div>
    </div>
    <div class="ios-budget-total">
      <span>预估总费用</span>
      <strong>¥{{ itinerary.estimated_budget.toFixed(2) }}</strong>
    </div>
  </div>

  <!-- 按天花费 -->
  <div class="ios-card ios-card--full">
    <div class="ios-card__header">按天花费</div>
    <div class="ios-day-budget-grid">
      <div v-for="item in dayBudgetItems" :key="item.key" class="ios-day-budget">
        <div class="ios-day-budget__head">
          <span>{{ item.title }}</span>
          <span>{{ item.subtitle }}</span>
        </div>
        <div class="ios-day-budget__body">
          <div class="ios-row-between"><span>门票</span><span>¥{{ item.tickets.toFixed(2) }}</span></div>
          <div class="ios-row-between"><span>餐饮</span><span>¥{{ item.meals.toFixed(2) }}</span></div>
          <div class="ios-row-between"><span>交通</span><span>¥{{ item.transport.toFixed(2) }}</span></div>
          <div class="ios-row-between"><span>住宿</span><span>¥{{ item.hotel.toFixed(2) }}</span></div>
          <div class="ios-row-between ios-row-between--bold">
            <span>当日合计</span>
            <span>¥{{ item.total.toFixed(2) }}</span>
          </div>
        </div>
      </div>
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

.ios-budget-meta {
  margin: 0 0 12px;
  font-size: 13px;
  color: #636366;
}

.ios-budget-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
}

.ios-budget-item {
  display: flex;
  justify-content: space-between;
  padding: 10px 12px;
  border-radius: 8px;
  background: #F2F2F7;
}

.ios-budget-item__label {
  font-size: 13px;
  color: #8E8E93;
}

.ios-budget-item__value {
  font-size: 15px;
  font-weight: 600;
  color: #007AFF;
}

.ios-budget-total {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 12px;
  padding: 14px 16px;
  border-radius: 10px;
  background: #007AFF;
  color: #FFFFFF;
  font-size: 15px;
}

.ios-budget-total strong {
  font-size: 22px;
}

.ios-day-budget-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px;
}

.ios-day-budget {
  border-radius: 10px;
  overflow: hidden;
  border: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-day-budget__head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  background: #F2F2F7;
  font-size: 13px;
  font-weight: 600;
  color: #3C3C43;
}

.ios-day-budget__body {
  display: grid;
  gap: 6px;
  padding: 12px;
}

.ios-row-between {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  color: #636366;
}

.ios-row-between--bold {
  padding-top: 8px;
  border-top: 0.5px solid rgba(0, 0, 0, 0.06);
  font-weight: 600;
  color: #1C1C1E;
}

@media (max-width: 960px) {
  .ios-budget-grid {
    grid-template-columns: 1fr;
  }
}
</style>
