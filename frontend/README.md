# 觅途（MiTu）前端开发说明

`frontend/` 是 **觅途（MiTu）** 的 Web 前端应用，基于 `Vue 3 + TypeScript + Vite + Ant Design Vue + Axios` 构建，提供完整的行程规划、结果展示、地图可视化、天气提醒、智能调整、历史记录管理与 PDF / Markdown 导出体验。

## 核心页面与功能

- **规划页（`Home.vue`）**：输入目的地、起止日期、人数、预算、节奏、住宿偏好、旅行与饮食标签及额外说明，调用 `POST /trip/generate` 生成行程。
- **结果页（`Result.vue`）**：展示行程概览、预算明细、按天花费、高德景点地图、天气预报、点位明细与每日日程；支持自然语言智能调整（`POST /trip/edit`）、保存行程（`POST /trip/save`）及草稿导出 PDF / Markdown（`POST /export/preview/{format}`）。
- **历史页（`History.vue`）**：浏览已保存行程列表（`GET /trip`），打开详情（`GET /trip/{trip_id}`）或删除记录（`DELETE /trip/{trip_id}`）。

## 目录结构

```text
frontend/
├── e2e/
│   └── planner.spec.ts         # Playwright 端到端测试
├── src/
│   ├── components/
│   │   └── AmapTripMap.vue     # 高德地图路线与点位标记组件
│   ├── services/
│   │   └── api.ts              # 后端 API 封装与草稿导出下载
│   ├── types/
│   │   └── index.ts            # 行程、天气等 TypeScript 类型定义
│   ├── views/
│   │   ├── Home.vue            # 规划表单页
│   │   ├── Result.vue          # 行程结果页
│   │   └── History.vue         # 历史行程页
│   ├── App.vue
│   └── main.ts
├── .env.example
├── Dockerfile
├── index.html
├── nginx.conf
├── package.json
├── playwright.config.ts
├── tsconfig.json
└── vite.config.ts
```

## 本地开发

### 1. 配置环境变量

复制 `.env.example` 为 `.env`：

```bash
cp .env.example .env
```

按需填写：

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_AMAP_JS_KEY=
```

说明：
- 若浏览器从其他机器访问开发服务器，请将 `VITE_API_BASE_URL` 设为浏览器可访问的后端地址。
- `VITE_AMAP_JS_KEY` 为可选的高德 **JavaScript API Key**（与后端 Web 服务 Key 不同）；未配置时界面仍正常展示行程与点位信息。
- 修改 `.env` 后请重启开发服务器。

### 2. 安装依赖与启动

在 `frontend/` 目录下执行：

```bash
npm install
npm run dev
```

默认监听 `http://localhost:5173`，启动前请确保后端已在 `http://127.0.0.1:8000` 运行：

```bash
cd ../backend
uvicorn app.api.main:app --host 0.0.0.0 --port 8000
```

### 3. 构建与测试

```bash
# TypeScript 类型检查与生产构建
npm run build

# 端到端测试（需先通过 Docker Compose 启动本机 8088 实例）
npm run test:e2e
```
