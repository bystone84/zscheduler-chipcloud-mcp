# 芯片云 MCP Server（`chipcloud-mcp`）管理员手册

> 适用版本：`v1.0.0`  
> 适用对象：HPC 平台管理员、SRE / 运维工程师、安全工程师、DevOps 工程师

---

## 1. 系统概述与架构

`chipcloud-mcp` 是面向 **芯片云（ChipCloud / zscheduler）** 的生产级 Model Context Protocol（MCP）服务端，将芯片云 10 个核心 REST API 以及 2 个 AIOps 复合诊断能力封装为标准 MCP Tools、Resources 和 Prompts，使 AI 客户端与智能体能够以**只读、受控、可审计**的方式查询集群、作业、队列与节点状态。

### 1.1 系统架构

```mermaid
flowchart LR
    subgraph Clients["AI 客户端 / 智能体"]
        C1["Cursor / Claude Desktop<br/>(本地 stdio)"]
        C2["企业 AI 平台 / 远端 IDE<br/>(Streamable HTTP + Bearer)"]
    end

    subgraph Ingress["边缘代理 / 负载均衡 (可选)"]
        NGX["Nginx / K8s Ingress<br/>TLS 终结 + 限流"]
    end

    subgraph MCP["chipcloud-mcp 服务集群"]
        SRV["MCPServer (Python 3.12)<br/>/mcp | /healthz | /readyz<br/>TokenManager (Single-Flight AES Login)<br/>ChipCloudClient (连接池 + 重试 + 401刷新)"]
    end

    subgraph ChipCloud["芯片云上游服务"]
        S1["Admin / Cluster / Job<br/>:18083"]
        S2["Monitor Service<br/>:18090"]
        S3["Configure Service<br/>:18082"]
    end

    C1 -- "stdin / stdout (JSON-RPC)" --> SRV
    C2 -- "HTTPS + Authorization: Bearer" --> NGX
    NGX -- "HTTP /mcp" --> SRV
    SRV -- "Bearer Token (HTTPS/HTTP)" --> S1
    SRV -- "Bearer Token (HTTPS/HTTP)" --> S2
    SRV -- "Bearer Token (HTTPS/HTTP)" --> S3
```

### 1.2 设计安全边界

- **纯只读能力**：全部 12 个 MCP 工具均仅执行查询操作，并声明 `ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)`，不会提交、终止、挂起作业，也不会修改队列或节点配置。
- **凭证零泄露**：明文密码与 Bearer Token 均使用 Pydantic `SecretStr` 承载；所有日志强制写入 `stderr` 并经过正则与键名双重脱敏，绝不输出密码、Token 或 `Authorization` 头。
- **高可用保护**：
  - 登录接口通过单飞锁（`asyncio.Lock`）防止并发启动或 Token 过期瞬间产生登录风暴。
  - 复合诊断工具 `diagnose_pending_jobs` 限制单次采样上限（`<= 25`）并采用 `asyncio.Semaphore(5)` 控制上游并发度。
  - 复合诊断工具 `get_cluster_health_summary` 支持子服务部分降级（单端口异常时仍返回其余健康维度并在 `warnings` 中标注）。

---

## 2. 环境要求与网络规划

### 2.1 运行环境要求

| 部署方式 | 最低要求 | 推荐配置 |
| --- | --- | --- |
| 本地 / 物理机（`uv`） | Linux / macOS，Python `>= 3.12`，`uv >= 0.5` | Ubuntu 22.04/24.04，Python 3.12，1 vCPU / 512MB RAM |
| 容器（Docker / K8s） | Docker `>= 24` 或 Kubernetes `>= 1.26` | 每副本 `250m~500m CPU`、`256Mi~512Mi RAM`，多副本水平扩展 |

### 2.2 网络与防火墙矩阵

