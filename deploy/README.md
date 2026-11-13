# EELab 部署编排（issue #18 · P0 收口）

一键拉起开发环境：MySQL 8.4、Redis 7、SeaweedFS 对象存储、一次性迁移任务、FastAPI、Celery Worker、Nginx 网关。
本批次交付编排、环境分离、备份恢复与规模基线；镜像仓库与签名、真实部署环境的密钥注入方式随首个可发布环境定稿。

## 快速开始

```bash
cd deploy
cp .env.example .env        # 改口令；.env 不入库
docker compose up -d        # 首次会拉镜像并构建后端镜像
docker compose ps           # api/nginx/storage 应为 healthy
```

| 入口 | 地址 |
|---|---|
| 网关（Nginx） | <http://127.0.0.1:8080> |
| API 直连 | <http://127.0.0.1:8000/api/v1/meta> |
| 探针 | <http://127.0.0.1:8080/healthz>、<http://127.0.0.1:8080/readyz> |
| 交互式文档 | <http://127.0.0.1:8080/docs> |
| S3 网关（宿主机） | <http://127.0.0.1:8333>，容器内为 `http://storage:8333` |

宿主机已跑着 MySQL 时（3306 被占），把 `deploy/.env` 的 `MYSQL_PORT` 改成 3307 即可，容器内部端口不受影响。

## 两种开发方式

- **全容器**：`docker compose up -d`，改 `backend/app` 下的代码由 `--reload` 与源码挂载即时生效。
- **只跑依赖**：`docker compose up -d mysql redis storage`，本机 `cd backend && uv run uvicorn app.main:app --reload`。
  此时 `backend/.env` 的 `DATABASE_URL` 指向 `127.0.0.1:${MYSQL_PORT}`，凭据与 `deploy/.env` 保持一致即可。

## 常用命令

| 目的 | 命令 |
|---|---|
| 查看某个服务的解析结果 | `docker compose config api` |
| 迁移（改动模型后重放） | `docker compose run --rm migrate alembic upgrade head` |
| 生成迁移（#5 起） | `docker compose run --rm migrate alembic revision --autogenerate -m "..."` |
| 看 API / Worker 日志 | `docker compose logs -f api` / `docker compose logs -f worker` |
| 进 MySQL | `docker compose exec mysql mysql -u eelab -p eelab` |
| 停掉但保留数据 | `docker compose down` |
| 彻底重置（删卷） | `docker compose down -v` |
| 存储自检（签名往返 + 匿名拒绝） | `python3 scripts/s3_check.py` |
| 备份 / 恢复 | `sh scripts/backup.sh`、`sh scripts/restore.sh backups/<UTC 戳>` |
| 规模基线 | `python3 scripts/loadtest.py --mode api --concurrency 32 --duration 10` |

## 环境分离

| 层 | 文件 | 内容 |
|---|---|---|
| 变量 | `.env.example` → `.env` | 基础设施凭据 + 应用配置键；键名必须与 `app/core/config.py` 的 `Settings` 字段一致 |
| 开发 | `docker-compose.yml` | 源码挂载 + `--reload`，依赖端口只绑 `127.0.0.1` |
| 生产 | `docker-compose.prod.yml` | 不挂载源码、4 worker、依赖端口不发布、`APP_ENV=prod` + `LOG_JSON=true` |

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

生产层只描述差异，密钥仍来自部署环境的 `deploy/.env`（不入库）。切生产前必须改 `CORS_ORIGINS`（通配值会被 `Settings` 校验器直接拒绝）与 `GIT_SHA`；`APP_ENV=prod` 会自动关闭 `/docs` 与 `/openapi.json`。

## 对象存储

spec §四 原写 MinIO，但社区版已停止公开分发（`docker.io/minio/minio:*` 与 `minio/mc` 返回 object not found，`dl.min.io` 二进制 410 Gone，`bitnami/minio` 已于 2025-09-19 冻结且当前环境不可拉取）。经选型确认改用 **SeaweedFS 4.53** 的 S3 网关，变更记录见 `docs/project-spec.md` §四。

- 单个 `weed server` 容器同时跑 master/volume/filer/S3，对外只暴露 8333（S3）。`-master.defaultReplication=000` 即单机无副本，副本策略归真实部署环境定稿。
- 凭据不落仓库：容器启动时由 `.env` 渲染出 `/data/s3.json`（`umask 077`）。weed 4.x 用 protojson 解析该文件，`credentials` 必须是数组、未知字段会让进程启动即退出，`backend/tests/test_deploy_compose.py` 按此钉住结构。
- `-s3.autoCreateBucket` 默认为 true，桶在首次写入时出现；`S3_BUCKET` 只作声明，`.env` 缺失即拒绝启动。空卷上列举会返回 `NoSuchBucket`(404)，`scripts/s3_check.py` 检测到就显式建桶，因此自检与部署都是幂等的。
- 未签名请求返回 `AccessDenied`(403)，健康检查正利用这点：只有端口不通才算失败。

