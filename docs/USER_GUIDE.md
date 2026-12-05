# 芯片云 MCP Server（`chipcloud-mcp`）用户手册

> 适用版本：`v1.0.0`  
> 适用对象：芯片设计工程师（IC / EDA 用户）、HPC 集群用户、值班运维与研发负责人

---

## 1. 产品简介

借助 `chipcloud-mcp`，你可以直接在 **Cursor、Claude Desktop、VS Code 或企业 AI 助手** 中使用自然语言查询和分析 **芯片云（ChipCloud）** 的计算集群状态，而无需频繁切换 Web 控制台或手工拼接命令行：

- **一键集群巡检**：快速了解整个集群的健康评级、异常/宕机节点、进程故障与高负载告警。
- **秒查作业排队原因**：直接问“我的作业为什么一直在排队？”，自动拉取 `pendReason` 并关联队列限额（`QJOB_LIMIT`、`UJOB_LIMIT` 等）给出定位结论。
- **作业全生命周期追踪**：既可查询当前运行/排队/挂起中的活动作业详情，也可按自然时间范围追溯历史作业的退出码、退出原因与内存/CPU 峰值。
- **智能选队列与资源评估**：实时对比各队列的可用作业槽、CPU/内存利用率与平均排队时长。

> [!IMPORTANT]
> **只读安全保障**：`chipcloud-mcp` 提供的所有 12 个工具均为**只读查询（Read-Only）**，绝不会提交、杀死或修改你的任何作业，也不会更改队列或节点配置，可以放心使用。

---

## 2. 离线内网 Agent 快速接入指南（Claude Code / OpenCode / dsh）

本项目面向**纯内网离线环境 + 内网大模型 API** 做了专门适配：
- **不访问公网**：客户端直连内网 MCP HTTP 服务，或直接调用离线预装好的本地二进制 `/opt/chipcloud-mcp/.venv/bin/chipcloud-mcp`（切勿在无外网环境使用会联网检查依赖的 `npx` / `uvx` 或未加 `--offline` 的 `uv run`）。
- **防代理劫持**：默认忽略系统 `HTTP_PROXY`/`HTTPS_PROXY`（`CHIPCLOUD_TRUST_ENV_PROXY=false`），避免内网 `10.x` 芯片云请求被误导至外部代理。
- **防密钥丢失**：支持 `--env-file` 参数从独立受保护文件加载芯片云凭证，兼容会清洗子进程密钥环境变量的 Agent（如 `dsh`）。

> [!TIP]
> **优先推荐方式**：由管理员在内网统一部署一套 **Streamable HTTP** 服务（如 `http://10.0.66.90:8000/mcp`），工程师本机无需安装 Python 或维护芯片云密码，Claude Code / OpenCode / dsh 均只需填写一个 URL 和 Bearer Token 即可接入。  
> 若需单机离线 `stdio` 模式，请先按管理员提供的路径创建个人配置文件 `~/.config/chipcloud-mcp/chipcloud.env`（`chmod 600`）：
> ```dotenv
> CHIPCLOUD_HOST=10.0.66.88
> CHIPCLOUD_ACCOUNT=你的芯片云账号
> CHIPCLOUD_PASSWORD=你的芯片云密码
> CHIPCLOUD_LOGIN_TYPE=LOCAL
> CHIPCLOUD_LOG_FORMAT=text
> # 可选：设置常用默认集群 ID，对话时无需每次指定
> # CHIPCLOUD_DEFAULT_CLUSTER_ID=46ab5471d7494ebd9cde5dc54ec53f88
> ```

---

### 2.1 Claude Code（离线模式 + 内网模型 API）

#### 内网离线运行常用环境变量（参考）
```bash
export ANTHROPIC_BASE_URL="http://llm-gateway.internal.corp/v1"
export ANTHROPIC_AUTH_TOKEN="<你的内网模型 API Key>"
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
export DISABLE_TELEMETRY=1
```

