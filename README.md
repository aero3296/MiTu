# 觅途 · MiTu

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Frontend-Vue%203%20%2B%20TypeScript-42B883?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![ChromaDB](https://img.shields.io/badge/RAG-ChromaDB-F59E0B)](https://www.trychroma.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**觅途（MiTu）** 是一个面向中文旅行场景的全链路 AI 旅行规划系统，融合大语言模型、本地攻略 RAG 检索、高德地图 POI 约束规划、天气感知与预算核算，提供从**行程生成、地图可视化、自然语言局部调整、历史管理到 PDF / Markdown 导出**的一体化体验。

---

## 核心功能

- **双路径城市规划引擎**：
  - **精选城市 RAG 路径**：内置北京、大理、成都、西安、厦门、三亚 6 个热门城市本地攻略，结合 ChromaDB 向量检索、Query Rewrite、目的地元数据隔离与 Cross-encoder Rerank 生成贴合偏好的行程。
  - **动态城市 POI 约束路径**：面向其他国内城市，自动进行行政区解析（含直辖市与区县级 `adcode` 精确过滤）并采集高德真实景点、餐饮与住宿 POI 候选池，约束模型仅从真实 POI ID 中编排，避免虚构地点。
- **开箱即用的离线体验模式**：无需配置外部 API 密钥即可通过 Docker Compose 启动，并完整试用 6 个内置城市的行程生成、预算拆分、局部调整、历史保存与文档导出。
- **精细化人数与预算拆分**：支持 1–30 天、1–50 人规划；按交通、住宿、餐饮、门票与预留费用分项核算，并提供每日花费明细与超额提醒。
- **地图可视化与天气感知**：集成高德地图 JavaScript API 与 Web 服务，展示景点经纬度、路线耗时、点位图片及打卡标记；结合实时天气预报自动补充雨天/防滑等出行提示。
- **自然语言局部智能调整**：支持按单日范围输入自然语言指令（如“轻松一点”“取消景点”等），在保留预算结构与真实 POI 绑定的前提下局部更新行程。
- **历史记录与草稿导出**：SQLite 持久化已保存行程；支持直接将当前页面草稿导出为排版清晰的中文 **PDF** 或 **Markdown**，且不覆盖或静默修改已保存记录。
- **缓存与可观测性**：可选接入 Redis 缓存天气、地图、RAG 与 Rerank 结果；全链路分项统计 Query Rewrite / Embedding / Rerank / Planner 的 Token 消耗，并提供 `/trip/stats` 汇总接口。

---

## 系统架构

```mermaid
flowchart LR
    User([浏览器用户]) --> Web["Vue 3 + TypeScript 前端<br/>(规划 / 结果 / 历史 / 高德地图)"]
    Web --> Nginx["Nginx 静态托管 & API 反向代理"]
    Nginx --> API["FastAPI 后端<br/>(/trip /weather /export /health)"]

    API --> Resolver["CityResolver & CandidatePool<br/>(行政区解析 / POI 候选过滤)"]
    API --> TripSvc["TripService<br/>(行程编排 / 预算核算 / 局部调整)"]
    TripSvc --> Agent["TripPlannerAgent<br/>(OpenAI-Compatible LLM)"]
    TripSvc --> RAG["RAG Retriever<br/>(ChromaDB + Rerank + 本地攻略)"]
    TripSvc --> Ext["MapService & WeatherService<br/>(高德 Web 服务 API)"]
    TripSvc --> Cache["Redis 缓存 (可选)"]
    API --> DB["SQLite 持久化"]
    API --> Export["ExportService<br/>(Markdown / ReportLab 中文 PDF)"]
```

---

## 目录结构

```text
MiTu/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI 入口与路由 (trip, weather, export)
│   │   ├── agents/         # 行程规划 Agent、动态 POI Planner 与 RAG Tool
│   │   ├── models/         # Pydantic 数据模型与 SQLAlchemy ORM 模型
│   │   ├── rag/            # 攻略目录、向量库封装、检索重排与知识库校验
│   │   ├── services/       # 城市解析、候选池、行程、预算、地图、天气、缓存、存储、导出
│   │   └── config.py       # 环境变量与服务配置
│   ├── data/               # 6 个内置城市本地 Markdown 攻略与检索规则
│   ├── eval/               # RAG 检索评估用例集
│   ├── scripts/            # 向量入库、知识库一致性校验、检索评估与连通性诊断脚本
│   ├── tests/              # 后端单元测试与接口集成测试
│   ├── .env.example
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── views/          # 规划页 (Home)、结果页 (Result)、历史页 (History)
│   │   ├── components/     # 高德地图组件 (AmapTripMap)
│   │   ├── services/       # Axios API 客户端与草稿导出下载
│   │   └── types/          # TypeScript 类型定义
│   ├── e2e/                # Playwright 端到端测试
│   ├── .env.example
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
├── docker-compose.yaml     # Redis + Backend + Frontend 一键编排
├── start.ps1               # Windows PowerShell 一键启动脚本
├── pytest.ini
└── LICENSE
```

---

## 快速开始

### 方式一：Docker Compose 一键启动（推荐）

环境要求：Docker 及 Docker Compose `2.24+`（支持可选 `env_file`）。

```bash
git clone https://github.com/aero3296/MiTu.git
cd MiTu

# 构建并启动服务（无需 API Key 即可体验 6 个内置城市）
docker compose up -d --build --wait
```

Windows PowerShell 也可直接运行：

```powershell
.\start.ps1
```

启动完成后访问：

- **Web 界面**：`http://127.0.0.1:8088`
- **健康检查**：`http://127.0.0.1:8088/health`
- **API 入口**：`http://127.0.0.1:8088/api`

停止服务（保留 SQLite 与 Redis 数据卷）：

```bash
docker compose down
```

> 如需启用在线大模型、实时高德地图/天气、动态城市规划或在线 Rerank，先复制 `backend/.env.example` 为 `backend/.env` 并填入密钥后重启容器即可。

---

### 方式二：本地前后端分离开发

环境要求：Python `3.11+`、Node.js `20+`。

#### 1. 启动后端

```bash
cd backend
python -m venv .venv

# Linux / macOS
source .venv/bin/activate
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env    # 按需配置模型与高德密钥

# （可选）配置 Embedding 模型后，将本地攻略入库 ChromaDB
python scripts/ingest_data.py

# 启动 FastAPI 服务
uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --reload
```

后端接口文档：`http://127.0.0.1:8000/docs`

#### 2. 启动前端

```bash
cd frontend
cp .env.example .env    # 将 VITE_API_BASE_URL 设为 http://127.0.0.1:8000
npm install
npm run dev
```

前端开发地址：`http://localhost:5173`，更多说明见 [frontend/README.md](frontend/README.md)。

---

## 环境变量说明

### 后端配置（`backend/.env`）

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_PROVIDER` | `openai_compatible` | 模型接口协议类型 |
| `LLM_API_KEY` | *(可选)* | OpenAI-compatible 大模型 API Key |
| `LLM_MODEL` | `gpt-4o-mini` | 行程规划与改写模型名称 |
| `LLM_BASE_URL` | *(可选)* | 自定义模型 API Base URL（如 DashScope 兼容接口） |
| `CHROMA_DB_DIR` | `db/chroma_db` | ChromaDB 本地向量库目录 |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | 向量检索使用的 Embedding 模型 |
| `RERANK_MODEL` | `qwen3-rerank` | 重排模型名称 |
| `REDIS_ENABLED` | `false` | 是否启用 Redis 缓存 |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis 连接地址 |
| `REDIS_KEY_PREFIX` | `mitu` | Redis 缓存键前缀 |
| `AMAP_API_KEY` | *(可选)* | 高德地图 **Web 服务** API Key（用于天气、POI 与路线补全） |
| `ENABLE_AMAP_ENRICHMENT` | `false` | 是否在精选城市路径开启高德地图信息补全 |

### 前端配置（`frontend/.env`）

| 变量名 | 说明 |
| --- | --- |
| `VITE_API_BASE_URL` | 后端 API 地址（Docker 模式下自动代理为 `/api`） |
| `VITE_AMAP_JS_KEY` | 可选的高德 **JavaScript API Key**（用于渲染交互式路线地图） |

---

## 核心 API 概览

| 方法与路径 | 说明 |
| --- | --- |
| `POST /trip/generate` | 根据目的地、日期、人数、预算与偏好生成结构化行程 |
| `POST /trip/edit` | 按指定天数与自然语言指令局部调整当前行程 |
| `POST /trip/save` | 保存当前行程到 SQLite 数据库 |
| `GET /trip` | 获取已保存历史行程列表 |
| `GET /trip/{trip_id}` | 获取指定行程完整详情 |
| `DELETE /trip/{trip_id}` | 删除指定历史行程 |
| `GET /trip/stats` | 查询已保存行程的 Token 消耗汇总统计 |
| `GET /weather/forecast?city=...` | 获取目的地城市天气预报 |
| `POST /export/preview/markdown` | 将当前行程草稿导出为 Markdown |
| `POST /export/preview/pdf` | 将当前行程草稿导出为中文 PDF |
| `GET /export/{trip_id}/markdown` / `pdf` | 导出已保存行程的 Markdown / PDF |
| `GET /health` | 服务健康检查 |

---

## 测试与质量验证

```bash
# 后端单元测试与集成测试（在项目根目录或 backend/ 下运行）
pytest -q

# 本地攻略知识库一致性离线校验
python backend/scripts/validate_knowledge_base.py

# 前端 TypeScript 类型检查与生产构建
cd frontend
npm run build

# 前端 Playwright 端到端测试（需先运行 Docker Compose 本机 8088 实例）
npm run test:e2e
```

---

## 使用说明与数据边界

- 内置 6 个城市的 Markdown 攻略用于 RAG 参考，动态城市的地点数据来源于当次高德 POI 检索结果；门票、餐饮与住宿金额均为规划期估算值，出行前请以实时官方渠道为准。
- 默认部署面向个人或本地团队使用，历史列表不包含多用户账号隔离。

---

## License

本项目基于 [MIT License](LICENSE) 开源。
