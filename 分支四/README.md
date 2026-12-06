# 分支四 · 实时排行榜（feat/ranking）

这份目录是分支四的完整交付物：**你要做的事 + 能直接跑起来的代码 + 自测 + 压测**。
代码只依赖 `../docs/api.md` 的 v1 契约，没有新增、修改任何字段。

> 一句话定位：排行榜不产生任何交易数据，它只做三件事——把库里所有人的资产算成一个有序榜单、用 WebSocket 推给所有选手、把这份榜单渲染成一个所有人都能看的公用页面。

---

## 一、你要做的事

README 里分支四的原文是「主责（后端+前端）：实时计算累计收益排名，通过 WebSocket 推送给所有选手；实现独立的公用排行榜页面。副责：对排行榜和行情推送进行性能测试。专项：实时推送与性能优化」。拆成可勾选的任务就是下面 12 条：

### 1. 后端（主责）

- [x] **排名计算**：从 `accounts` / `equity_points` / `users` 读快照，按「累计收益率 ↓ → 最大回撤 ↑ → 交易次数 ↓」排序
- [x] **并列处理**：三项全相同才算并列（1,1,3），避免大屏上"同分不同名次"的争议
- [x] **最大回撤**：用 SQLite 窗口函数在库里算 `max((历史峰值-当前)/历史峰值)`，不下发、不改契约
- [x] **`GET /api/v1/ranking`**：`limit` 默认 100、上限 100，统一 `{code,message,data}` 信封
- [x] **`WS /api/v1/ws/ranking?token=`**：握手先补一版快照，之后按 1 秒节流推送 `{"type":"ranking",ts,data}`
- [x] **30 秒心跳**：服务端主动发 `heartbeat`，客户端 60 秒收不到就重连（契约要求）
- [x] **推送调度**：内容没变不推（版本哈希去重）、没人看不算、慢连接直接踢，不拖累其他人
- [ ] **接分支二的钩子**（联调时做）：成交 / 行情 / 回合结算后调用 `service.notify()`，让榜单立刻刷新，而不是干等 1 秒

### 2. 前端（主责）

- [x] **独立公用排行榜页**：领奖台前三 + 完整榜单，大屏投影和手机都能看
- [x] **实时更新**：WebSocket 驱动；名次变化用 FLIP 过渡动画，涨红跌绿（A 股习惯）
- [x] **断线处理**：指数退避重连（1s→8s 带抖动）＋ 连续失败自动切 3 秒轮询 ＋ 切回前台立即重连
- [x] **自己那一行高亮**：按 token 里的 `sub` 匹配 `userId`
- [x] **手机适配**：≤720px 隐藏"本回合 / 交易次数"两列，领奖台改成单列

### 3. 性能（副责 + 专项）

- [x] **压测脚本** `scripts/perf_ws_test.py`：N 个客户端并发订阅，输出端到端延迟 p50/p95/p99、推送间隔抖动、异常数
- [x] **本机实测**：60 并发、20 秒，端到端 p50 **7.1ms** / p95 **12.8ms** / p99 **13.9ms**，0 掉线，服务端单次重算约 **1~5ms**（含 SQLite 窗口查询）
- [ ] **赛前按现场人数复测**：把 `--clients` 开到现场人数 ×1.5，连跑 5 分钟看内存与 CPU 是否平稳

### 4. 协作要求（README 六）

- [x] 1 个可运行自测：`backend/tests/test_ranking.py`，**11 条全过**
- [ ] 给另一个人的模块做 1 次验收（建议验收分支二的"回合结束强制平仓"：榜单上的资产是否等于强制平仓后的余额）

---

## 二、和契约的对应关系（不许私自加字段）

| 契约位置 | 内容 | 本分支实现 |
| --- | --- | --- |
| 第 1 节 | 基础路径 `/api/v1`、金额用整数分、`{code,message,data}` | `router.py` / `models.py` |
| 第 9 节 | `GET /ranking?limit=100`，返回 `items[]`（rank、userId、nickname、totalAssets、returnPct、roundReturnPct、trades）与 `updatedAt` | 完全一致，`to_api()` 只输出这 7 个字段 |
| 第 11 节 | `ws://<host>/api/v1/ws/ranking?token=`、`{type,ts,data}`、30s 心跳、60s 超时重连 | `ws.py` / `router.py` / `useRanking.ts` |
| 第 12 节 | `AUTH_REQUIRED` 401 | `auth.current_user` + `errors.ApiError` |