#8 依赖的契约要点（均已在实机验证，签名实现见 `backend/app/core/storage.py`，同一结论由 `backend/tests/test_file_storage.py` 的手算向量钉住）：

| 能力 | 结论 |
|---|---|
| CreateBucket / PutObject / GetObject / ListObjectsV2 / DeleteObject | 通过；20 MiB 分片上传（8 MiB 分片）落盘后 sha256 一致，ETag 形如 `-N` |
| HEAD Object | 通过，`Content-Length` 与 `Content-Type` 可信——#8 的 `complete` 以它为准核对客户端声明的大小，不信任请求体 |
| 预签名 GET | 通过；`response-content-disposition` 可覆盖，因此"下载存成什么名"由后端签名决定，浏览器地址栏里的键名不泄露原始文件名 |
| 预签名 PUT | **参与签名的 `Content-Type` 必须与请求头逐字一致**：两边都不发可通过，只签不发或只发不签均为 `SignatureDoesNotMatch`。浏览器直传按「签什么就发什么」固定，计划响应里的 `headers` 照原样发出 |
| 预签名 POST（表单直传） | 通过，返回 204。#8 没用它：表单直传要额外的 policy 签名与过期字段，而 PUT 已经能覆盖同一个场景 |
| 匿名读写 | 403 拒绝 |
| 跨源（浏览器直传的前提） | preflight 与实际 PUT/GET 响应都回显 `Access-Control-Allow-Origin`，`Access-Control-Allow-Methods` 含 PUT——无需为网关另配 CORS，也不需要把直传绕回后端 |
| 签名与 host | **host 参与签名**（SigV4 的 `SignedHeaders` 含 `host`）。所以容器内地址与浏览器地址是两个键：`S3_ENDPOINT` 给 API 读写对象，`S3_PUBLIC_ENDPOINT` 只用来生成签名地址。填错的症状是"后端自检全绿、浏览器一律 403"，排查时先看地址里的 host 与 `S3_PUBLIC_ENDPOINT` 是否一致 |

本地开发用 compose 默认值就能跑通直传：`S3_PUBLIC_ENDPOINT` 默认 `http://127.0.0.1:8333`（8333 已发布到宿主机），
网关会回显请求的 `Origin`（实测 preflight 与签名 PUT/GET 响应都带 `Access-Control-Allow-Origin`，允许方法含 PUT），
所以浏览器可以直接把字节 PUT 进来。让直传失效的写法是把公网端点填成浏览器够不着的地址（例如 `http://storage:8333`，
容器内解析、宿主机不解析）——症状是"后端自检全绿，浏览器 PUT 一律打不开"；`S3_PUBLIC_ENDPOINT` 留空时
`Settings.s3_browser_endpoint` 回落到 `S3_ENDPOINT`，在容器里跑就正好踩这个坑，此时只有代理上传可用。
体积口径的两根旋钮在 `.env.example`：`S3_PROXY_MAX_BYTES`（超过即改判直传，默认 5 MiB）与 `S3_MAX_UPLOAD_BYTES`（单文件硬上限，默认 200 MiB，超限 `413`）。
HTTPS 与域名反代到网关属于首个可发布环境的事，届时 `S3_PUBLIC_ENDPOINT` 换成对外域名即可，签名逻辑不变。

## 备份与恢复

`scripts/backup.sh` 备份业务状态，产物写入 `deploy/backups/<UTC 戳>/`（不入库）：

| 文件 | 内容 |
|---|---|
| `mysql.sql.gz` | `mysqldump --single-transaction --routines --triggers --events`，口令只在容器内展开 |
| `seaweed-data.tar.gz` | 存储卷 `/data` 快照（卷文件 + filer 元数据 + master 元数据） |
| `mysql-tables.txt` / `manifest.txt` / `SHA256SUMS` | 表与行数、git 修订、恢复命令、校验和 |

Redis（缓存、Celery broker/result）与表结构不入备份：前者靠重放恢复，后者靠 `alembic upgrade head` 恢复。

```bash
sh deploy/scripts/backup.sh
sh deploy/scripts/restore.sh deploy/backups/<UTC 戳>
python3 deploy/scripts/s3_check.py --action verify
```

可恢复性已按完整链路演练（开发机，MySQL 8.4 + SeaweedFS 4.53）：写入 3 行业务数据（含中文）与一个确定性对象 → 备份 → `DROP TABLE` 并删除对象 → 恢复 → 行数与中文内容一致、对象 sha256 一致、`/healthz` 与 `/api/v1/meta` 经网关恢复 200。恢复在两种目标上都验过：覆盖已有卷，以及 `down -v` 之后的空卷。

## 规模基线

