# feat/player-web · 财富盲盒选手端

对应仓库分支：`feat/player-web`。本目录只承载选手可见页面，以及分工中划归本分支的副责后端接口。

## 一、职责对照

### 主责（前端）：选手端整体框架与页面
- [x] 登录页（学号 / 昵称 / 邀请码）
- [x] 比赛大厅：当前事件、本回合剩余时间（本地倒计时 + 服务端回源校正）、累计资产、收益率、排行榜速览
- [x] 交易大厅：行情列表、K 线走势、下单面板（价格 / 数量 / 整手提示 / 费用预估 / 二次确认）
- [x] 持仓 / 委托 / 成交三栏（委托支持撤单）
- [x] 财富盲盒：未开启 / 已开启卡片展示
- [x] 新闻快讯：强制标注“历史重演，仅用于教学”
- [x] 资产曲线：资产走势折线 + 回合结算表
- [x] 手机适配：桌面侧边导航 + 移动端底部 Tab 栏
- [x] 断线重连：WebSocket 心跳检测 + 指数退避自动重连（真实后端模式下生效）

### 副责（后端）：认证与席位
- [x] `POST /api/v1/auth/login` 选手登录，签发 token、分配席位
- [x] `GET /api/v1/auth/me` 当前用户与席位状态
- [x] `GET /api/v1/seat/me` 选手席位信息（契约外补充，字段只增不删）

### 专项：统一交互与页面风格
- 设计令牌见 `web/src/styles/tokens.css`，其他分支页面参照这套配色、圆角与卡片风格。

## 二、目录结构

```
player-web/
├── web/                     # Vue 3 前端
│   ├── src/
│   │   ├── api/             # 请求封装、Mock 适配器、接口模块
│   │   ├── stores/          # 全局状态（用户 / 账户 / 比赛 / 连接）
│   │   ├── ws/              # 带心跳与重连的 WebSocket 封装
│   │   ├── layouts/         # 选手端布局（导航 + 移动端 Tab）
│   │   ├── views/           # 各页面
│   │   ├── router/          # 路由与登录守卫
│   │   ├── utils/           # 分/元、百分比、时长等格式化
│   │   └── styles/          # 设计令牌与全局样式
│   ├── index.html
│   ├── vite.config.js
│   └── package.json
└── server/                  # 副责后端（FastAPI）
    ├── app/
    │   ├── main.py          # 应用入口、CORS、统一错误结构
    │   └── auth.py          # 登录 / 本人信息 / 席位
    ├── requirements.txt
    └── test_smoke.py        # 后端自测
```

## 三、本地运行

### 前端
```bash
cd web
npm install
npm run dev      # 默认 http://localhost:5173
npm run build    # 生产构建
```

Mock 与真实后端切换：
- `.env.development` 中 `VITE_USE_MOCK=true`（默认）：前端使用内置 Mock 数据，无需后端即可演示。
- 联调时改为 `false`，请求经 Vite 代理转发到 `http://127.0.0.1:8000`（见 `vite.config.js`；`/api` 已开启 `ws: true`，同时转发 `/api/v1/ws/*` 的 WebSocket 升级请求）。

构建与预览：

```bash
npm run build        # 生产包，VITE_USE_MOCK=false，必须连后端
npm run build:demo   # 演示包，VITE_USE_MOCK=true，可直接静态托管
npm run preview      # 预览当前构建产物（默认 4173）
```

> 注意：`npm run build` 产物默认关闭 Mock，直接静态打开会停在登录页（`/auth/me` 请求不到后端）。只想看界面请用 `npm run build:demo`。

### 后端（副责部分）
```bash
cd server
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 后端自测
```bash
cd server
python test_smoke.py
```

## 四、接口对接要点（对齐 docs/api.md）
- 基础路径 `/api/v1`；认证头 `Authorization: Bearer <token>`。
- 金额、价格一律为整数（单位：分），前端展示层通过 `utils/format.js` 换算为元。
- 统一返回 `{ code, message, data }`，`code === 0` 为成功。
- WebSocket 频道：`game`、`me` 已在布局层接入；行情 `tick`、`news`、`ranking` 频道按页面需要再订阅。
- 行情订阅消息：`{ "type": "subscribe", "data": { "symbols": ["600030"] } }`。

## 五、边界说明
- 行情回放、交易撮合、结算、排行榜计算、管理员后台等后端职责归对应分支，本分支不越界实现。
- 前端 Mock 数据仅用于本地演示，字段命名严格按契约；联调时以 `docs/api.md` 为准。

## 六、自测清单- 前端生产构建：`npm run build` 通过，无编译错误。
- 后端自测：`python test_smoke.py` 通过（登录 / 本人信息 / 席位 / 未登录拦截）。
- 页面走查：登录、大厅、交易、持仓/委托/成交、盲盒、新闻、资产曲线均可正常渲染，浏览器控制台无报错。
- 前端校验：停牌/不可交易标的禁用下单；数量校验整手；价格与数量为空时拦截并提示；撤单失败有错误提示。
- 健壮性：各数据加载接口均有异常兜底，单点请求失败不会导致页面白屏；图表随窗口尺寸自适应。

## 七、本次修复记录（2026-12-01）

| # | 问题 | 修复 |
| --- | --- | --- |
| 1 | /api/v1/ws/* 未走代理升级，联调连不上 | ite.config.js 的 /api 代理补 ws: true |
| 2 | K 线 Y 轴用「分」，与行情/下单的「元」不一致 | 渲染时统一换算为元，tooltip 展示开/收/高/低 |
| 3 | Mock K 线是 6 月起的日线，与当前回合日期不符 | 改为 2015-06-15 当日 09:30 起的分钟线，横轴显示时分 |
| 4 | 网络异常时 /auth/me 失败会清 token 踢回登录页 | 仅 401 才退出登录，其他错误提示后继续 |
| 5 | 
pm run build 产物静态打开必停在登录页 | 新增 `npm run build:demo` 并在 README 说明 |
| 6 | 排行榜看不出「我」 | 当前选手行高亮 + 「我」标签，排行榜 5 秒刷新 |
| 7 | 涨跌额没有货币单位与正负号 | 新增 `fmtSignedYuan`，统一为 `+¥0.30` / `-¥0.25` |
| 8 | 盲盒页信息偏少、留白多 | 补充盲盒规则说明区 |
| 9 | 连接状态赋值写法晦涩 | 改为显式 `appState.conn` 读写 |

