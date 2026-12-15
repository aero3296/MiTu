<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { message } from "ant-design-vue";

import AmapTripMap from "../components/AmapTripMap.vue";
import BudgetPanel from "../components/result/BudgetPanel.vue";
import DayScheduleList from "../components/result/DayScheduleList.vue";
import TripEditPanel from "../components/result/TripEditPanel.vue";
import WeatherPanel from "../components/result/WeatherPanel.vue";
import {
  editTrip,
  exportDraft,
  fetchWeatherForecast,
  saveTrip,
} from "../services/api";
import type { Itinerary, WeatherForecastResponse } from "../types";

const props = defineProps<{
  itinerary: Itinerary | null;
}>();

const emit = defineEmits<{
  backHome: [];
  viewHistory: [];
  updated: [itinerary: Itinerary];
}>();

const saving = ref(false);
const exportingPdf = ref(false);
const exportingMarkdown = ref(false);
const editing = ref(false);
const editScope = ref("day_1");
const editInstruction = ref("这一天节奏更轻松一点，减少固定安排。");
const weatherLoading = ref(false);
const weatherError = ref("");
const weather = ref<WeatherForecastResponse | null>(null);
const failedImageKeys = ref(new Set<string>());

function formatShortDate(dateText?: string | null): string {
  if (!dateText) return "待定";
  const parts = dateText.split("-");
  return parts.length !== 3 ? dateText : `${parts[1]}-${parts[2]}`;
}

const mapPoints = computed(() => {
  if (!props.itinerary) return [];
  return props.itinerary.days.flatMap((day) =>
    day.spots.map((spot, spotIndex) => ({
      key: `${day.day_index}-${spotIndex}-${spot.name}`,
      dayIndex: day.day_index,
      date: day.date || "待定",
      theme: day.theme || "",
      name: spot.name,
      address: spot.address || spot.location || "待补充",
      latitude: spot.latitude,
      longitude: spot.longitude,
      poiId: spot.poi_id,
      imageUrl: spot.image_url,
      description: spot.description || "暂无说明",
    })),
  );
});

const technicalTipKeywords = ["LLM", "RAG", "LangChain", "Chroma", "演示", "测试", "规则", "模型", "源码"];
const rainWeatherKeywords = ["雨", "阵雨", "雷阵雨", "小雨", "中雨", "大雨"];
const sunnyTipKeywords = ["防晒", "太阳", "日照", "晒"];

const weatherText = computed(() => {
  if (!weather.value) return "";
  return weather.value.days.map((d) => `${d.day_weather || ""}${d.night_weather || ""}`).join(" ");
});

const hasRainyWeather = computed(() => rainWeatherKeywords.some((k) => weatherText.value.includes(k)));

const displayTips = computed(() => {
  if (!props.itinerary) return [];
  const tips = props.itinerary.tips
    .map((t) => t.trim())
    .filter(Boolean)
    .filter((t) => !technicalTipKeywords.some((k) => t.includes(k)));
  const weatherAware = hasRainyWeather.value
    ? tips.filter((t) => !sunnyTipKeywords.some((k) => t.includes(k)))
    : tips;
  if (hasRainyWeather.value) {
    weatherAware.push("天气可能有雨，建议随身带伞或轻便雨衣。");
    weatherAware.push("阴雨天路面湿滑，建议穿防滑鞋。");
  }
  return Array.from(new Set(weatherAware));
});

function buildVisibleItinerary(): Itinerary | null {
  if (!props.itinerary) return null;
  return { ...props.itinerary, tips: displayTips.value };
}

function markImageAsFailed(pointKey: string) {
  failedImageKeys.value = new Set([...failedImageKeys.value, pointKey]);
}

async function loadWeather() {
  if (!props.itinerary?.destination) {
    weather.value = null;
    return;
  }
  weatherLoading.value = true;
  weatherError.value = "";
  try {
    const result = await fetchWeatherForecast(props.itinerary.destination);
    weather.value = result.days.length ? result : null;
    if (!weather.value) weatherError.value = "暂无天气数据，请在出行前自行确认。";
  } catch {
    weather.value = null;
    weatherError.value = "天气信息加载失败。";
  } finally {
    weatherLoading.value = false;
  }
}

watch(
  () => props.itinerary?.destination,
  () => {
    void loadWeather();
  },
  { immediate: true },
);

watch(
  () => props.itinerary?.trip_id,
  () => {
    const first = props.itinerary?.days[0];
    editScope.value = first ? `day_${first.day_index}` : "day_1";
  },
  { immediate: true },
);