`scripts/loadtest.py` 只用标准库（内含 SigV4 实现），固定方法与口径；下列数字是**这台开发机 + 当前占位端点**的基线，不是 #9/#16 业务端点的容量结论。

| 模式 | 路径 | 并发 | 配置 | RPS | p50 | p95 |
|---|---|---|---|---|---|---|
| static | `nginx → web/index.html` | 32 | dev | 1961 | 12.5ms | 39.4ms |
| api | `nginx → /api/v1/meta` | 32 | dev（`--reload` 单进程） | 855 | 28.4ms | 66.7ms |
| api | `nginx → /api/v1/meta` | 32 | prod（4 worker） | 994 | 25.3ms | 72.9ms |
| api | `nginx → /api/v1/meta` | 128 | prod | 923（已饱和） | 118.7ms | 289.9ms |
| api | `nginx → /readyz`（含 MySQL 探活） | 32 | prod | 705 | 32.2ms | 94.5ms |
| storage | S3 PUT+GET 1 MiB 往返 | 8 | — | 27 对/秒（≈27 MiB/s） | 271.7ms | 494.9ms |
| storage | S3 PUT+GET 1 MiB 往返 | 16 | — | 18 对/秒 | 793.7ms | 1900.2ms |

读数含义：HTTP 链路（中间件 + 响应信封）在 1000 RPS 附近饱和，加一次 MySQL 探活降到 ~700；对象存储受开发机磁盘与 virtioFS 限制，1 MiB 往返在并发 8 之后不再增长。业务端点落地后用同一脚本重跑，才谈「几百~两千用户」的验收。

#8 的「大文件与并发上传稳定」按同一台机器实测（脚本走 `app/core/storage.py` 的真签名代码，8 路 × 10 MiB 预签名 PUT 全部成功，
每路 PUT 后再 HEAD 核对大小、GET 回读比对 sha256；单流 200 MiB——即 `S3_MAX_UPLOAD_BYTES` 默认上限——PUT 2.45s，
8 路并发含回读总耗时 1.92s，约 41 MiB/s）。两点必须记下来：这一轮跑在页缓存已热的字节上，冷卷时同一批要按上面 1 MiB 往返那组数字保守看；
代理上传没有这种吞吐——字节进 API 进程，`S3_PROXY_MAX_BYTES` 因此定在 5 MiB，超过就改判直传。

## 编排约定

- `migrate` 是一次性任务，`api`/`worker` 以 `service_completed_successfully` 等它，因此 `up` 之后库结构总是跟镜像一致。
- 容器内的 `DATABASE_URL`/`REDIS_URL`/`CELERY_*` 由 compose 按服务名注入，`.env` 里不写主机地址，避免本机与容器两种值互相污染。`S3_ENDPOINT` 同理（容器内服务名），面向浏览器的地址另有 `S3_PUBLIC_ENDPOINT`（见「对象存储」一节）。队列吞吐与判死口径的重试/限速/`SSE_*` 键、上传与预签名的一切 `S3_*` 键在 `.env.example` 里可调，与主机地址无关。
- `worker` 的命令写死 `-Q default,review -O fair`（#10 的两条队列）：漏掉 `review` 时行级任务会一直排队，缺 `-O fair` 时每任务限速不生效。开发层与生产覆盖层共用这条命令，`backend/tests/test_task_queue.py` 会读回 compose 比对队列常量。
- 数据放命名卷，不用 `./data` 绑定挂载，重置只走 `down -v`。
- `nginx.conf` 里 `/api`、`/docs`、探针反代到 `api:8000`；前端静态目录 `web/` 目前是占位页，#19 落地后替换。
  SSE 有专用 location（`proxy_buffering off` + 120s 读超时，#10）：实测同一响应走通用 location 时两帧会被攒到
  结束才下发，进度页会卡住不动。`client_max_body_size 100m` 只作用于进 API 的请求：#8 的代理上传上限是 5 MiB，
  远在这条线以内，直传的字节根本不过这个 server（它打的是 `S3_PUBLIC_ENDPOINT`）。
- 漂移由 `backend/tests/test_deploy_compose.py` 拦住：编排注入的键必须是 `Settings` 字段或基础设施白名单，口令不得写成字面量，存储身份配置结构不得偏离 weed 4.x 的 schema，生产层差异不得被删。

## 已知边界

- **未含前端服务**：#19 之前没有可构建的前端产物，`web/` 是占位页。
- **单机无副本**：`-master.defaultReplication=000`，卷数据与 filer 元数据各只有一份；副本策略与跨节点部署归真实部署环境定稿。
- **存储备份是热拷贝**：`seaweed-data.tar.gz` 取的是运行中 `/data` 的快照，恢复后以 sha256 校验对象内容为准；需要应用级一致时先 `docker compose stop storage` 再备份。
- **镜像仓库、签名与密钥注入**：CI 只做构建与配置校验，产物推仓与部署环境的密钥来源随首个可发布环境定稿。
