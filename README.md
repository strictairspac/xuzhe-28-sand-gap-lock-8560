# 沙垅铸模·砂型返修票补录窗口

基础设施 / 数据库 · InnoDB 间隙锁与并行出票 · 小型纯后端服务

沙垅铸模的 10 人返修调度班要在历史砂型票中补入漏票。班长批锁相邻票段时，录入岗偶尔等到超时，排班手册无法区分区间锁、单票锁和隔离级别。班组提交票号范围，数据库岗根据双会话回放给出工序建议。

## 模块

1. 返修票段建档
2. 批锁策略登记
3. 并行补票演练
4. 调度交接规则

## 核心机制

MySQL InnoDB 开两条真实连接，一方锁区间或主键，另一方用有限等待插入空档。Python 对照协议、连接隔离级别和错误码生成票务建议。

演练表独立创建并删除，使用两侧已提交锚点和一张新票。补录无论成功或超时均回滚。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18267`。直接后端端口为 `19267`，数据库端口为 `17767`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | MySQL 8.0 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18267/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`。操作组锁住已存返修票 10 至 20，第二会话补录 16。复核仅 RR 区间策略报告 1205，值班长更新锁票交接规则。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "left_ticket": 10,
    "right_ticket": 20,
    "late_ticket": 16,
    "protocols": [
      "rr_range",
      "rc_range",
      "rr_point"
    ]
  }
}
```

## 补录窗口（票册）

票册保存已落票的票号。举措是在任意漏票号 `late_ticket` 上先演练、再确认，落票写入票册且不重复。

1. GET `/api/tickets` 列出票册，GET `/api/tickets/{ticket}` 查询某票及其落票回执。
2. POST `/api/tickets/rehearsals` 携带 `{"late_ticket":16,"protocols":["rr_range","rc_range","rr_point"]}`。服务取其**两侧最近的已存票**作锚点（示例为 10 与 20），在临时演练表上回放锁协议，返回 `rehearsal_id`、`left_anchor`、`right_anchor`、各协议 `replays` 与会话建议 `handoff`。演练不写票册。
3. POST `/api/tickets/placements` 携带 `{"rehearsal_id":"<演练 ID>","request_id":"<幂等号>","confirm":true}` 确认落票，返回落票回执。`confirm` 必须为 `true`。

落票规则：

- **漂移即重演**：确认时若目标票仍空、但任一侧锚点已变，返回 `409 stale_rehearsal` 并给出当前锚点，需重新演练。别的票段变化不影响本段落票。
- **并发只留一票**：两班同时确认同一漏票时，只有一张写入票册；落空的一班得到 `already_placed` 及 `owner` 与原始回执，可据此从接口查归属。
- **幂等回执**：落票成功后用同一 `request_id` 原样重试（即使邻票已变）不会重复落票，仍返回原回执（`replayed`）。不同 `request_id` 撞同一票则返回 `already_placed`。
- **请求号复用**：`request_id` 已用于另一次不同演练/账户时返回 `409 request_conflict`。

```bash
# 演练并落票
REH=$(curl -s -X POST $API/api/tickets/rehearsals -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"late_ticket":16,"protocols":["rr_range","rc_range","rr_point"]}' | jq -r .rehearsal_id)
curl -s -X POST $API/api/tickets/placements -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"rehearsal_id\":\"$REH\",\"request_id\":\"handover-16-a\",\"confirm\":true}"
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/routes/tickets.py`、`services/tickets.py`、`repositories/tickets.py` 实现补录窗口的演练、漂移校验与幂等落票。
- `backend/src/models.py` 定义用户、批次、任务、运行证据、审计表，以及票册 `ledger_tickets`、演练 `ticket_rehearsals`、落票 `ticket_placements` 与串行闸 `ledger_gate`。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
