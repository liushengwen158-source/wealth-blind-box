# 分支一接口补充说明（对 `docs/api.md` 的增量）

`docs/api.md` 是 5 个分支冻结的契约。分支一没有改动其中任何已有字段，只新增了下面这些
**可选字段和回放控制接口**；按文档第 14 节“字段只增不删”的规则，这些增量不会影响其他分支。

所有接口仍在 `/api/v1` 下，响应仍是 `{code, message, data}`，金额与价格仍是**整数分**。

## 1. 新增字段（均为可选，旧客户端可忽略）

| 接口 | 新增字段 | 说明 |
|---|---|---|
| `GET /events/{id}` | `symbolDetails` | 股票池的代码、名称、行业，省去前端再查一次 |
| | `benchmark` | 基准指数代码，目前统一为 `000001`（上证指数） |
| | `window` | 事件取数窗口 `{start, end}`，含 1 个基准日 |
| | `tradingDays` | 窗口内全部交易日，第 1 个是基准日，其余为可回放日 |
| `GET /market/symbols` | `simDate` | 这些涨跌停价对应的模拟交易日 |
| `GET /market/kline` | `syntheticIntraday` | `true` 表示分钟线由日线 OHLC 还原，不是真实分钟成交 |
| | `dataQuality` | `DAILY` / `MINUTE`，与事件的 `dataQuality` 一致 |
| | `dataSource` | 数据来源文本，用于页面标注 |
| `GET /market/quotes` | `prevClose` | 当前模拟日的昨收，便于前端算涨跌与涨跌停 |

## 2. 回放状态

### GET /market/replay

选手端和后台都可以轮询这个接口（WebSocket 断开时的兜底）。

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "status": "RUNNING",
    "eventId": "EV202409_POLICY_RALLY",
    "roundSeconds": 300,
    "speed": 1,
    "progress": 0.42,
    "minuteIndex": 504,
    "totalMinutes": 1200,
    "roundRemainMs": 174000,
    "simDate": "2024-09-26",
    "simTime": "10:25",
    "serverNow": "2026-12-04T19:33:00+08:00",
    "event": { "id": "EV202409_POLICY_RALLY", "title": "…", "date": "2024-09-24" },
    "benchmark": { "symbol": "000001", "name": "上证指数", "last": 3000.95, "prevClose": 2896.31, "changePct": 0.0361 },
    "syntheticIntraday": true
  }
}
```

- `status`：`IDLE` / `RUNNING` / `PAUSED` / `FINISHED`。分支一只负责“这一段行情播完”，
  整场比赛的 `SETTLED` 由分支二维护。
- `progress`：0~1；`minuteIndex`：整段回放的全局分钟序号（每天 240 分钟）。
- 暂停时 `roundRemainMs` 冻结；`speed` 只影响播放快慢，不影响总时长。

## 3. 回放控制（管理员）

| 接口 | 请求体 | 说明 |
|---|---|---|
| `POST /admin/replay/start` | `{eventId, roundSeconds, speed}` | 从第 1 分钟开始播；`roundSeconds` 10~3600，`speed` 0.25~16 |
| `POST /admin/replay/pause` | 无 | 冻结倒计时与行情 |
| `POST /admin/replay/resume` | 无 | 继续 |
| `POST /admin/replay/skip` | 无 | 直接播到最后一分钟，状态置 `FINISHED` |
| `POST /admin/replay/reset` | 无 | 回到 `IDLE`，卸载事件 |
| `PUT /admin/replay/speed` | `{speed}` | 变速 |
| `PUT /admin/replay/seek` | `{progress}` | 跳到 0~1 的任意进度，便于演示复盘 |

返回体统一是最新的回放状态（同 `GET /market/replay` 的 `data`）。

鉴权：默认不校验（本地联调）。设置环境变量 `MARKET_EVENT_ADMIN_TOKEN=xxx` 后，
以上接口必须带 `Authorization: Bearer xxx`，否则返回 `403 FORBIDDEN`。
正式环境应由分支五统一登录后替换 `require_admin`，不要长期用环境变量当账号体系。

## 4. WebSocket

连接方式与 `docs/api.md` 第 11 节一致：

```
ws://<host>/api/v1/ws/market
ws://<host>/api/v1/ws/game
```

### `/ws/market`

连上先收到一条 `game_state`；如果已有事件在播，再收到一条 `tick`。

`tick` 的 `data`：

```json
{
  "status": "RUNNING",
  "eventId": "EV202409_POLICY_RALLY",
  "progress": 0.42,
  "minuteIndex": 504,
  "simDate": "2024-09-26",
  "simTime": "10:25",
  "quotes": [
    {
      "symbol": "600030",
      "name": "中信证券",
      "last": 2501,
      "open": 2470,
      "high": 2520,
      "low": 2460,
      "change": 41,
      "changePct": 0.0167,
      "volume": 120000000,
      "ts": "2024-09-26T10:25:00+08:00",
      "prevClose": 2460
    }
  ],
  "bars": {
    "600030": {
      "ts": "2024-09-26T10:25:00+08:00",
      "open": 2498, "high": 2503, "low": 2496, "close": 2501, "volume": 380000
    }
  },
  "benchmark": { "symbol": "000001", "name": "上证指数", "last": 3000.95, "prevClose": 2896.31, "changePct": 0.0361 }
}
```

- 前端按 `minuteIndex` 递增把 `bars` 追加到分时图；发现跳号就重新拉一次
  `GET /market/kline?symbol=…&period=1m&limit=240`，避免断线后曲线断裂。
- 订阅：发送 `{"type":"subscribe","data":{"symbols":["600030"]}}`，之后 `quotes` 只保留订阅的标的；
  不发则推送整个股票池。服务端回 `{"type":"subscribed", ...}`。

### `/ws/game`

| type | 时机 |
|---|---|
| `game_state` | 连接建立、暂停、继续、变速、定位、重置 |
| `round_start` | 开播，`data.event` 带完整事件信息 |
| `round_end` | 播完或被跳过，`data` 是最终状态 |

心跳沿用文档约定：服务端每 30 秒发 `{"type":"heartbeat"}`（分支一当前版本由客户端断线重连兜底，
接入分支四的推送网关时可统一补上）。

## 5. 错误码

除 `docs/api.md` 已有错误码外，分支一新增：

| 错误码 | HTTP | 含义 |
|---|---|---|
| `NO_ACTIVE_EVENT` | 404 | 还没开始回放，也没有指定 `eventId` |
| `INVALID_PERIOD` | 422 | `period` 不是 `1m` / `1d` |
| `VALIDATION_ERROR` | 422 | 请求体字段类型或范围不合法 |

`SYMBOL_NOT_TRADABLE` 也用于“请求了不在当前事件股票池里的代码”。

## 6. 与其他分支的衔接

- **分支二（交易）**：把 `main.py` 里的假 `行情表` 换成
  `GET /market/quotes` / `GET /market/kline`，或直接 `from app.service import MarketService`
  复用同一份事件与回放状态。回合开始/结束时调用 `start` / `skip`，拿到 `simDate` 做 T+1。
- **分支三（选手端）**：直接 `import { IntradayChart, KLineChart } from '分支一/web/src/components'`，
  价格传整数分；数据用 `/market/kline` 或 `/ws/market` 的 `bars`。
- **分支五（后台）**：赛制配置里的“事件池”读 `GET /admin/events`（分支五实现），
  开赛时调用 `POST /admin/replay/start`，跳过回合调用 `POST /admin/replay/skip`。
- **分支四（排行榜）**：不需要行情细节，只要在 `round_end` 时触发一次排名快照。