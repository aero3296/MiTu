import axios from "axios";

import type {
  Itinerary,
  TripDetailResponse,
  TripEditPayload,
  TripListResponse,
  TripRequestPayload,
  TripSaveResponse,
  WeatherForecastResponse,
} from "../types";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

export interface TripGenerationProgress {
  stage: string;
  message: string;
  percent: number;
}

export class TripStreamError extends Error {
  status?: number;
  detail?: unknown;

  constructor(message: string, status?: number, detail?: unknown) {
    super(message);
    this.name = "TripStreamError";
    this.status = status;
    this.detail = detail;
  }
}

export async function generateTrip(payload: TripRequestPayload): Promise<Itinerary> {
  const response = await api.post<Itinerary>("/trip/generate", payload);
  return response.data;
}

function parseSseBlock(rawBlock: string): { event: string; data: unknown } | null {
  const lines = rawBlock.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (!dataLines.length) {
    return null;
  }

  const rawData = dataLines.join("\n");
  try {
    return { event: eventName, data: JSON.parse(rawData) };
  } catch {
    return { event: eventName, data: rawData };
  }
}

export async function generateTripStream(
  payload: TripRequestPayload,
  onProgress?: (progress: TripGenerationProgress) => void,
  signal?: AbortSignal,
): Promise<Itinerary> {
  const baseUrl = API_BASE_URL.replace(/\/$/, "");
  const response = await fetch(`${baseUrl}/trip/generate/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (response.status === 404 || response.status === 405 || !response.body) {
    return generateTrip(payload);
  }

  if (!response.ok) {
    let errorBody: unknown = null;
    try {
      errorBody = await response.json();
    } catch {
      errorBody = null;
    }
    const detail =
      errorBody && typeof errorBody === "object" && "detail" in errorBody
        ? (errorBody as { detail: unknown }).detail
        : errorBody;
    throw new TripStreamError("行程生成请求失败", response.status, detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let finalItinerary: Itinerary | null = null;

  const processBlock = (block: string) => {
    const parsed = parseSseBlock(block);
    if (!parsed || !parsed.data || typeof parsed.data !== "object") {
      return;
    }
    const data = parsed.data as Record<string, unknown>;
    if (parsed.event === "progress") {
      onProgress?.({
        stage: String(data.stage ?? ""),
        message: String(data.message ?? "正在处理..."),
        percent: Number(data.percent ?? 0),
      });
    } else if (parsed.event === "result" && data.itinerary) {
      onProgress?.({
        stage: String(data.stage ?? "done"),
        message: String(data.message ?? "行程生成完成"),
        percent: Number(data.percent ?? 100),
      });
      finalItinerary = data.itinerary as Itinerary;
    } else if (parsed.event === "error") {
      const status = typeof data.status_code === "number" ? data.status_code : 500;
      throw new TripStreamError("行程生成失败", status, data.detail);
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      if (part.trim()) {
        processBlock(part);
      }
    }
  }

  if (buffer.trim()) {
    processBlock(buffer);
  }

  if (finalItinerary) {
    return finalItinerary;
  }

  return generateTrip(payload);
}

export async function editTrip(payload: TripEditPayload): Promise<Itinerary> {
  const response = await api.post<Itinerary>("/trip/edit", payload);
  return response.data;
}

export async function saveTrip(itinerary: Itinerary): Promise<TripSaveResponse> {
  const response = await api.post<TripSaveResponse>("/trip/save", {
    trip_id: itinerary.trip_id,
    itinerary,
    user_id: "frontend_demo_user",
  });
  return response.data;
}

export async function listTrips(): Promise<TripListResponse> {
  const response = await api.get<TripListResponse>("/trip");
  return response.data;
}

export async function getTripDetail(tripId: string): Promise<TripDetailResponse> {
  const response = await api.get<TripDetailResponse>(`/trip/${tripId}`);
  return response.data;
}

export async function deleteTrip(tripId: string): Promise<void> {
  await api.delete(`/trip/${tripId}`);
}

export async function fetchWeatherForecast(city: string): Promise<WeatherForecastResponse> {
  const response = await api.get<WeatherForecastResponse>("/weather/forecast", {
    params: { city },
  });
  return response.data;
}

export async function exportDraft(itinerary: Itinerary, format: "pdf" | "markdown") {
  const response = await api.post<Blob>(`/export/preview/${format}`, itinerary, { responseType: "blob" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(response.data);
  link.download = `觅途-${itinerary.destination}-行程.${format === "pdf" ? "pdf" : "md"}`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

export default api;