**唯一一处契约缺口（需要你知道，但不用改契约）**：README 三-6 要求并列时比"最大回撤"，但第 9 节的返回字段里没有回撤。处理方式是**内部算、参与排序、不下发**。如果你们想让页面显示回撤列，走变更流程加 `maxDrawdown` 字段——契约第 14 节写明"字段只增不删"，加字段是允许的，但要全员同意。

---

## 三、依赖谁、谁依赖你

**你依赖分支二（trade-core）提供：**

1. `accounts.total_assets` 在成交、行情推送、回合结算后**及时更新**（排行榜读的就是它）
2. `accounts.round_start_equity` 在**每个回合开始时**重置为当时的权益（前端"本回合"列靠它，否则会和累计收益率一样）
3. `equity_points` 每 1~5 秒给每人写一行（最大回撤靠它；不写就只能算 0 回撤，并列时按交易次数分）
4. 一个"数据变了"的通知点，方便调 `service.notify()`（可选，不接也能每秒自动刷新）

**你依赖分支五（admin/骨架）提供：**

1. 主应用里挂载：`app.include_router(build_router(service, hub, config))`
2. 生命周期里启动推送循环：`asyncio.create_task(service.run_pusher(hub, stop_event))`，关闭时 `stop_event.set()`
3. 统一的鉴权实现（若和本目录的 HS256 方案一致，直接用 `ranking.auth.decode_token` 即可）

**别人依赖你：** 分支三（选手端）可以把榜单组件嵌进比赛大厅，但**公用排行榜页面归你**，别让两个页面各写一套排序。

---

## 四、目录结构

```
分支四/
├── README.md                     ← 你正在看的这份
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py               ← 独立演示服务（造 60 个选手 + 模拟写库），只为本地验收
│   │   └── ranking/
│   │       ├── models.py         ← 排序规则（纯函数，好测）
│   │       ├── store.py          ← SQLite 只读查询 + 回撤窗口函数
│   │       ├── service.py        ← 计算节流、版本去重、推送循环
│   │       ├── ws.py             ← 连接管理与并发广播
│   │       ├── router.py         ← REST + WebSocket 路由
│   │       ├── auth.py           ← HS256 校验（可替换成仓库统一实现）
│   │       ├── errors.py         ← 契约错误码信封
│   │       ├── schema.py         ← 排行榜读到的表结构（假设版本，供对齐）
│   │       └── config.py         ← 环境变量配置
│   ├── tests/test_ranking.py     ← 自测，11 条
│   └── scripts/perf_ws_test.py   ← 并发压测
├── web/
│   ├── src/views/RankingBoard.vue ← 排行榜页面（领奖台 + 列表 + 动画）
│   ├── src/useRanking.ts          ← WS 连接、重连、轮询兜底、名次差值
│   ├── src/api.ts / types.ts / format.ts
│   └── src/App.vue                ← 演示用入口（输入昵称拿 token）
└── docs/
    ├── ranking-preview.png         ← 桌面实际渲染
    └── ranking-preview-mobile.png  ← 500px 宽度下的移动端布局
```

---

## 五、本地跑起来

**后端（有独立演示数据，不需要等其他分支）：**