| 方向 | 源 | 目标 | 默认端口 | 协议 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 入站（HTTP 模式） | AI 客户端 / Ingress | `chipcloud-mcp` | `8000` | HTTP / HTTPS | `/mcp`（MCP 流量）、`/healthz`、`/readyz` |
| 出站 | `chipcloud-mcp` | 芯片云 Admin 服务 | `18083` | HTTP / HTTPS | 登录、集群列表、活动/历史作业 |
| 出站 | `chipcloud-mcp` | 芯片云 Monitor 服务 | `18090` | HTTP / HTTPS | 队列名、队列资源、节点资源 |
| 出站 | `chipcloud-mcp` | 芯片云 Configure 服务 | `18082` | HTTP / HTTPS | 队列调度配置 |

> [!TIP]
> 若芯片云三套服务已统一收敛至企业 API 网关或 Nginx 反向代理，管理员可通过 `CHIPCLOUD_ADMIN_BASE_URL`、`CHIPCLOUD_MONITOR_BASE_URL`、`CHIPCLOUD_CONFIGURE_BASE_URL` 分别指定完整前缀，无需放通 18083/18090/18082 直连端口。

---

## 3. 安装与部署指南

### 3.1 方式一：Linux 服务器 + `uv` + `systemd` 部署

1. **安装代码与依赖**
   ```bash
   cd /opt/chipcloud-mcp
   uv sync --frozen --no-dev
   cp .env.example .env
   chmod 600 .env
   ```
2. **编辑 `.env`**（见第 4 节配置参考），务必设置 `CHIPCLOUD_HOST`、认证凭据及 `MCP_SERVER_AUTH_TOKEN`。
3. **创建专用系统用户与 `systemd` 服务**（`/etc/systemd/system/chipcloud-mcp.service`）：
   ```ini
   [Unit]
   Description=ChipCloud MCP Server (Streamable HTTP)
   After=network-online.target
   Wants=network-online.target

   [Service]
   Type=simple
   User=chipcloud
   Group=chipcloud
   WorkingDirectory=/opt/chipcloud-mcp
   EnvironmentFile=/opt/chipcloud-mcp/.env
   ExecStart=/opt/chipcloud-mcp/.venv/bin/chipcloud-mcp --transport streamable-http --host 0.0.0.0 --port 8000 --stateless
   Restart=always
   RestartSec=5
   NoNewPrivileges=true
   ProtectSystem=strict
   ProtectHome=true
   PrivateTmp=true
   StandardOutput=journal
   StandardError=journal

   [Install]
   WantedBy=multi-user.target
   ```
4. **启动并验证**：
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now chipcloud-mcp
   sudo systemctl status chipcloud-mcp
   curl -s http://127.0.0.1:8000/healthz
   curl -s http://127.0.0.1:8000/readyz
   ```

---

### 3.2 方式二：Docker / Docker Compose 生产部署

项目内置多阶段非 root `Dockerfile`（运行用户 UID `10001`）和加固版 `docker-compose.yml`（启用了 `read_only: true`、`cap_drop: [ALL]`、`no-new-privileges:true` 及内置健康检查）。

```bash
cd /path/to/chipcloud-mcp
cp .env.example .env
chmod 600 .env
# 编辑 .env，重点填写 CHIPCLOUD_* 与 MCP_SERVER_AUTH_TOKEN

docker compose up -d --build
docker compose ps
docker compose logs -f chipcloud-mcp
```

---

### 3.3 方式三：Kubernetes 生产部署

生产环境在多副本场景下**必须启用无状态模式**（`MCP_STATELESS_HTTP=true`，默认已开启），以便任意副本均可直接处理 MCP 请求而无需会话粘性（Sticky Session）。

#### 1) 创建 Secret（敏感凭证）与 ConfigMap（非敏感配置）

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: chipcloud-mcp-secret
  namespace: aiops
type: Opaque
stringData:
  CHIPCLOUD_ACCOUNT: "mcp_readonly"
  CHIPCLOUD_PASSWORD: "REPLACE_WITH_REAL_PASSWORD"
  MCP_SERVER_AUTH_TOKEN: "REPLACE_WITH_32BYTE_RANDOM_HEX"
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: chipcloud-mcp-config
  namespace: aiops
data:
  CHIPCLOUD_HOST: "10.0.66.88"
  CHIPCLOUD_SCHEME: "http"
  CHIPCLOUD_LOGIN_TYPE: "LOCAL"
  MCP_TRANSPORT: "streamable-http"
  MCP_HOST: "0.0.0.0"
  MCP_PORT: "8000"
  MCP_PATH: "/mcp"
  MCP_STATELESS_HTTP: "true"
  CHIPCLOUD_LOG_LEVEL: "INFO"
  CHIPCLOUD_LOG_FORMAT: "json"
```

