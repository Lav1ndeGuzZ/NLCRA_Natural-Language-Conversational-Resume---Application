# NLCRA · 自然语言对话式简历生成与精准投放

一个面向学生/求职者的单用户求职工作台：用自然语言对话梳理经历，系统先分析再生成结构化简历，随后完成岗位匹配、多渠道投递、回信解析与状态跟踪。

- 前端：React 19 + Vite + Ant Design 6 + TanStack Query + Zustand
- 后端：Python 3.12+ / FastAPI / Pydantic v2 / SQLite（WAL）
- 模型：DeepSeek（BYOK：在页面填写自己的 Key，按请求头 `x-deepseek-key` 逐次传给后端；服务端 `.env` 仅作兜底）
- 岗位来源：猎聘 Agent API、公开岗位页多来源采集（智联 / BOSS / 前程无忧 / 猎聘 / 拉勾 / 实习僧 / 应届生 / 牛客 / 高校就业网 / 企业官网）、JD 文本导入、QQ 邮箱渠道、官网爬虫
- 投递渠道：猎聘 Agent API、QQ 邮箱 SMTP、本机 RPA 助手（本人登录态站内投递）
- 回信渠道：QQ 邮箱 IMAP

**线上体验地址**：<https://nlcra-job-workbench.app.workbuddy.host/?sharecode=NPTBAH7MC2>

> 当前定位是**可运行的初赛交付版本**。猎聘是唯一提供官方 Agent API 的平台，第二家及以上平台由「公开岗位页采集 + 邮箱渠道 + 本机 RPA 助手」覆盖；真实 QQ 发信/收信、真实猎聘投递需要用户自备凭证；本机助手的真实浏览器模式需要本机安装 Playwright。

---

## 1. 核心能力

### 连接配置（统一凭证入口）

- 侧边栏「连接配置」集中管理四类凭证：DeepSeek API Key、猎聘 token、QQ 邮箱与授权码、本机助手配对。
- 凭证只存当前标签页的 `sessionStorage`，随请求头传给后端，关闭标签页即失效；后端**不落库、不写审计日志**，环境变量只作兜底。
- DeepSeek 支持「测试连接」（`POST /api/llm/verify`）与一键清除；未填 Key 时自动走演示模式，不影响其他功能。
- 请求头优先级：`x-deepseek-key` > 后端 `.env` 的 `DEEPSEEK_API_KEY`。
- CORS 只放行七个自定义请求头，无通配符。

### 简历生成

- 对话引导采集 6 类信息：
  1. 项目/课题
  2. 学校、专业、成绩（GPA/排名/均分）
  3. 工作/实习经历
  4. 技能
  5. 项目经验
  6. 求职意向
- **先分析再填充**：先输出优势、缺口、修改建议和完整度评分，再进入模板预览。
- 结构化 JSON 持久化到 SQLite。
- 4 套简历模板：经典单栏、现代蓝线、紧凑一页、稳重深色。
- 支持导出 **DOCX** 和 **PDF**。

### 岗位匹配与多渠道岗位采集

- 猎聘 `search-job` 检索岗位，规则评分 + DeepSeek 评分，输出匹配项、缺口和建议。
- **多来源岗位采集（邮箱渠道）**：
  - 批量公开链接：`POST /api/official/crawl-batch`，按域名自动标注来源；列表页自动跟进详情页，单岗位详情页直接入库。
  - 粘贴 JD / 招聘邮件正文：`POST /api/official/import-text`，自动识别来源并提取投递邮箱。
  - 来源识别：`zhaopin` / `boss` / `51job` / `liepin` / `lagou` / `shixiseng` / `yingjiesheng` / `nowcoder` / `campus` / `official` / `manual` / `email`。
  - 邮箱提取采用上下文优先 + 反查，过滤图片名、示例邮箱等噪声，并记录识别方式（`email_source`）。

### 本机 RPA 助手（线上队列 + 线下执行）

- 网页「本机助手」页生成 6 位一次性配对码，绑定本机设备并签发设备 token（服务端只存哈希）。
- 线上创建任务入队（同平台同岗位幂等去重），本机脚本轮询领取，在**本人 Chrome 登录态**下完成智联/BOSS 等站内投递。
- 进度与回执回传线上（执行中 / 需人工 / 成功 / 失败），附带截图；任务支持取消、设备支持吊销。
- 遇到登录失效或验证码会暂停为「等待人工处理」，本机浏览器提示本人操作；任务之间随机间隔 4–8 秒限速。
- 登录态保存在本机目录，不上传服务器；`--mock` 模式只用标准库即可跑通全链路。