#### 方式 A：连接内网 Streamable HTTP（推荐）
```bash
# 用户级全局注册（所有项目生效）
claude mcp add --scope user --transport http chipcloud \
  http://10.0.66.90:8000/mcp \
  --header "Authorization: Bearer <管理员分配的 MCP Token>"
```
或在项目根目录放置 `.mcp.json`（参考模板 [claude-code.mcp.json](../examples/clients/claude-code.mcp.json)，支持 `${ENV_VAR}` 变量引用，不把密钥写进 Git）：
```json
{
  "mcpServers": {
    "chipcloud": {
      "type": "http",
      "url": "http://10.0.66.90:8000/mcp",
      "headers": {
        "Authorization": "Bearer ${CHIPCLOUD_MCP_TOKEN}"
      }
    }
  }
}
```

#### 方式 B：本机离线 `stdio` 模式
```bash
claude mcp add --scope user --transport stdio chipcloud -- \
  /opt/chipcloud-mcp/.venv/bin/chipcloud-mcp \
  --transport stdio \
  --env-file "${HOME}/.config/chipcloud-mcp/chipcloud.env"
```

#### 验证命令
```bash
claude mcp list
claude mcp get chipcloud
# 或在 Claude Code 会话内输入 /mcp 查看连接状态
```

---

### 2.2 OpenCode（离线模式 + 内网模型 API）

> [!WARNING]
> 离线环境配置 `opencode.json`（全局路径 `~/.config/opencode/opencode.json` 或项目根目录）时注意三点：
> 1. **删除 `"$schema": "https://opencode.ai/config.json"`**，避免离线环境拉取外网 Schema 报错或卡顿；
> 2. OpenCode 键名是 `mcp`（不是 `mcpServers`），且 **OpenCode 1** 写在 `mcp.<name>`，**OpenCode 2** 写在 `mcp.servers.<name>`（可用 `opencode --version` 确认）；
> 3. 本地 `stdio` 必须写 `"type": "local"`，且 `command` 是完整命令数组，环境变量字段名为 `environment`（而非 `env`）——更推荐直接用 `--env-file` 规避差异。

#### 方式 A：连接内网 Streamable HTTP（推荐）

**OpenCode 2**（模板见 [opencode-v2.json](../examples/clients/opencode-v2.json)）：
```json
{
  "mcp": {
    "servers": {
      "chipcloud": {
        "type": "remote",
        "url": "http://10.0.66.90:8000/mcp",
        "headers": {
          "Authorization": "Bearer <管理员分配的 MCP Token>"
        }
      }
    }
  }
}
```

**OpenCode 1**（模板见 [opencode-v1.json](../examples/clients/opencode-v1.json)）：
```json
{
  "mcp": {
    "chipcloud": {
      "type": "remote",
      "url": "http://10.0.66.90:8000/mcp",
      "headers": {
        "Authorization": "Bearer <管理员分配的 MCP Token>"
      },
      "enabled": true
    }
  }
}
```

#### 方式 B：本机离线 `stdio` 模式（以 OpenCode 2 为例，v1 去掉 `servers` 一层即可）
```json
{
  "mcp": {
    "servers": {
      "chipcloud": {
        "type": "local",
        "command": [
          "/opt/chipcloud-mcp/.venv/bin/chipcloud-mcp",
          "--transport",
          "stdio",
          "--env-file",
          "/home/your_user/.config/chipcloud-mcp/chipcloud.env"
        ]
      }
    }
  }
}
```

#### 验证命令
```bash
opencode mcp list
# 会话内输入 /mcps 查看连接与工具状态
```

---

### 2.3 DeepSeek Harness（`dsh`，离线模式 + 内网模型 API）

DeepSeek Harness（`dsh`）通过官方插件 `@deepseek-ai/dsh-mcp-client` 挂载 MCP Server，每个服务对应 `cordis.yml`（或 patch 文件）中的一条插件记录（完整模板见 [dsh.cordis.yml](../examples/clients/dsh.cordis.yml)）。

#### 方式 A：连接内网 Streamable HTTP（推荐）
```yaml
- id: mcp-chipcloud
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: chipcloud
    transport: streamable-http
    url: http://10.0.66.90:8000/mcp
    headers:
      Authorization: 'Bearer <管理员分配的 MCP Token>'
    # 建议开启按需加载，减少内网模型的上下文 Token 占用
    toolLoading: on-demand
```