#### 2) Deployment 与 Service

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: chipcloud-mcp
  namespace: aiops
spec:
  replicas: 2
  selector:
    matchLabels:
      app: chipcloud-mcp
  template:
    metadata:
      labels:
        app: chipcloud-mcp
    spec:
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        runAsGroup: 10001
      containers:
        - name: chipcloud-mcp
          image: registry.internal.example.com/aiops/chipcloud-mcp:1.0.0
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: 8000
          envFrom:
            - configMapRef:
                name: chipcloud-mcp-config
            - secretRef:
                name: chipcloud-mcp-secret
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          resources:
            requests:
              cpu: "200m"
              memory: "256Mi"
            limits:
              cpu: "1000m"
              memory: "512Mi"
          livenessProbe:
            httpGet:
              path: /healthz
              port: http
            initialDelaySeconds: 5
            periodSeconds: 15
            timeoutSeconds: 3
          readinessProbe:
            httpGet:
              path: /readyz
              port: http
            initialDelaySeconds: 5
            periodSeconds: 20
            timeoutSeconds: 5
---
apiVersion: v1
kind: Service
metadata:
  name: chipcloud-mcp
  namespace: aiops
spec:
  selector:
    app: chipcloud-mcp
  ports:
    - name: http
      port: 80
      targetPort: http