```powershell
cd 分支四\backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
$env:WB_DB_PATH = "data/demo.db"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

- 接口文档：http://127.0.0.1:8000/docs
- 演示登录：`POST /api/v1/auth/login {"nickname":"小王"}` → 拿 token
- 榜单：`GET /api/v1/ranking?limit=100`，请求头 `Authorization: Bearer <token>`

**前端：**

```powershell
cd 分支四\web
npm install
npm run dev      # http://localhost:5174 ，输入昵称即可看榜单
# 大屏可直接带 token 打开：http://localhost:5174/?token=xxx
```

**自测 / 压测：**

```powershell
cd 分支四\backend
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python scripts\perf_ws_test.py --clients 60 --duration 30
```

---

## 六、验收标准（自己先过一遍，再找人验收）

| 项 | 判据 | 怎么验 |
| --- | --- | --- |
| 排序 | 收益率降序；同收益比回撤；再比交易次数 | `pytest tests/test_ranking.py::test_sort_by_return_desc`、`test_tie_break_by_drawdown_then_trades` |
| 并列 | 三项全等并列 1,1,3 | `test_full_tie_shares_rank` |
| 回撤 | 100→130→110 回撤 15.38%，优先于 100→111→110 | `test_drawdown_tie_break_uses_equity_points` |
| 契约 | 返回恰好 7 个字段，`limit` 上限 100 | `test_ranking_endpoint_shape`、`test_ranking_limit` |
| 鉴权 | 无 token → 401 + `AUTH_REQUIRED`；WS 非法 token 被拒 | `test_ranking_requires_token`、`test_ws_rejects_bad_token` |
| 推送 | 连上立刻收到 `type=ranking` | `test_ws_pushes_snapshot_on_connect` |
| 性能 | 60 并发 p95 < 100ms、掉线 0 | 压测脚本 |
| 断网 | 拔网线 10 秒再插回，页面 8 秒内自动恢复；期间显示"重连中" | 手动：关掉后端再启动 |
| 手机 | iPhone 宽度下列表不横向滚动 | 浏览器设备模拟 390px |

---

## 七、实现里几个值得你知道的点

1. **推送一定要节流**。第一版没节流，模拟器每 250ms 调一次 `notify()`，结果 60 个客户端收到 233 msg/s、延迟 p99 冲到 1 秒。加了"最小间隔"之后降到 65 msg/s、p99 14ms。**别按 tick 推榜单，榜单不需要 tick 级实时。**
2. **时间戳要带毫秒**。`isoformat(timespec="seconds")` 会把端到端延迟凭空放大 0~1000ms，压测时容易误判成网络问题。
3. **排行榜用只读连接读库**（`file:...?mode=ro`），配合 WAL，读不挡分支二的写。排行榜永远不碰写事务。
4. **单进程**。README 明确后端不开多 worker，所以连接表和内存状态是安全的；但也意味着**不要**把推送循环再放进线程池，会重复推。
5. **慢客户端要能踢**。`send_text` 加了 2 秒超时，超时即断开，否则一个卡住的手机能把整轮广播拖到几秒。
6. **内容去重**。榜单没变就不发，版本号是 `items` 的 sha1 前 12 位；`updatedAt` 不参与哈希，否则每秒都会"变"。
7. **前端别信自己的排序**，直接用后端给的 `rank` 顺序渲染，避免前后端两套规则打架。
8. **首屏走 REST，持续更新走 WS**。`useRanking.start()` 先 `GET /ranking` 拉一版再连 WebSocket：WS 握手慢或代理不给力时，页面也不会先空一两秒；WS 一到就覆盖，切换无感。

---

## 八、合入 `feat/ranking` 的步骤

```bash
git clone https://github.com/liushengwen158-source/wealth-blind-box.git
cd wealth-blind-box
git checkout feat/ranking

# 把本目录的 backend/app/ranking 拷进仓库的模块目录（按分支五给的骨架路径，例如 app/modules/ranking）
# 把本目录的 web/src/views/RankingBoard.vue、useRanking.ts、api.ts、types.ts、format.ts 合进前端 src
# 演示用的 app/main.py 不要提交，它是本地假数据服务

git checkout -b feat/ranking-local   # 提交前先在自己分支确认
git add . && git commit -m "feat(ranking): 实时排行榜计算、WebSocket 推送与公用榜单页"
```

合入前记得：`main` 分支只放公共骨架和接口文档，别把业务代码直接提到 `main`；合并前找另一个人检查（README 六）。

---

## 九、还没做、但你可以按需补的

- 深色大屏主题（现在用的是浅色 + 卡片，投影环境偏亮时更好读；要深色只需改 `styles.css` 里的 CSS 变量）
- 领奖台上台动画、榜首换人时的高亮提示（现在只有名次箭头与位移过渡）
- Element Plus 改成按需引入（当前全量引入，构建产物 1MB，实际只用了 Input/Button/Empty）
- 榜单只返回前 100 是契约规定；若要"我的名次"（第 137 名），需要分支二提供单用户查询，或另加 `GET /ranking/me`（属于契约变更，先问全员）
