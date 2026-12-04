# 分支一 · 历史事件池 + 行情回放

单场“财富盲盒”比赛里的行情引擎：**10 个真实历史事件、50 只次真实个股日线、可暂停/变速/跳过的回放状态机**，
以及给分支三直接复用的分时图与 K 线组件。

- 事件全部来自 A 股真实历史，日期、涨跌幅、新闻都能对外查证；没有虚构行情。
- 日线为新浪财经原始不复权数据，逐日与同花顺、上交所公告交叉校验。
- 历史年份没有分钟数据，盘中路径由日线 OHLC 确定性还原，接口用 `syntheticIntraday: true` 明确标注，不冒充真实逐笔。

![桌面端](docs/screenshots/desktop-replay.png)

## 一、快速开始

需要 Python 3.11+、Node 18+。

```bash
# 后端（默认 8000）
cd 分支一/server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 前端（另开一个终端，默认 5173，/api 与 WebSocket 已代理到 8000）
cd 分支一/web
npm install
npm run dev
```

### 在 VS Code 里一键启动

用 VS Code 打开 **`分支一` 这个文件夹**（不是仓库根目录），装好推荐扩展（Python、Vue - Official），
然后按 `Ctrl+Shift+B`（macOS 是 `Cmd+Shift+B`），任务“启动前后端”会同时拉起 uvicorn 和 vite，
两个终端分别停在 `Application startup complete` 和 `Local: http://127.0.0.1:5173/`。

- 只想重启某一个：`Ctrl+Shift+P` → `Tasks: Run Task` → 选“后端：uvicorn”或“前端：vite”
- 想打断点：先跑任务，再按 `F5` 选“后端：断点调试”（不带 `--reload`，断点才稳），
  浏览器里操作就会停在 Python 代码上；“前端：Chrome 调试”会另开一个受控 Chrome
- 终端里直接输命令也可以，效果一样，见上面的两终端方式

### Windows 双击启动（不用改 PowerShell 策略）

`分支一` 下有两个批处理脚本，双击即可，首次会自动装依赖：

- `start-backend.cmd`：后端 8000，先 `pip install` 再起 uvicorn，窗口保持打开
- `start-frontend.cmd`：前端 5173，先 `npm install` 再起 vite

先双击后端，看到 `Application startup complete.`；再双击前端，看到 `Local: http://127.0.0.1:5173/`，浏览器打开即可。两个窗口都不要关。

> 如果仍在 PowerShell 里遇到「禁止运行脚本 / about_Execution_Policies」：命令换成 `npm.cmd install`、`npm.cmd run dev`；
> 或执行 `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`（选 Y），重开终端后即可用 `npm`。

打开 <http://127.0.0.1:5173>，左侧挑一个事件，点“开始回放”即可看到报价、分时、进度一起走。
自动接口文档在 <http://127.0.0.1:8000/docs>。

演示用的复位、跳转：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/admin/replay/reset
curl -X POST http://127.0.0.1:8000/api/v1/admin/replay/start \
  -H 'Content-Type: application/json' \
  -d '{"eventId":"EV202409_POLICY_RALLY","roundSeconds":300,"speed":2}'