```

#### 3) Nginx / Ingress 反向代理关键配置

当使用 Streamable HTTP（含 SSE 响应流）经过 Nginx 代理时，务必关闭代理缓冲并适当延长读取超时：

```nginx
location /mcp {
    proxy_pass http://chipcloud-mcp.aiops.svc.cluster.local:80/mcp;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Connection "";

    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    proxy_read_timeout 300s;
    proxy_send_timeout 60s;
}
```

---

### 3.4 方式四：纯离线 / 空气隔离内网部署（无公网环境）

当研发团队在内网离线模式下使用 **Claude Code、OpenCode、DeepSeek Harness (`dsh`)** 配合**内网大模型 API** 时，**强烈建议优先采用「内网中心化 Streamable HTTP 服务」架构**：管理员只需在一台内网服务器或 K8s 集群上离线部署一次 `chipcloud-mcp`，所有工程师的 CLI Agent 直接通过内网 URL + Bearer Token 接入，彻底免去每台 EDA 工作站/登录节点分发 Python 环境与芯片云账号密码的运维成本。

#### 方案 A：离线 Python Wheelhouse 安装（物理机 / 登录节点 / EDA 工作站）

1. **在有外网（或可访问内网 PyPI 镜像）的构建机上打包离线依赖**：
   ```bash
   cd /path/to/chipcloud-mcp
   # 可选：指定内网 PyPI 镜像
   # export PIP_INDEX_URL=https://pypi.internal.corp/simple
   ./scripts/build_offline_wheelhouse.sh ./offline-wheels
   tar -czf chipcloud-mcp-offline-bundle.tar.gz chipcloud-mcp offline-wheels
   ```
2. **通过安全摆渡导入内网后，零联网安装**：
   ```bash
   tar -xzf chipcloud-mcp-offline-bundle.tar.gz
   cd chipcloud-mcp
   ./scripts/install_offline.sh ./offline-wheels /opt/chipcloud-mcp/.venv
   ```
3. **验证离线直调二进制**（永远不会触发 PyPI 联网检查）：
   ```bash
   /opt/chipcloud-mcp/.venv/bin/chipcloud-mcp --version
   ```
   - 若作为中心化 HTTP 服务运行：按 3.1 节配置 `systemd` 指向 `/opt/chipcloud-mcp/.venv/bin/chipcloud-mcp`。
   - 若部署在共享 NFS（如 `/Tool/opt/chipcloud-mcp/.venv`）供登录节点 `stdio` 模式直接调用：所有用户只需在各自 Agent 配置中指向该绝对路径并配合 `--env-file ~/.config/chipcloud-mcp/chipcloud.env` 即可。

#### 方案 B：纯离线 Docker 镜像构建与导入

- **方式 1（内网有 Harbor 镜像仓库 + 离线 `offline-wheels/`）**：
  ```bash
  docker build -f Dockerfile.offline \
    --build-arg BASE_IMAGE=harbor.internal.corp/library/python:3.12-slim-bookworm \
    -t harbor.internal.corp/aiops/chipcloud-mcp:1.0.0 .
  ```
- **方式 2（内网有 Harbor + 内网 PyPI 镜像）**：
  ```bash
  docker build -f Dockerfile \
    --build-arg UV_IMAGE=harbor.internal.corp/astral-sh/uv:python3.12-bookworm-slim \
    --build-arg BASE_IMAGE=harbor.internal.corp/library/python:3.12-slim-bookworm \
    --build-arg UV_DEFAULT_INDEX=https://pypi.internal.corp/simple \
    -t harbor.internal.corp/aiops/chipcloud-mcp:1.0.0 .
  ```
- **方式 3（构建机导出镜像包，内网直接 `docker load`）**：
  ```bash
  # 构建机
  docker build -t chipcloud-mcp:1.0.0 .
  docker save chipcloud-mcp:1.0.0 | gzip > chipcloud-mcp-1.0.0-image.tar.gz
  # 内网目标机
  docker load < chipcloud-mcp-1.0.0-image.tar.gz
  ```

---

## 4. 完整配置参考

配置加载优先级：**命令行参数（CLI Flags） > 进程环境变量 > `.env` 文件 > 默认值**。所有配置在启动时通过 Pydantic 强校验，若缺失必填项或格式非法，进程会输出明确错误到 `stderr` 并以退出码 `2` 快速失败（Fail-Fast）。

### 4.1 上游芯片云连接配置

| 环境变量 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `CHIPCLOUD_HOST` | string | `None` | 芯片云 IP 或域名（若未全部配置下方三个 Base URL 则必填） |
| `CHIPCLOUD_SCHEME` | `http` \| `https` | `http` | 与 `CHIPCLOUD_HOST` 组合使用的协议 |
| `CHIPCLOUD_ADMIN_PORT` | int (`1-65535`) | `18083` | 登录、集群与作业服务端口 |
| `CHIPCLOUD_MONITOR_PORT` | int (`1-65535`) | `18090` | 监控服务端口（队列名、队列资源、节点资源） |
| `CHIPCLOUD_CONFIGURE_PORT` | int (`1-65535`) | `18082` | 配置服务端口（队列调度配置） |
| `CHIPCLOUD_ADMIN_BASE_URL` | string | `None` | 显式覆盖 Admin 服务基础 URL（如 `https://gw.corp/admin`） |
| `CHIPCLOUD_MONITOR_BASE_URL` | string | `None` | 显式覆盖 Monitor 服务基础 URL |
| `CHIPCLOUD_CONFIGURE_BASE_URL` | string | `None` | 显式覆盖 Configure 服务基础 URL |
| `CHIPCLOUD_DEFAULT_CLUSTER_ID` | string | `None` | 可选：默认集群 ID；配置后用户省略 `cluster_id` 时自动使用 |

### 4.2 上游认证与 AES 加密配置

至少需配置「账号 + 密码（明文或预加密）」或「静态 Token」之一。