async function downloadPlan(format: "pdf" | "markdown") {
  const it = buildVisibleItinerary();
  if (!it) return;
  const busy = format === "pdf" ? exportingPdf : exportingMarkdown;
  busy.value = true;
  try {
    await exportDraft(it, format);
  } catch {
    message.error("导出失败，当前草稿已保留。");
  } finally {
    busy.value = false;
  }
}

async function handleSave() {
  const it = buildVisibleItinerary();
  if (!it) return;
  saving.value = true;
  try {
    await saveTrip(it);
    message.success("行程已保存。");
  } catch {
    message.error("保存行程失败。");
  } finally {
    saving.value = false;
  }
}

async function handleEdit() {
  if (!props.itinerary) return;
  const instruction = editInstruction.value.trim();
  if (!instruction) {
    message.warning("请先输入想如何调整行程。");
    return;
  }
  editing.value = true;
  try {
    const updated = await editTrip({
      trip_id: props.itinerary.trip_id,
      current_itinerary: props.itinerary,
      user_instruction: instruction,
      edit_scope: editScope.value,
      preserve_constraints: ["保留预算结构", "保留目的地和旅行日期"],
    });
    if (updated.edit_status !== "applied") {
      message.info("未找到可执行的调整，已保留原行程。可尝试“取消景点”或“更轻松”。");
      return;
    }
    emit("updated", updated);
    message.success("行程已智能调整。");
  } catch {
    message.error("智能调整失败。");
  } finally {
    editing.value = false;
  }
}
</script>

<template>
  <section v-if="itinerary" class="result-page">
    <!-- 侧边栏 -->
    <aside class="sidebar">
      <div class="sidebar__section">
        <div class="sidebar__label">操作</div>
        <button class="ios-btn ios-btn--text" @click="$emit('backHome')">← 返回规划</button>
        <button class="ios-btn ios-btn--text" :disabled="saving" @click="handleSave">
          {{ saving ? "保存中..." : "保存行程" }}
        </button>
        <button class="ios-btn ios-btn--text" @click="$emit('viewHistory')">历史列表</button>
      </div>
      <div class="sidebar__divider" />
      <div class="sidebar__section">
        <div class="sidebar__label">导出</div>
        <button class="ios-btn ios-btn--text" :disabled="exportingPdf" @click="downloadPlan('pdf')">
          {{ exportingPdf ? "准备中..." : "导出 PDF" }}
        </button>
        <button class="ios-btn ios-btn--text" :disabled="exportingMarkdown" @click="downloadPlan('markdown')">
          {{ exportingMarkdown ? "准备中..." : "导出 Markdown" }}
        </button>
      </div>
    </aside>

    <!-- 主内容 -->
    <div class="result-content">
      <!-- 行程概览 -->
      <div class="ios-card">
        <h2 class="ios-card__title">{{ itinerary.destination }}旅行计划</h2>
        <div class="ios-info">
          <span class="ios-info__label">行程 ID</span>
          <span data-testid="trip-id-value" style="overflow-wrap:anywhere">{{ itinerary.trip_id }}</span>
        </div>
        <div class="ios-info">
          <span class="ios-info__label">日期</span>
          <span>{{ itinerary.days[0]?.date || "待定" }} 至 {{ itinerary.days[itinerary.days.length - 1]?.date || "待定" }}</span>
        </div>
        <p class="ios-summary">{{ itinerary.summary }}</p>
        <div v-if="displayTips.length" class="ios-tips">
          <div class="ios-tips__title">旅行提示</div>
          <ul><li v-for="tip in displayTips" :key="tip">{{ tip }}</li></ul>
        </div>
      </div>

      <!-- 预算与按天花费（前一个卡放在左/右栅格，按天花费自动跨整行） -->
      <BudgetPanel :itinerary="itinerary" />

      <!-- 地图 -->
      <div class="ios-card ios-card--map">
        <div class="ios-card__header">景点地图</div>
        <AmapTripMap :points="mapPoints" />
      </div>

      <!-- 天气 -->
      <WeatherPanel :loading="weatherLoading" :error="weatherError" :weather="weather" />

      <!-- 智能调整 -->
      <TripEditPanel
        v-model:edit-scope="editScope"
        v-model:edit-instruction="editInstruction"
        :days="itinerary.days"
        :editing="editing"
        @submit="handleEdit"
      />

      <!-- 地图点位明细 -->
      <div class="ios-card ios-card--full">
        <div class="ios-card__header">地图点位明细</div>
        <div class="ios-point-grid">
          <div v-for="point in mapPoints" :key="point.key" class="ios-point">
            <div class="ios-point__head">
              <span>第{{ point.dayIndex }}天 · {{ point.name }}</span>
              <span>{{ formatShortDate(point.date) }}</span>
            </div>
            <img
              v-if="point.imageUrl && !failedImageKeys.has(point.key)"
              class="ios-point__img"
              :src="point.imageUrl"
              :alt="`${point.name} 图片`"
              @error="markImageAsFailed(point.key)"
            />
            <div v-else class="ios-point__img ios-point__img--empty">暂无图片</div>
            <div class="ios-point__info"><span class="ios-muted">主题：</span>{{ point.theme }}</div>
            <div class="ios-point__info"><span class="ios-muted">地址：</span>{{ point.address }}</div>
            <div class="ios-point__desc">{{ point.description }}</div>
          </div>
        </div>
      </div>

      <!-- 每日行程 -->
      <DayScheduleList :days="itinerary.days" />
    </div>
  </section>

  <section v-else class="empty-state">
    <div class="ios-card" style="text-align:center; max-width:480px; margin:80px auto;">
      <h2 style="margin:0 0 12px;">还没有生成结果</h2>
      <p class="ios-muted" style="margin:0 0 20px;">先回到规划页生成一条行程。</p>
      <button class="ios-btn ios-btn--primary" @click="$emit('backHome')">返回规划页</button>
    </div>
  </section>