#### 方式 B：本机离线 `stdio` 模式
> [!IMPORTANT]
> `dsh-mcp-client` 启动 `stdio` 子进程时会自动清洗父进程中包含 `KEY`/`PASSWORD`/`SECRET`/`TOKEN` 的环境变量。因此**务必使用 `--env-file`** 传入受保护的凭证文件，既安全又不会被清洗。

```yaml
- id: mcp-chipcloud
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: chipcloud
    transport: stdio
    command: /opt/chipcloud-mcp/.venv/bin/chipcloud-mcp
    args:
      - '--transport'
      - 'stdio'
      - '--env-file'
      - '/home/your_user/.config/chipcloud-mcp/chipcloud.env'
    toolLoading: on-demand
```

#### `dsh` 使用说明
- 挂载后工具名格式为 `mcp__chipcloud__<tool_name>`（例如 `mcp__chipcloud__get_cluster_health_summary`）。
- 注意：`dsh-mcp-client` 原生支持全部 12 个 MCP Tools 和 Resources，暂不支持 MCP Prompt 模板；日常巡检或排障直接用自然语言提问即可（参考第 3 节示例）。

---

### 2.4 验证接入是否成功

启动任意一款 Agent 后，在对话中输入：

> “帮我检查一下芯片云认证状态，并列出所有纳管集群。”

Agent 将依次调用 `check_auth_status` 和 `list_clusters`，返回认证状态、License 剩余节点数以及可用集群列表。

---

## 3. 典型场景与对话示例

### 场景 1：生成集群日常健康巡检报告

**你可以这样问：**
> “帮我对 `prod-hpc` 集群做一次全面健康巡检，把利用率超过 80% 的节点、宕机或进程异常的节点，以及排队最严重的队列整理成表格。”

- **背后调用**：`list_clusters` → `get_cluster_health_summary(high_util_threshold=80)`
- **也可以直接使用内置 Prompt**：在支持 MCP Prompts 的客户端中选择 `cluster_inspection_report`。

---

### 场景 2：排查“为什么我的作业一直在排队（PEND）”

**你可以这样问：**
> “我在 `normal` 队列提交的作业一直处于排队状态，用户名是 `alice`，帮我分析一下主要排队原因，看看是不是触发了队列限额。”

- **背后调用**：`diagnose_pending_jobs(cluster_id=..., queue_name="normal", user_name="alice")`
- **输出价值**：一次性聚合多个排队作业的 `pendReason` 原因分布，同时附带 `normal` 队列的 `status`、`QJOB_LIMIT`、`UJOB_LIMIT`、`HJOB_LIMIT`、`MEM` 等关键配额配置。

---

### 场景 3：深挖单个作业的实时状态或历史退出原因

**查活动作业：**
> “帮我查一下作业 `519001` 的详细信息，重点看它的命令行、实际生效的资源请求、当前内存与峰值内存。”

- **背后调用**：`get_active_job_detail(cluster_id=..., job_id="519001", job_index="0")`
- *(数组作业例如 `job[2]` 时，告诉 AI `jobIndex=2` 即可)*

**查历史作业与退出原因：**
> “查一下 `2025-09-09 00:00:00` 到 `2025-09-16 23:59:59` 期间用户 `yrtest` 在 `normal` 队列里状态为 `EXIT` 的历史作业，并把最近一条的详细退出原因和峰值内存查出来。”

- **背后调用**：`list_history_jobs`（自动将日期字符串转为毫秒时间戳）→ 根据返回的 `id` 与 `endTime` 自动调用 `get_history_job_detail`。
- **也可以直接使用内置 Prompt**：选择 `troubleshoot_job`。

---

### 场景 4：寻找当前最空闲的提交队列

**你可以这样问：**
> “对比一下集群里所有队列的作业槽利用率、平均排队时长和单用户最大作业槽限制（`UJOB_LIMIT`），推荐一个现在最适合跑仿真任务的队列。”

- **背后调用**：`list_queue_resources` + `list_queue_configs`

---

### 场景 5：排查异常计算节点与调度进程

**你可以这样问：**
> “列出集群中状态不是 `ok` 的所有 `slave` 节点，重点标出 `sscheduler` 或 `loadmgr` 进程异常的机器和 IP。”