| 环境变量 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `CHIPCLOUD_ACCOUNT` | string | `None` | 芯片云登录账号 |
| `CHIPCLOUD_PASSWORD` | secret | `None` | 明文密码，运行时自动按 AES-CBC 加密后调用登录接口 |
| `CHIPCLOUD_PASSWORD_ENCRYPTED` | secret | `None` | 预加密的 Base64 密文（与明文密码二选一，优先使用） |
| `CHIPCLOUD_LOGIN_TYPE` | `LOCAL`\|`AD`\|`LDAP`\|`NIS` | `LOCAL` | 登录认证源类型 |
| `CHIPCLOUD_TOKEN` | secret | `None` | 静态预签发 Bearer Token（仅当不提供账号密码时启用；不支持自动刷新） |
| `CHIPCLOUD_AES_KEY` | secret | `1234UNICLOUDCDEF` | AES 密钥（必须为 16/24/32 字节 UTF-8） |
| `CHIPCLOUD_AES_IV` | secret | `1234UNICLOUDCDEF` | AES-CBC 初始向量（必须为 16 字节 UTF-8） |
| `CHIPCLOUD_TOKEN_REFRESH_SKEW_SECONDS` | int (`0-3600`) | `60` | 距过期前提前主动刷新的秒数 |
| `CHIPCLOUD_TOKEN_MAX_TTL_SECONDS` | int (`30-2592000`) | `3600` | 本地缓存 Token 的最大生命周期上限（秒） |

### 4.3 HTTP 客户端、TLS 与弹性重试配置

| 环境变量 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `CHIPCLOUD_CONNECT_TIMEOUT` | float (秒) | `5.0` | TCP/TLS 建连超时 |
| `CHIPCLOUD_READ_TIMEOUT` | float (秒) | `30.0` | 响应读取超时（大集群节点/历史作业查询可适当调大） |
| `CHIPCLOUD_WRITE_TIMEOUT` | float (秒) | `10.0` | 请求写入超时 |
| `CHIPCLOUD_POOL_TIMEOUT` | float (秒) | `5.0` | 连接池等待超时 |
| `CHIPCLOUD_MAX_RETRIES` | int (`0-10`) | `3` | 瞬态错误（超时/断连/`429`/`502`/`503`/`504`）最大重试次数 |
| `CHIPCLOUD_RETRY_BACKOFF_BASE` | float (秒) | `0.5` | 指数退避基数（含 `[0.5x, 1.0x]` 随机抖动，单次封顶 15s） |
| `CHIPCLOUD_MAX_CONNECTIONS` | int (`1-1000`) | `100` | `httpx` 最大并发连接数 |
| `CHIPCLOUD_MAX_KEEPALIVE_CONNECTIONS` | int (`1-500`) | `20` | `httpx` Keep-Alive 复用连接数 |
| `CHIPCLOUD_VERIFY_SSL` | bool | `true` | 是否校验上游 HTTPS 证书（生产强烈建议 `true`） |
| `CHIPCLOUD_CA_BUNDLE` | string | `None` | 自定义企业私有 CA 证书路径（如 `/etc/ssl/certs/corp-ca.pem`） |
| `CHIPCLOUD_TRUST_ENV_PROXY` | bool | `false` | 是否继承系统 `HTTP_PROXY`/`HTTPS_PROXY`；默认 `false` 防止内网芯片云流量被系统代理劫持 |

### 4.4 MCP 传输、安全与日志配置