</template>

<style scoped>
.result-page {
  display: grid;
  grid-template-columns: 180px 1fr;
  gap: 16px;
}

.sidebar {
  align-self: start;
  position: sticky;
  top: 76px;
  padding: 16px;
  border-radius: 12px;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.sidebar__section {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.sidebar__label {
  font-size: 12px;
  font-weight: 600;
  color: #8E8E93;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  padding: 4px 8px;
  margin-bottom: 4px;
}

.sidebar__divider {
  height: 0.5px;
  background: rgba(0, 0, 0, 0.06);
  margin: 8px 0;
}

.ios-btn {
  border: none;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s ease;
  text-align: left;
}

.ios-btn:active { transform: scale(0.97); }
.ios-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.ios-btn--text { background: transparent; color: #007AFF; }
.ios-btn--primary { background: #007AFF; color: #FFFFFF; }

.result-content {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}

.ios-card {
  padding: 20px;
  border-radius: 12px;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.ios-card--full { grid-column: 1 / -1; }
.ios-card--map { min-height: 320px; }

.ios-card__title {
  margin: 0 0 16px;
  font-size: 22px;
  font-weight: 700;
  color: #1C1C1E;
}

.ios-card__header {
  font-size: 15px;
  font-weight: 600;
  color: #1C1C1E;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-info {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 0.5px solid rgba(0, 0, 0, 0.04);
  font-size: 14px;
  color: #3C3C43;
}

.ios-info__label { color: #8E8E93; }
.ios-summary { margin: 14px 0 0; font-size: 14px; line-height: 1.7; color: #3C3C43; }
.ios-muted { color: #8E8E93; font-size: 13px; }

.ios-tips {
  margin-top: 16px;
  padding: 14px 16px;
  border-radius: 10px;
  background: #F2F2F7;
}

.ios-tips__title { font-size: 13px; font-weight: 600; color: #3C3C43; margin-bottom: 8px; }
.ios-tips ul { margin: 0; padding-left: 18px; font-size: 13px; color: #636366; line-height: 1.8; }

.ios-point-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 10px;
}

.ios-point {
  border-radius: 10px;
  overflow: hidden;
  border: 0.5px solid rgba(0, 0, 0, 0.06);
}

.ios-point__head {
  display: flex;
  justify-content: space-between;
  padding: 10px 12px;
  background: #F2F2F7;
  font-size: 13px;
  font-weight: 600;
  color: #3C3C43;
}

.ios-point__img {
  display: block;
  width: 100%;
  height: 140px;
  background-color: #F2F2F7;
  object-fit: cover;
}

.ios-point__img--empty {
  display: grid;
  place-items: center;
  font-size: 13px;
  color: #8E8E93;
}

.ios-point__info { padding: 6px 12px 0; font-size: 13px; color: #3C3C43; }
.ios-point__desc { padding: 8px 12px 12px; font-size: 13px; color: #636366; line-height: 1.6; }

.empty-state { min-height: 400px; }

@media (max-width: 960px) {
  .result-page { grid-template-columns: 1fr; }
  .sidebar { position: static; display: flex; gap: 16px; flex-wrap: wrap; }
  .sidebar__section { flex-direction: row; flex-wrap: wrap; gap: 8px; }
  .sidebar__divider { display: none; }
  .sidebar__label { display: none; }
  .result-content { grid-template-columns: 1fr; }
}
</style>