```

## 二、目录结构

```
分支一/
├── server/
│   ├── app/
│   │   ├── marketdata.py   # 载入 events/symbols/bars，强校验（缺日、停牌、OHLC 不自洽）
│   │   ├── intraday.py     # 日线 → 240 根分钟线，确定性还原
│   │   ├── replay.py       # ReplayEngine 状态机：IDLE/RUNNING/PAUSED/FINISHED
│   │   ├── service.py      # 报价、涨跌停、K 线、基准指数
│   │   └── main.py         # REST + WebSocket + 每秒 tick 广播
│   ├── data/
│   │   ├── events.json             # 10 个事件：标题、日期、摘要、时间线、新闻、股票池、窗口
│   │   ├── symbols.json            # 10 只标的：名称、代码、板块、上市日
│   │   ├── reference_checks.json   # 18 个外部校验点（同花顺 / 上交所）
│   │   ├── _dataset_meta.json      # 来源、抓取时间、每个 CSV 的 sha256
│   │   └── bars/<eventId>/*.csv    # 每个事件 4 只个股 + 上证指数
│   ├── tools/fetch_sina.py         # 抓取、切片、写 CSV、生成校验和；--check 只校验
│   └── tests/                      # 40 项 pytest
├── web/
│   ├── src/components/             # IntradayChart / KLineChart / ReplayControls / SymbolBoard
│   └── src/views/ReplayWorkbench.vue
└── docs/market-event-api.md        # 对 docs/api.md 的增量说明
```

## 三、事件池（10 个）

每个事件取 6 个交易日：第 1 天作为昨收基准，后 5 天可回放，满足“每回合至少覆盖 2 个模拟交易日”。
涨跌幅为上证指数当日收盘涨跌，来自数据文件本身。

| # | 日期 | 事件 | 方向 | 上证当日 | 股票池 |
|---|---|---|---|---|---|
| 1 | 2008-09-19 | 印花税双边改单边 | 上行 | +9.45% | 中信证券、招商银行、中国平安、贵州茅台 |
| 2 | 2013-06-24 | 银行间“钱荒” | 下行 | −5.30% | 中信证券、招商银行、万科A、中国平安 |
| 3 | 2015-06-15 | 清理场外配资，去杠杆 | 下行 | 当周 −13.32% | 中信证券、华泰证券、东方财富、中国平安 |
| 4 | 2015-08-24 | 全球风险资产共振 | 下行 | −8.49% | 中信证券、华泰证券、东方财富、贵州茅台 |
| 5 | 2016-01-04 | 熔断机制首个交易日 | 下行 | −6.86%（1-07 为 −7.04%） | 中信证券、招商银行、中国平安、贵州茅台 |
| 6 | 2019-01-04 | 央行全面降准 1 个百分点 | 上行 | +2.05% | 华泰证券、中国平安、贵州茅台、平安银行 |
| 7 | 2020-02-03 | 春节后疫情冲击 | 下行 | −7.72% | 贵州茅台、宁德时代、迈瑞医疗、中信证券 |
| 8 | 2022-04-25 | 沪指跌破 3000 点 | 下行 | −5.13% | 宁德时代、贵州茅台、中信证券、中国平安 |
| 9 | 2023-08-28 | 印花税减半 | 上行 | 高开 5.06%，收 +1.13% | 中信证券、东方财富、贵州茅台、中国平安 |
| 10 | 2024-09-24 | 一揽子政策转向 | 上行 | +4.15%（9-30 为 +8.06%） | 中信证券、东方财富、贵州茅台、宁德时代 |

事件字段还包含 `summary`、`sectors`、`timeline`、`news`，前端把新闻统一标注“历史重演，仅用于教学”，
并在页脚注明数据来源与抓取日期。

股票池只用**事件发生时已上市**的标的：宁德时代 2018-06-11 上市、迈瑞医疗 2018-10-16 上市、东方财富 2010-03-19 上市，
更早的事件里不会出现它们。同理，中信证券在 2018-12-25 至 2019-01-09 因收购广州证券停牌，
覆盖了 2019-01-04，所以第 6 个事件把中信证券换成华泰证券——这条规则写进了
`tests/test_data_integrity.py::test_suspended_stock_is_not_in_pool`，以后改数据会自动报错。

## 四、数据口径

### 4.1 来源

日线来自新浪财经历史行情接口（不复权）：

```
https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData
  ?symbol=sh600030&scale=240&ma=no&datalen=6000
```

指数用 `sh000001`。抓取日期 2026-12-04，记录在 `data/_dataset_meta.json`（含每个 CSV 的 sha256，
改一个字节都能发现）。复权会破坏“当时看到的真实价格”，所以统一用不复权价。

### 4.2 校验

`data/reference_checks.json` 存了 18 个外部校验点：8 个个股收盘价（同花顺）与 10 个指数点位/涨跌幅（上交所、交易所公告）。
例如 600030 在 2015-06-15 开 32.46 / 高 32.68 / 低 31.06 / 收 31.15 / 量 303,154,880，与同花顺逐项一致。
`tests/test_data_integrity.py` 会重算这些点，不一致直接失败。

事件正文里的涨跌幅用交易所公布的官方口径（如 2008-09-19 的 +9.45%），
而用收盘价现算可能得到 +9.46%，这是官方按前收盘价四舍五入的差异，属于正常现象，测试里按 0.01 个百分点容差处理。

### 4.3 分钟线怎么来的

2008—2024 年的分钟数据要么收费、要么已下架，公开渠道拿不到。所以：

1. 每个交易日固定 240 根分钟线（9:30—11:30、13:00—15:00）。
2. 第一根开盘价 = 当日开盘，最后一根收盘价 = 当日收盘，盘中最高/最低**精确命中**当日真实高低点。
3. 中间路径用 `blake2b(symbol + date)` 作种子生成，带轻微均值回归，不会出现锯齿状假线；
   同一只股票同一天，所有人看到的曲线完全一样，保证比赛公平。
4. 分钟成交量按 U 形（开盘、尾盘放量）分配，求和严格等于当日真实成交量。
5. 接口返回 `syntheticIntraday: true`，页面在图下方注明“盘中路径按日线 OHLC 确定性还原”。

这是“**日线真实、盘中还原**”的口径，不声称是真实逐笔。要换成真实分钟数据，只需把
`bars/<eventId>/<symbol>.csv` 换成分钟格式并让 `marketdata.py` 识别，接口字段不用动。

### 4.4 涨跌停

按板块规则算：主板 10%，创业板 2020-08-24 起 20%（之前 10%），ST 5%（当前事件池不含 ST），
价格四舍五入到分。涨跌停价同时出现在 `GET /market/symbols` 与页面股票池里。

## 五、接口

契约见仓库根目录 [docs/api.md](../../docs/api.md)，分支一的增量（回放控制、WS 消息、可选字段）见
[docs/market-event-api.md](docs/market-event-api.md)。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/events` | 事件列表（含方向、板块、数据质量） |
| GET | `/api/v1/events/{id}` | 事件详情：时间线、新闻、股票池、窗口 |
| GET | `/api/v1/market/symbols` | 股票池与涨跌停价 |
| GET | `/api/v1/market/quotes` | 当前模拟分钟的报价 |
| GET | `/api/v1/market/kline` | `period=1m/1d`，`limit` 默认 240（上限 2000） |
| GET | `/api/v1/market/replay` | 回放状态（断线兜底轮询） |
| POST | `/api/v1/admin/replay/start` | `{eventId, roundSeconds, speed}` |
| POST | `/api/v1/admin/replay/pause` `/resume` `/skip` `/reset` | 暂停、继续、跳到结尾、复位 |
| PUT | `/api/v1/admin/replay/speed` `/seek` | 变速、按进度定位 |
| WS | `/api/v1/ws/market`、`/api/v1/ws/game` | 每秒行情 tick、回合状态 |

金额与价格一律整数分；错误统一 `{code, message, data}`，业务错误码见增量文档第 5 节。

管理接口默认不鉴权，方便本地联调。设置 `MARKET_EVENT_ADMIN_TOKEN` 后必须带
`Authorization: Bearer <token>`，否则 403 `FORBIDDEN`；正式环境应由分支五的登录体系接管。

## 六、自测

```bash
cd 分支一/server && python3 -m pytest -q     # 40 passed
cd 分支一/web   && npm run build             # 产物 gzip 约 379 KB
```

40 项覆盖：数据完整性（缺日、停牌、OHLC 自洽、上市日、窗口越界、校验点）、分钟还原（首末价、最高最低命中、
成交量求和、同种子同曲线、跨日不串）、回放状态机（暂停冻结、变速、seek、skip、复位）、接口契约（字段、错误码、
分单位）、WebSocket（首帧、tick 结构、订阅过滤）。

![移动端](docs/screenshots/mobile.png)

## 七、给其他分支复用

- **分支二（交易）**：`from app.service import MarketService`，或用 HTTP 取 `/market/quotes`；
  回合开始调 `start`、结束调 `skip`，用返回的 `simDate` 做 T+1 与涨跌停校验。
- **分支三（选手端）**：`import { IntradayChart, KLineChart, ReplayControls, SymbolBoard } from '分支一/web/src/components'`，
  价格传整数分，颜色沿用分支三的 `tokens.css`。
- **分支五（后台）**：开赛调用 `POST /admin/replay/start`，跳过回合调用 `/skip`，事件池直接读 `/events`。

## 八、重新抓数

```bash
cd 分支一/server
python3 tools/fetch_sina.py --check          # 只校验现有 CSV 与校验点，不联网
python3 tools/fetch_sina.py --all            # 重新抓 10 个事件（约 1 分钟，接口有频率限制）
python3 tools/fetch_sina.py --event EV202409_POLICY_RALLY
```

抓取结果写入 `data/bars/`，同时刷新 `_dataset_meta.json` 的 sha256。缓存放在 `tools/.cache/`，已加入 `.gitignore`。

## 九、已知限制

1. 盘中是还原路径，不是真实分钟成交；`/market/kline?period=1m` 的每根分钟量是推算值，只有日总量真实。
2. 不复权，所以长窗口里的分红除权会在价格上留下跳空，事件窗口都很短（6 个交易日），影响可忽略。
3. 只覆盖沪深主板与创业板 4 只大盘股，不含科创板、北交所、ST、退市股。
4. 回放状态在内存里，单进程有效；多 worker 或多实例部署需要把状态挪到 Redis，本分支不负责。
5. 涨跌停按收盘价四舍五入到分，未模拟盘中临时停牌、集合竞价细节。
6. 时区固定 Asia/Shanghai，不考虑节假日调休以外的交易所特殊安排。

## 十、提交到 GitHub

```bash
git checkout -b feat/market-event        # 若已在分支上则跳过
git add 分支一
git commit -m "feat(market-event): 历史事件池与行情回放，10 个真实事件 + 40 项自测"
git push origin feat/market-event
```

只提交 `分支一/` 与根目录的 CI 配置，不改 `main` 上的公共文档；`.gitignore` 已排除
`node_modules/`、`dist/`、`__pycache__/`、`.pytest_cache/`、`tools/.cache/`、`.venv/`。