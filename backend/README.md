# 统一后端（交易 + 行情回放 + 排行榜 + 管理端接口）

合并后只保留一个 FastAPI 进程：`main.py` 是唯一入口，`app/` 下按来源分模块挂载。
交易规则、回合推进和结算仍由 `trading_core.py` / `round_engine.py` 负责。

## 怎么跑起来

```bash
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --port 8000    # http://127.0.0.1:8000/docs
pytest -q                                 # 跑交易/接口自测
```

第一次启动会自动建 `wealth.db` 并塞 3 个测试选手（小王 / 小李 / 小张），每人 10 万元。
接口文档：<http://127.0.0.1:8000/docs>（FastAPI 自动生成）。

## 文件是干什么的

| 文件 | 负责什么 |
|---|---|
| `trading_core.py` | 纯计算：手续费、买卖后的现金/持仓/成本。**不碰数据库**，所以能单独测 |
| `round_engine.py` | 回合状态机：第几回合、还剩几毫秒、暂停/继续/结算/锁定。**不碰数据库** |
| `db.py` | 建表、连接、老库补列、锁冲突重试 |
| `main.py` | 唯一入口：交易接口 + 挂载 `app/market`、`app/ranking`、`app/routers` |
| `app/market/` | 分支一：真实历史事件与行情回放（HTTP + WebSocket） |
| `app/ranking/` | 分支四：公用实时排行榜（只读同一 SQLite） |
| `app/routers/` | 分支五：管理员登录、用户、比赛、配置、新闻接口 |
| `data/` | 行情 CSV、`events.json` 等真实历史数据 |
| `test_restart_export.py` | 专测「重启后接着跑」和「导出 CSV」两个最容易假装的功能 |
| `conftest.py` + `test_*.py` | 自测。用临时数据库，不会弄脏 `wealth.db` |

## 已实现，且与 `docs/api.md` 对得上的接口

| 接口 | 说明 |
|---|---|
| `GET /api/v1/game/state` | 比赛状态、当前事件、剩余毫秒。暂停时倒计时冻结 |
| `POST /api/v1/orders` | 下单（LIMIT / MARKET），必须带 `clientOrderId` |
| `DELETE /api/v1/orders/{orderId}` | 撤单，冻结的钱股原路退回 |
| `GET /api/v1/orders` | 委托列表，分页 + 按状态筛 |
| `GET /api/v1/trades` | 成交明细（只有真正成交的） |
| `GET /api/v1/positions` | 持仓，含 `availableQty`（T+1）、浮盈 `pnl` |
| `GET /api/v1/account` | 资产总览：现金、冻结、市值、总资产、收益率 |
| `GET /api/v1/account/equity` | 资产曲线 `points[{ts,totalAssets}]` |
| `GET /api/v1/results/me` | 每回合成绩 + 最终成绩 |
| `GET /api/v1/ranking` | 公用排行榜（由 `app/ranking` 提供，按收益率排） |
| `POST /api/v1/admin/game/start` | 开赛，体里给 `rounds`、`seconds` |
| `POST /api/v1/admin/game/pause` `resume` `skip` | 暂停 / 继续 / 跳过本回合 |
| `POST /api/v1/admin/game/settle` | 立刻结束整场并结算 |
| `POST /api/v1/admin/game/end` | 结束并锁定，不再接受下单 |
| `GET /api/v1/admin/export?type=` | 导出 CSV：`results` / `trades` / `orders` / `events` |

## 规则口径（联调时按这个算，别各算一套）

- 金额、价格、费用**一律整数分**，接口里不出现小数元。`费率` 才是小数。
- 费用：买入只收佣金（万分之三，最低 5 元）；卖出再加印花税（千分之一）和过户费（十万分之一）。
- 向上取整用 `int(x + 0.5)`，**不能用 Python 的 `round()`** —— 它是银行家舍入，`round(2.5)` 得 2，算钱会差一分。
- 限价只决定「能不能成交」，**成交价永远是当时的市价**，不是你的限价。
- 校验顺序固定：回合状态 → 标的是否可交易 → 整手 → 涨跌停 → T+1 → 资金/持仓。先撞哪条就报哪个错。
- 挂单冻结：买单冻 `限价×数量+预估佣金`，卖单冻股数。撤单全额退回，一分不差。
- 回合结束强制平仓**免手续费**，按最后成交价把持仓变成现金，钱带入下一回合。
- 幂等：`UNIQUE(user_id, clientOrderId)`，重复提交返回 409 `DUPLICATE_CLIENT_ORDER_ID`。

## 重启不丢进度（`game_state` 表）

回合状态（第几回合、还剩多少毫秒）、每人本回合的起始资产、最近 50 条比赛日志，都写在 `game_state` 表里（只有一行）。
服务每 5 秒刷一次，状态切换时立刻刷。重启后用 `回合引擎.恢复()` 接着跑。

**停机时间按暂停算**：存档里存的是「剩余毫秒」，不是「结束时刻」。所以关掉一晚上再打开，回合还剩多少就是多少，不会一开机全部结算掉。

想验证：开一局 → 关掉那个黑色窗口 → 重新启动 → 打开页面，回合数和剩余时间都还在，日志里会多一行「服务重启，已从存档恢复」。

## 导出成绩

`GET /api/v1/admin/export?type=results` 直接返回文件，页面右上角有两个按钮可以点。
出来的是 CSV，两点要注意，改代码时别踩：

- **必须带 BOM**（`utf-8-sig`）。少了它，Excel 打开中文全是乱码，WPS 有时又不乱码，看着像玄学。
- **必须用 `\r\n` 换行**。只用 `\n`，部分 Excel 版本会把整张表挤进一行。
- 表里的金额是**元**（两位小数），接口内部仍然是整数分。给人看的表和给程序用的 JSON 口径不同，是故意的。

## 和 `docs/api.md` 的差异（必须知道的几处）

合并后已经统一的部分：

1. **登录**：管理端和选手端都签发同一套 JWT（`app/security.py`），`认人()` 用 `sub` 找到 `users.id`；旧的纯数字 token 仍兼容。
2. **行情**：交易报价来自分支一 `MarketService` 的当前回放分钟，不再随机游走。
3. **WebSocket**：`/api/v1/ws/market`、`/ws/game`、`/ws/ranking` 均已提供；选手页仍有轮询兜底。
4. **数据库**：管理端、交易、排行榜共用 `backend/wealth.db`；交易端负责写 `accounts` / `equity_points`，排行榜只读。
5. **盲盒 / 新闻**：盲盒接口返回空盒（本场不发放）；新闻读取管理端维护的新闻表。

仍保留的演示简化：

- **`/api/v1/admin/**`（含导出）没有校验 `role=ADMIN`**，正式部署前必须加，否则选手能自己开赛、导走成绩。

## 状态机（画页面的同学按这个来）

```
IDLE ──开赛──> RUNNING ──暂停──> PAUSED ──继续──> RUNNING
                  │  │                              │
                  │  └──到点/跳过──> 结算本回合 ──还有回合──> RUNNING（下一回合）
                  │                        └──没有回合了──> SETTLED
                  └──结束并锁定──> ENDED（不解算，账停在当前）
```

只有 `RUNNING` 能下单。`PAUSED` / `SETTLED` / `ENDED` 下单都会返回 422 `ROUND_NOT_RUNNING`。