### 官网渠道

- 按求职意向/关键词搜索企业招聘官网，优先使用最近一次职位搜索的公司名单。
- 抓取职位列表 → 进入职位详情页 → 提取岗位和招聘邮箱。
- 有 SSRF 防护，只允许公开 http/https 地址。
- 抓取结果可一键填入邮件投递。

### 邮件投递与回信闭环

- QQ 邮箱 SMTP 发信，自动附带 DOCX + PDF 简历；邮件开头按岗位来源生成说明。
- QQ 邮箱 IMAP 同步回信，自动分类：面试邀请、Offer、未通过、已查看、其他。
- 按招聘邮箱/公司/岗位匹配投递记录，自动更新状态；回信关联保留岗位来源与 `jd_url`。
- 未读回信进入工作台提醒；投递 3/7/14 天未更新也会提醒；支持手动改状态并区分「手动」与「邮件回信」。

### 高可用与降级（E10–E17）

- 存活探针 `/api/health/live`、就绪探针 `/api/health/ready`（WAL 与可写检查）、运维状态 `/api/ops/status`。
- 猎聘查询失败按指数退避重试（401 不重试）；连续失败触发熔断，冷却后半开探测自动恢复。
- 搜索结果按查询条件缓存，上游故障时回退陈旧缓存并标记 `degraded=true`。
- 投递幂等：同会话同岗位重复/并发提交只生效一次；投递类 POST 不自动重试。
- SQLite WAL + `busy_timeout` + `BEGIN IMMEDIATE`，并发写入不锁错；上游并发数有上限。
- 未配置或连不上 DeepSeek 时，匹配自动降级为规则匹配并返回原因；支持多 worker 共享同一 SQLite。

---

## 2. 业务闭环

```text
连接配置（DeepSeek Key / 猎聘 token / QQ 邮箱）
  → 对话采集 → 结构化抽取 → 简历分析（优势/缺口/建议） → 模板简历 + JSON 保存
  → 求职意向
  → 岗位获取（猎聘搜索 / 公开页采集 / JD 文本 / 邮箱渠道 / 官网抓取）
  → 匹配评分（模型 / 规则降级）
  → 确认投递（猎聘 API / QQ 邮件 / 官网邮箱 / 本机 RPA 助手）
  → 回信同步与解析（IMAP + 本机助手回执）
  → 状态更新 + 主动提醒
  → 下一轮匹配/投递
```

---

## 3. 目录结构

```text
backend/
  app/
    api/            health / demo / liepin / llm / match / resume /
                    applications / email / official / reminders / agent
    services/       deepseek / liepin / extract / match / store /
                    resilience / resume_docx / resume_pdf / resume_templates /
                    resume_analyze / emailer / crawler / company_search /
                    agent_store / security
    models/         Pydantic 数据模型
    db.py           SQLite schema 与迁移（官方岗位、设备配对、任务队列）
    main.py         FastAPI 入口
  requirements.txt
agent/
  rpa_agent.py      本机 RPA 助手（纯标准库 + 可选 Playwright）
frontend/
  src/
    pages/          工作台 / 连接配置 / 职位搜索 / 投递中心 / 本机助手 /
                    简历中心 / 对话助手 / 设置
    api/client.ts   所有前端 API 调用
    store/session.ts
evidence/           实测证据日志 E01–E21
Dockerfile.web      React build + Caddy
Caddyfile           静态页 + /api 反代
docker-compose.yml  api + web
.env.example        Docker 部署环境变量示例
backend/.env.example 本地后端环境变量示例
```

`docs/` 与 `research/` 已在 `.gitignore` 中排除，不随仓库上传。

---

## 4. 本地运行

### 4.1 环境要求

- Python 3.12+
- Node.js 20+（推荐 22/24）
- npm

### 4.2 后端

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r backend/requirements.txt

# Windows
copy backend\.env.example backend\.env
# macOS / Linux
# cp backend/.env.example backend/.env

# 编辑 backend/.env；DEEPSEEK_API_KEY 可留空，页面「连接配置」填自己的 Key 即可
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

接口文档：<http://127.0.0.1:8000/docs>

