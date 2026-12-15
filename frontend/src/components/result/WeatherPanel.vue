<script setup lang="ts">
import type { WeatherForecastResponse } from "../../types";

defineProps<{
  loading: boolean;
  error: string;
  weather: WeatherForecastResponse | null;
}>();

function formatShortDate(dateText?: string | null): string {
  if (!dateText) return "待定";
  const parts = dateText.split("-");
  return parts.length !== 3 ? dateText : `${parts[1]}-${parts[2]}`;
}

function formatWeatherDate(dateText?: string | null, week?: string | null): string {
  const weekdayMap: Record<string, string> = {
    "1": "周一", "2": "周二", "3": "周三", "4": "周四",
    "5": "周五", "6": "周六", "7": "周日",
  };
  const weekday = week ? weekdayMap[week] || `周${week}` : "";
  return [formatShortDate(dateText), weekday].filter(Boolean).join(" ");
}
</script>

<template>
  <div class="ios-card">
    <div class="ios-card__header">天气信息</div>
    <div v-if="loading" class="ios-empty">正在加载...</div>
    <div v-else-if="error" class="ios-empty">{{ error }}</div>
    <div v-else-if="weather" class="ios-weather-grid">
      <div v-for="day in weather.days" :key="`${day.date}-${day.week}`" class="ios-weather-item">
        <div class="ios-weather-item__date">{{ formatWeatherDate(day.date, day.week) }}</div>
        <div class="ios-weather-item__temp">{{ day.day_temp || "-" }}° / {{ day.night_temp || "-" }}°</div>
        <div class="ios-weather-item__desc">{{ day.day_weather || "未知" }} / {{ day.night_weather || "未知" }}</div>
      </div>
    </div>
    <div v-else class="ios-empty">暂无天气信息</div>
  </div>
</template>

<style scoped>
.ios-card {
  padding: 20px;
  border-radius: 12px;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.ios-card__header {
  font-size: 15px;
  font-weight: 600;
  color: #1C1C1E;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-weather-grid {
  display: grid;
  gap: 8px;
}

.ios-weather-item {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #F2F2F7;
}

.ios-weather-item__date {
  font-size: 13px;
  font-weight: 600;
  color: #3C3C43;
  min-width: 60px;
}

.ios-weather-item__temp {
  font-size: 18px;
  font-weight: 700;
  color: #007AFF;
  min-width: 80px;
}

.ios-weather-item__desc {
  font-size: 13px;
  color: #636366;
}

.ios-empty {
  font-size: 14px;
  color: #8E8E93;
}
</style>