- **背后调用**：`list_node_resources(cluster_id=..., node_types=["slave"], status=["closed_Adm", "closed_Full", "closed_Busy", "closed_Wind", "closed_Loadmgr", "unreach", "unavail"])`

---

## 4. 工具与能力速查表

### 4.1 12 个 MCP 工具一览

| 分类 | 工具名称 | 主要用途 | 关键参数 |
| --- | --- | --- | --- |
| **认证与集群** | `check_auth_status` | 检查认证连通性、License 状态与 Token 有效期 | `force_refresh`（默认 `false`） |
| **认证与集群** | `list_clusters` | 获取所有纳管集群列表与 `clusterId` | `name`、`cad_ip`（均可选） |
| **活动作业** | `list_active_jobs` | 分页查询活动作业列表 | `cluster_id`、`current_page`、`page_size`、`user_name`、`queue_name`、`exec_host`、`status`、`search_text`（作业ID）、`min_runtime`/`max_runtime`、`min_mem`/`max_mem`、`order_by`/`ascend` |
| **活动作业** | `get_active_job_detail` | 查询单个活动作业详情（含排队/挂起原因、PIDs） | `job_id`（必填）、`cluster_id`、`job_index`（默认 `"0"`） |
| **历史作业** | `list_history_jobs` | 分页查询历史作业列表 | `cluster_id`、`page`、`size`、`queue_name`、`exec_host`、`submit_host`、`job_id`、`project`、`user`、`user_group`、`status`、`min_mem`/`max_mem`、`min_runtime`/`max_runtime`、`start_time`/`end_time`（支持毫秒时间戳或日期时间字符串） |
| **历史作业** | `get_history_job_detail` | 查询单条历史作业完整详情（含 `exitCode`/`exitReason`） | `record_id`（列表中的 `id` 字段）、`end_time`（格式 `YYYY-MM-DD HH:MM:SS`） |
| **队列** | `list_queue_names` | 获取集群全部队列名称 | `cluster_id` |
| **队列** | `list_queue_resources` | 查询队列节点数、CPU/内存/槽位利用率与平均排队时长 | `cluster_id`、`queue_names`（列表）、`sort_field`、`sort` |
| **队列** | `list_queue_configs` | 查询队列状态、调度策略、优先级与各类配额阈值 | `cluster_id` |
| **节点** | `list_node_resources` | 查询节点资源监控、核心进程状态与 SSH/VNC 会话数 | `cluster_id`、`node_names`、`queue_names`、`status`（列表）、`node_types`、`sort_field`、`sort` |
| **复合诊断** | `get_cluster_health_summary` | 一键并发聚合集群健康评级、异常节点与排队压力 | `cluster_id`、`high_util_threshold`（默认 `85`） |
| **复合诊断** | `diagnose_pending_jobs` | 自动抓取 `PEND` 作业聚合排队根因并关联队列配额 | `cluster_id`、`queue_name`、`user_name`、`sample_size`（`1~25`，默认 `10`） |

### 4.2 MCP 资源（Resources）与内置提示词（Prompts）

- **Resources**：
  - `chipcloud://reference/enums`：完整状态枚举字典及中文释义，AI 可随时读取避免误解状态码。
  - `chipcloud://clusters`：实时纳管集群列表只读视图。
- **Prompts**：
  - `cluster_inspection_report(cluster_id="")`：生成结构化集群健康巡检报告。
  - `troubleshoot_job(cluster_id, job_id, job_index="0")`：系统化排查指定作业的排队、挂起或异常退出问题。

---

## 5. 芯片云状态字典速查

### 5.1 作业状态（Job Status）

| 状态值 | 含义 | 说明 |
| --- | --- | --- |
| `RUN` | 运行中 | 作业正在计算节点上执行 |
| `PEND` | 排队中 | 等待调度器分配资源，可用 `diagnose_pending_jobs` 查看原因 |
| `PSUSP` | 排队挂起中 | 排队阶段被挂起 |
| `SSUSP` | 系统挂起中 | 因节点负载/内存阈值或调度策略被系统自动挂起 |
| `USUSP` | 用户挂起中 | 由用户或管理员主动挂起 |
| `UNKWN` | 未知 | 调度器暂时失去与运行节点上该作业的联系 |
| `ZOMBI` | 僵尸态 | 作业进程已异常终止但资源尚未回收 |
| `DONE` | 已完成 | 作业正常结束（退出码通常为 0） |
| `EXIT` | 已退出 | 作业非正常退出，建议查 `exitCode` 与 `exitReason` |