健康检查：<http://127.0.0.1:8000/api/health>

### 4.3 前端

```bash
cd frontend
npm install
npm run dev
```

打开 <http://127.0.0.1:5173>。Vite 会把 `/api` 代理到 `127.0.0.1:8000`。

### 4.4 VS Code 一键启动

已提供 `.vscode/tasks.json`：

1. VS Code 打开项目；
2. `Terminal → Run Task...`；
3. 选择 **启动全部（前端 + 后端）**；
4. 打开 <http://127.0.0.1:5173>。

也可以单独运行 **后端: 启动** / **前端: 启动**。

### 4.5 不配置外部服务也能跑

- 未填 DeepSeek Key：使用演示回复和规则匹配；
- 未连接猎聘：职位页使用演示职位；
- 未配置 QQ 邮箱：邮件发送/回信同步会提示先填写授权码；
- 公开页采集与官网爬虫只依赖公网访问，不需要任何凭证。

### 4.6 本机 RPA 助手

网页「本机助手」页生成配对码后执行（以智联为例）：

```bash
# 模拟模式：不打开浏览器，验证配对、任务、回执、截图全链路
python agent/rpa_agent.py --mock --server http://127.0.0.1:8000 --code <6位配对码>

# 真实模式：需先安装浏览器依赖，并使用 --platform 绑定平台
pip install playwright
playwright install chromium
python agent/rpa_agent.py --server http://127.0.0.1:8000 --code <6位配对码> --platform zhaopin
```

常用参数：`--once` 只处理一个任务后退出，`--name` 设备名，`--poll-interval` 轮询间隔，`--user-data-dir` 本机 Chrome 用户目录（保存登录态，默认 `~/.nlcr-agent/chrome-profile`），`--human-timeout` 等待人工处理的最长秒数，`--config` 自定义选择器 JSON。状态目录可用环境变量 `NLCR_AGENT_STATE_DIR` 调整。

---

## 5. 环境变量

### 本地：`backend/.env`