| 环境变量 | CLI 参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `CHIPCLOUD_ENV_FILE` | `--env-file` | `.env` | 指定加载的凭证/配置文件路径（强烈建议在 `dsh`/OpenCode 等 `stdio` 模式下使用） |
| `MCP_TRANSPORT` | `--transport` | `stdio` | `stdio` 或 `streamable-http` |
| `MCP_HOST` | `--host` | `127.0.0.1` | HTTP 监听地址（容器/远端请设 `0.0.0.0`） |
| `MCP_PORT` | `--port` | `8000` | HTTP 监听端口 |
| `MCP_PATH` | `--path` | `/mcp` | Streamable HTTP 挂载路径 |
| `MCP_STATELESS_HTTP` | `--stateless` / `--no-stateless` | `true` | 无状态模式（K8s 多副本必开） |
| `MCP_JSON_RESPONSE` | `--json-response` / `--no-json-response` | `false` | 强制返回纯 JSON 响应而非 SSE 流 |
| `MCP_SERVER_AUTH_TOKEN` | — | `None` | **生产必设**：保护 `/mcp` 的入站 Bearer Token（不影响 `/healthz`、`/readyz`） |
| `MCP_ENABLE_DNS_REBINDING_PROTECTION` | — | `false` | 是否开启 Host/Origin 头部 DNS Rebinding 防护 |
| `MCP_ALLOWED_HOSTS` | — | `""` | 逗号分隔的允许 Host 列表（开启防护时必填） |
| `MCP_ALLOWED_ORIGINS` | — | `""` | 逗号分隔的允许 Origin 列表 |
| `MCP_CORS_ORIGINS` | — | `""` | 逗号分隔的允许 CORS 源（浏览器直连场景使用） |
| `CHIPCLOUD_LOG_LEVEL` | `--log-level` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` |
| `CHIPCLOUD_LOG_FORMAT` | `--log-format` | `json` | `json`（推荐生产）或 `text`（本地调试） |

---

## 5. 安全加固与凭证管理

### 5.1 生成高强度入站鉴权 Token

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

将输出值配置到 `MCP_SERVER_AUTH_TOKEN`，并通过安全渠道分发给授权用户或 AI 平台网关。客户端访问 `/mcp` 时必须在请求头携带 `Authorization: Bearer <token>`；校验采用常时间比对（`hmac.compare_digest`）防止时序侧信道攻击。

### 5.2 生成预加密芯片云密码（避免明文落盘）

如果安全规范不允许在 Secret/环境变量中存储明文密码，可先离线生成 AES-CBC 密文并配置至 `CHIPCLOUD_PASSWORD_ENCRYPTED`（同时删除 `CHIPCLOUD_PASSWORD`）：

```bash
uv run python -c "
import getpass
from chipcloud_mcp.crypto import encrypt_password
pw = getpass.getpass('ChipCloud Password: ')
print(encrypt_password(pw))
"
```

### 5.3 账号最小权限与轮换策略

- **专用只读账号**：建议在芯片云平台中专门创建 `mcp_readonly` 账号，仅授予集群、作业、队列与节点监控查询权限。
- **零停机轮换**：
  - 轮换芯片云账号密码时，在芯片云更新密码后更新 K8s Secret 并执行 `kubectl rollout restart deployment/chipcloud-mcp`；若上游旧 Token 提前失效，运行中的实例遇到 HTTP `401` 也会自动触发重登。
  - 若需验证新凭证是否立即生效，可直接调用 `/readyz` 或由授权客户端调用 `check_auth_status(force_refresh=true)`。

---

## 6. 监控、探针与日志运维

### 6.1 健康检查端点

| 端点 | 用途 | 鉴权 | 成功响应 | 异常响应 |
| --- | --- | --- | --- | --- |
| `GET /healthz` | 存活探针（Liveness） | 免鉴权 | `200 {"status": "ok", "service": "chipcloud-mcp", "version": "1.0.0"}` | 进程无响应 |
| `GET /readyz` | 就绪探针（Readiness） | 免鉴权 | `200 {"status": "ready", ..., "upstream_auth": {"authenticated": true, "has_license": 1}}` | `503 {"status": "not_ready", "error": "CHIPCLOUD_AUTH_ERROR", ...}` |

> [!NOTE]
> `/readyz` 默认复用本地缓存的有效 Token，不会在每次 K8s 探针探测时重复调用芯片云登录接口；仅当缓存为空或即将过期时才向上游发起登录，对上游零压力。

### 6.2 结构化 JSON 日志样例

所有日志统一输出到 `stderr`，可直接由 Fluent Bit / Filebeat / Promtail 采集：

```json
{"ts": "2026-12-05T02:47:22.028257+00:00", "level": "INFO", "logger": "chipcloud_mcp.client", "message": "ChipCloud API request completed", "request_id": "a1b2c3d4e5f6", "method": "POST", "endpoint": "/monitor-service/node/listNodeResource", "status_code": 200, "duration_ms": 42.3}
```

推荐监控告警规则：
- **认证告警**：`logger="chipcloud_mcp.auth"` 或 `error_code="CHIPCLOUD_AUTH_ERROR"` 出现持续错误。
- **上游慢查询/故障告警**：`duration_ms > 5000` 或频繁出现 `Transient upstream error; retrying`、`status_code >= 500`。
- **License 告警**：通过定期检查 `check_auth_status` 返回的 `has_license`（应为 `1`）与 `remain_num` 预警 License 节点余量不足。

---

## 7. 故障排查手册（Runbook）

| 现象 / 错误 | 可能原因 | 排查与修复步骤 |
| --- | --- | --- |
| 启动立即退出，退出码 `2` | 缺少 `CHIPCLOUD_HOST` 或认证环境变量，或 AES Key/IV 长度不对 | 查看 `stderr` 中的 `Configuration error`，核对 `.env` 或 K8s ConfigMap/Secret |
| `/readyz` 返回 `503` / `CHIPCLOUD_AUTH_ERROR` | 账号密码错误、`CHIPCLOUD_LOGIN_TYPE` 不匹配（如 AD 错配为 LOCAL）、芯片云定制了非默认 AES Key/IV | 1. 确认登录类型（`LOCAL`/`AD`/`LDAP`/`NIS`）；<br/>2. 与芯片云侧核对 16 字节 `CHIPCLOUD_AES_KEY` 与 `CHIPCLOUD_AES_IV`；<br/>3. 用 `curl` 手动验证 `:18083/v1/admin/inner/login` |
| `CHIPCLOUD_CONNECTION_ERROR`（超时/连不通） | 18083/18090/18082 防火墙未放通、代理路径配置错误或上游负载过高 | 在容器/宿主机测试三端口连通性；若大集群查询缓慢，适当调大 `CHIPCLOUD_READ_TIMEOUT`（如 `60.0`） |
| 仅队列配置失败，其余接口正常 | 端口 `18082`（Configure 服务）不通或服务异常 | 检查 `:18082/configure/queue/queueList` 连通性；注意 `get_cluster_health_summary` 会自动降级并在 `warnings` 提示 |
| 客户端请求 `/mcp` 返回 `401` | 客户端未携带或携错了 `Authorization: Bearer` | 核对客户端配置与服务端 `MCP_SERVER_AUTH_TOKEN` 是否一致 |
| 客户端经 Nginx 连接 `/mcp` 报 504 或响应卡顿 | Nginx 开启了 `proxy_buffering` 或 `proxy_read_timeout` 过短 | 参照 3.3 节关闭 `proxy_buffering` 并设 `proxy_read_timeout 300s` |
| 上游使用企业自签 HTTPS 证书报错 `SSLCertVerificationError` | 系统信任库未包含企业根 CA | 挂载 CA 证书并设置 `CHIPCLOUD_CA_BUNDLE=/path/to/ca.pem`（尽量避免关闭 `CHIPCLOUD_VERIFY_SSL`） |

---

## 8. 变更升级与上线验收清单

### 8.1 上线前自动化质量检查

```bash
cd /path/to/chipcloud-mcp
uv sync --frozen
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src tests
uv run pytest -v
```

### 8.2 部署后端到端联调命令

```bash
# 1. 存活与就绪探针
curl -sf http://127.0.0.1:8000/healthz
curl -sf http://127.0.0.1:8000/readyz

# 2. 验证未鉴权被拒绝（应返回 HTTP 401）
curl -i -X POST http://127.0.0.1:8000/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"ops-check","version":"1.0"}}}'

# 3. 验证携 Token 正常初始化（应返回 HTTP 200 及 serverInfo）
curl -sf -X POST http://127.0.0.1:8000/mcp \
  -H "Authorization: Bearer ${MCP_SERVER_AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"ops-check","version":"1.0"}}}'
```