### 5.2 队列状态（Queue Status）

| 状态值 | 含义 | 说明 |
| --- | --- | --- |
| `Open:Active` | 开启：激活 | 正常状态，可接收新作业并持续调度 |
| `Open:Inactive` | 开启：灭活 | 可提交新作业入队，但暂停向外调度 |
| `Closed:Active` | 关闭：激活 | 停止接收新作业，已在队列中的作业继续调度 |
| `Closed:Inactive` | 关闭：灭活 | 既不接收新作业，也不调度已有作业 |

### 5.3 节点状态（Node Status）

| 状态值 | 含义 | 排查方向 |
| --- | --- | --- |
| `ok` | 正常 | 可正常接收和运行作业 |
| `closed_Adm` | 管理员关闭 | 管理员手动维护下线，非故障 |
| `closed_Full` | 槽位已满 | 已达到节点最大可运行作业槽数，属正常满载 |
| `closed_Busy` | 负载过高 | 主机负载/内存/Swap 超过配置阈值，暂不接收新作业 |
| `closed_Wind` | 窗口关闭 | 当前处于非分发时间窗口 |
| `closed_Loadmgr` | `loadmgr` 异常 | `loadmgr` 进程异常、`sscheduler` 正常，需联系管理员检查节点代理进程 |
| `unreach` | `sscheduler` 异常 | `loadmgr` 正常、`sscheduler` 异常，需联系管理员检查调度守护进程 |
| `unavail` | 不可用 / 宕机 | 节点宕机或 `loadmgr` 与 `sscheduler` 同时异常，需紧急排查 |

---

## 6. 常见问题（FAQ）与提问技巧

### Q1：提示 `cluster_id is required` 怎么办？
说明服务端未配置默认集群且当前对话尚未指定 `clusterId`。直接告诉 AI：“先查一下集群列表，再查询 `<你的集群名>` 的信息”，AI 会自动调用 `list_clusters` 获取 `clusterId`。

### Q2：为什么查历史作业详情不能直接传 `jobId`？
根据芯片云接口规范，`get_history_job_detail` 需要传入历史作业列表（`list_history_jobs`）中返回的数据库编号 `id`（工具参数名为 `record_id`）以及完整的完成时间 `endTime`（格式 `YYYY-MM-DD HH:MM:SS`）。正常对话时只需提供 `jobId` 和大致时间范围，AI 会自动先查列表再查详情。

### Q3：集群巡检结果中出现 `warnings` 字段是什么意思？
说明芯片云某一个子服务（例如 `18082` 配置服务）暂时不可达，但 `get_cluster_health_summary` 已自动启用部分降级，正常返回了其余可用维度的数据。可将 `warnings` 内容反馈给平台管理员排查对应子服务。

### Q4：遇到 `CHIPCLOUD_AUTH_ERROR` 或 `401 Unauthorized` 怎么办？
- 若使用团队远端服务（HTTP 模式）并提示 `401`：确认你客户端里填写的 `Authorization: Bearer <token>` 是否完整或已被管理员轮换。
- 若提示 `CHIPCLOUD_AUTH_ERROR`：表示上游芯片云账号认证失败，本地 `stdio` 用户请检查 `.env`/配置中的账号、密码和 `CHIPCLOUD_LOGIN_TYPE`；远端用户请联系管理员检查服务就绪状态（`/readyz`）。

### Q5：如何提问让 AI 回答得更准、更快？
1. **明确集群与时间范围**：如“查 `cluster-new-10` 集群最近 24 小时内 `EXIT` 的作业”，可减少无谓的全量翻页。
2. **明确目标对象**：查个人作业时带上用户名（`user`）或队列名（`queue`），排查数组作业时注明 `jobIndex`。
3. **巡检与排障优先用汇总表达**：如“做一次健康巡检”或“分析排队原因”，AI 会直接调用复合诊断工具，大幅缩短等待时间并输出结构化结论。