| 变量 | 说明 |
| --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek Key 兜底值；页面未填 Key 时使用；均为空则进入演示模式 |
| `DEEPSEEK_BASE_URL` | 默认 `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | 默认 `deepseek-chat` |
| `APP_ACCESS_CODE` | 可选共享访问码；设置后所有 `/api` 请求需携带 `x-access-code` |
| `DATABASE_PATH` | SQLite 路径，默认 `backend/data/nlcra.db` |
| `DEMO_MODE` | 是否允许无 Key 时使用演示数据 |
| `CORS_ORIGINS` | 本地开发跨域来源 |
| `AUDIT_LOG_PATH` | 审计日志位置，默认与数据库同目录的 `audit.log` |

高可用相关（均有默认值，按需调整）：`LIEPIN_RETRY_ATTEMPTS`、`LIEPIN_CIRCUIT_FAIL_THRESHOLD`、`LIEPIN_CIRCUIT_RESET_SECONDS`、`LIEPIN_CACHE_TTL_SECONDS`、`LIEPIN_CACHE_STALE_SECONDS`、`LIEPIN_MAX_CONCURRENCY`、`LIEPIN_APPLY_PENDING_SECONDS`，以及对应的 `DEEPSEEK_*` 重试/熔断/并发项。多进程部署用 `WEB_CONCURRENCY` 控制 worker 数。

### Docker：项目根目录 `.env`

Docker Compose 的 `api` 服务读取根目录 `.env`，字段与 `backend/.env` 基本一致。

```bash
cp .env.example .env
# 编辑 .env：按需填写 DEEPSEEK_API_KEY / APP_ACCESS_CODE / DEMO_MODE
docker compose up -d --build
```

打开 <http://服务器IP:8080>。

- `api`：FastAPI，仅在 Compose 内网暴露 `8000`；
- `web`：Caddy，静态页 + `/api` 反代；
- SQLite 数据默认在容器可写目录，生产部署建议挂载持久化卷。

### 凭证说明

| 凭证 | 存放位置 | 传递方式 | 是否入库 |
| --- | --- | --- | --- |
| DeepSeek Key | 浏览器 `sessionStorage`（`nlcra.deepseek_key`） | 请求头 `x-deepseek-key`，服务端 `.env` 兜底 | 否 |
| 猎聘 token | 浏览器 `sessionStorage` | 请求头 `x-user-token` | 否 |
| QQ 邮箱 / 授权码 | 浏览器 `sessionStorage` | 请求头 `x-qq-email` / `x-qq-auth-code` | 否 |
| 本机助手设备 token | 本机 `~/.nlcr-agent/state.json` | 请求头 `x-agent-token` | 仅存哈希 |
| 简历/对话/投递记录/任务队列 | 本地 SQLite | — | 是，按匿名 `session_id` 隔离 |

后端只在单次请求内使用凭证；审计日志记录操作与结果，不记录 Key / token 明文。

---

## 6. 使用流程

1. **连接配置**
   - 打开「连接配置」，按需填写自己的 DeepSeek Key（可点「测试连接」校验）、猎聘 token、QQ 邮箱与授权码；
   - 凭证只保存在当前标签页，关闭标签页后自动失效。

2. **对话采集**
   - 打开「对话助手」，按 6 类信息逐步回答；
   - 助手一次只追问一个关键问题。

3. **分析与生成简历**
   - 对话整理后，系统先分析简历，再进入「简历中心」；
   - 选择模板，按建议补充缺口；
   - 保存 JSON，导出 DOCX/PDF。

4. **岗位匹配**
   - 在「职位搜索」输入关键词/城市/薪资；
   - 搜索真实猎聘职位，点击「匹配分析」查看分数和缺口；
   - 有招聘邮箱的职位可直接点「邮件」进入投递中心。

5. **多来源采集与投递**
   - 在「投递中心」的「多来源岗位采集（邮箱渠道）」卡片粘贴公开岗位链接批量采集，或直接粘贴 JD / 招聘邮件正文导入；
   - 采集结果带来源与邮箱识别方式标签，可直接带邮箱进入邮件投递；
   - 或在「官网渠道」按意向搜索企业官网，抓取职位后投递；
   - 需要本人登录态的平台，到「本机助手」页配对设备、创建任务，由本机脚本执行。

6. **回信与状态**
   - 点「同步收件箱回信」；
   - 系统解析回信并更新投递状态；
   - 工作台会显示未读回信和 3/7/14 天跟进提醒。

---

## 7. 主要接口

共 50 个路由（`/api/*` 49 个 + 根路径 `GET /`，完整清单见接口文档 `/docs`）。

### 健康与运维

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 健康检查、DeepSeek/演示模式状态 |
| `GET` | `/api/health/live` | 存活探针 |
| `GET` | `/api/health/ready` | 就绪探针（数据库 WAL 与可写检查） |
| `GET` | `/api/ops/status` | 运维状态汇总 |
| `GET` | `/api/config` | 前端可见的配置状态 |

### 简历

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/resume/templates` | 模板列表 |
| `POST` | `/api/resume/extract` | 从对话抽取结构化简历 |
| `POST` | `/api/resume/analyze` | 简历分析与缺口 |
| `GET/PUT` | `/api/resume` | 读取/保存简历与模板 |
| `POST` | `/api/resume/export/docx` | 导出 DOCX |
| `POST` | `/api/resume/export/pdf` | 导出 PDF |

### 对话与匹配

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/llm/chat` | 非流式对话 |
| `POST` | `/api/llm/chat/stream` | SSE 流式对话 |
| `POST` | `/api/llm/verify` | 校验请求头里的 DeepSeek Key（无 Key 400、无效 401） |
| `GET/PUT` | `/api/llm/history` | 对话历史 |
| `POST` | `/api/match/score` | 简历 × 职位匹配评分 |

### 猎聘

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/liepin/resume` | 读取猎聘简历 |
| `POST` | `/api/liepin/jobs/search` | 搜索职位，支持多页合并 |
| `POST` | `/api/liepin/apply` | 猎聘投递 |

### 邮件 / 官网 / 状态

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/email/draft` | 生成岗位匹配邮件 |
| `POST` | `/api/email/send` | 发送邮件 + 简历附件 |
| `POST` | `/api/email/sync` | 同步 QQ 收件箱回信 |
| `GET` | `/api/email/replies` | 回信列表 |
| `POST` | `/api/email/replies/read` | 标记回信已读 |
| `POST` | `/api/official/discover` | 按意向/关键词发现企业招聘官网 |
| `POST` | `/api/official/crawl` | 抓取官网职位与邮箱 |
| `POST` | `/api/official/crawl-batch` | 批量采集公开岗位链接（多来源） |
| `POST` | `/api/official/import-text` | 粘贴 JD / 邮件正文导入岗位 |
| `GET` | `/api/official/jobs` | 已抓取/导入的岗位及来源 |
| `GET` | `/api/applications` | 投递记录 |
| `POST` | `/api/applications` | 创建投递记录 |
| `PATCH` | `/api/applications/{id}` | 更新状态/备注/来源 |
| `GET` | `/api/reminders` | 跟进提醒与未读回信 |

### 本机助手

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/agent/pair/start` | 网页生成 6 位配对码 |
| `POST` | `/api/agent/pair/claim` | 本机助手用配对码换取设备 token |
| `GET` | `/api/agent/devices` | 已配对设备列表（不含 token） |
| `DELETE` | `/api/agent/devices/{id}` | 吊销设备 |
| `POST` | `/api/agent/tasks` | 创建同步任务（同岗位幂等去重） |
| `GET` | `/api/agent/tasks` | 任务列表与回执 |
| `POST` | `/api/agent/tasks/{id}/cancel` | 取消任务 |
| `GET` | `/api/agent/tasks/{id}/screenshot` | 查看任务截图 |
| `POST` | `/api/agent/poll` | 本机助手领取任务 |
| `POST` | `/api/agent/heartbeat` | 设备在线心跳 |
| `POST` | `/api/agent/tasks/{id}/progress` | 回传进度、回执与截图 |

请求头：

- `x-deepseek-key`：用户自己的 DeepSeek Key，仅 LLM/抽取/匹配/校验接口使用；
- `x-user-token`：猎聘 token；
- `x-access-code`：设置了 `APP_ACCESS_CODE` 时需要；
- `x-session-id`：匿名数据隔离标识；
- `x-qq-email` / `x-qq-auth-code`：QQ 邮箱连接器凭证，仅邮件接口使用；
- `x-agent-token`：本机助手设备 token，仅 `/api/agent/*` 的助手侧接口使用。

---

## 8. 测试与检查

```bash
# 后端语法检查
python -m compileall backend/app

# 前端构建
cd frontend
npm run build
```

### 证据索引（`evidence/`）

| 日志 | 内容 |
| --- | --- |
| E01–E03 | 健康检查、无 token / 无效 token 的 401 行为 |
| E05–E09 | 简历抽取、匹配评分、投递创建/重复创建/列表 |
| E10–E17 | 高可用：探针、重试、熔断、缓存降级、投递幂等、并发、模型降级、多 worker |
| E18 | 请求级 DeepSeek Key：400/401/200、chat/stream/extract/match 透传、审计无 Key 明文 |
| E19 | 多来源采集（mock 上游）：来源识别、上下文邮箱提取、邮箱渠道投递与回信关联 |
| E20 | 本机助手：配对、任务幂等、mock 执行、回执与截图、取消与吊销 |
| E21 | 公开岗位页多来源实证：真实 HTTP 服务 + 临时库，抓取实习僧/牛客/高校就业网，仅带 `x-session-id` |

### 手工验收建议

- [ ] 未填 Key 时，对话/匹配走演示模式；填入自己的 Key 后「测试连接」通过并切到真实模型；
- [ ] 关闭标签页重开，凭证已清空（只存 `sessionStorage`）；
- [ ] 对话采集后能先分析、再保存、再导出 DOCX/PDF；
- [ ] 4 套模板导出结果不同；
- [ ] 猎聘 token 能读取简历、搜索职位；
- [ ] 公开岗位链接批量采集能标注多家来源并提取邮箱；单岗位详情页不混入导航；
- [ ] 粘贴 JD 文本能导入并识别来源/邮箱；
- [ ] 无邮箱职位可手动填邮箱后发送；
- [ ] QQ 邮箱能发出带 DOCX + PDF 的邮件；
- [ ] 官网 URL 能抓出职位和邮箱；
- [ ] 服务员离线时本机助手任务保持等待；助手启动后领取并回传进度、回执与截图；
- [ ] IMAP 同步后回信能匹配投递记录并更新状态；
- [ ] 工作台能看到未读回信和 3/7/14 天提醒。

### 3 分钟演示步骤

1. **连接配置**（20 秒）：打开「连接配置」，填入自己的 DeepSeek Key，点「测试连接」，显示通过；指出凭证只在当前标签页。
2. **对话与简历**（40 秒）：在「对话助手」回答两轮，演示先分析再生成；到「简历中心」切换模板并导出。
3. **多来源岗位**（40 秒）：在「投递中心」粘贴 2–3 个不同平台的公开链接采集，展示来源标签和识别出的邮箱；再粘贴一段 JD 文本导入。
4. **多平台证明**（30 秒）：展示岗位列表里来源至少覆盖两家平台；说明猎聘走官方 API，其他平台走公开页/邮箱，需要登录态的平台走本机助手（简要点开「本机助手」看作队列与设备页）。
5. **高可用与回信**（30 秒）：打开「工作台」展示提醒与状态；口述 E10–E21 证据，说明幂等、熔断、降级与凭证不落库。
6. **收尾**（20 秒）：说明边界（只有猎聘是官方 API，真实发信/投递需本人凭证，本机助手需本人电脑在线）。

---

## 9. 已知边界

- **只有猎聘提供官方 Agent API**：第二家及以上平台由公开岗位页采集、邮箱/JD 文本导入、官网爬虫和本机 RPA 助手覆盖，不是官方接口对接。
- **猎聘不支持投递状态查询**：状态主要靠用户手动回填或 QQ 回信同步。
- **猎聘没有独立职位详情接口**：JD 全文和招聘邮箱不一定随搜索结果返回；缺失时需手动填写或走官网/公开页渠道。
- **本机助手需要用户自己的电脑在线**：线上只负责配对、任务队列与回执存储；关闭电脑后任务保持等待，不丢数据。
- **本机助手真实模式需本人登录态**：遇到登录失效/验证码会停在「等待人工处理」；真实执行依赖本机安装 Playwright 与 Chromium，`--mock` 可无浏览器跑通链路。
- **QQ 邮箱需自行开启 SMTP/IMAP 并生成授权码**，不能使用 QQ 登录密码；仓库内置证据使用 mock 上游，不代表已用真实账号发信。
- **公开页与官网爬虫是有限抓取**：只抓公开静态页面，不登录、不绕验证码；JS 渲染或反爬可能导致职位/邮箱缺失。
- **回信分类是关键词规则**：模糊邮件会归为「其他」，不会强行改状态。
- **单个匿名 session 不是认证**：公开部署请设置 `APP_ACCESS_CODE`，不要把 SQLite 直接暴露到公网。
- **凭证不持久化是设计选择**：刷新或关闭标签页后需重新填写；如需长期无人值守，应自行在服务端环境变量配置并评估密钥管理。
- **PDF 依赖 `reportlab`**：部署时通过 `backend/requirements.txt` 安装。

---

## 10. 常见问题

### 端口被占用

```powershell
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

### 前端 5173 被占用

Vite 会自动切换到 5174；以终端输出为准。

### 填了 Key 还是演示模式 / 测试连接 401

- 确认填的是 DeepSeek 官方 Key，且账户有余额或可用额度；
- 401 表示 Key 无效或额度不足，400 表示请求头没带上 Key；
- 本地兜底 Key 来自 `backend/.env`（Docker 读根目录 `.env`），修改后需重启后端进程。

### QQ 邮件发送失败

- 确认使用 **SMTP 授权码**，不是 QQ 密码；
- 确认 QQ 邮箱网页版已开启 SMTP/IMAP；
- 检查网络是否允许访问 `smtp.qq.com:465` / `imap.qq.com:993`。

### 官网或公开页抓不到职位或邮箱

- 换职位列表页/具体职位页，而不是网站首页；
- 部分页面是 JS 渲染，爬虫只能拿到静态 HTML；
- 可在投递中心手动填写招聘邮箱，或改用粘贴 JD 文本导入。

### 本机助手一直等待 / 不进任务

- 确认网页「本机助手」页有在线设备，且配对码未过期（10 分钟）；
- 确认脚本 `--server` 指向的地址与网页一致，设备 token 未被吊销；
- 同会话同平台同岗位在待处理/执行中/等待人工/已成功时会幂等去重；已取消或失败的可重新创建（复用原记录）；

---

## 11. 仓库

<https://github.com/Lav1ndeGuzZ/NLCRA_Natural-Language-Conversational-Resume---Application>

当前代码为单用户、无登录的可部署工具；`docs/` 与 `research/` 仅保留在本地，不进入仓库。
