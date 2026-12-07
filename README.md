# 排面 · 多桌筵席宴牌跨场地错放复核

东园宴务组每天为青玉厅和松宴厅准备多桌活动。两厅会沿用 A-01 座码，纸质座次稿经常修订，移牌后旧巡查表容易被误用。本服务保存每版座次、按实物编号录厅和座码，用历史离线布置公告辅助筛查错厅，按当前两厅巡查签开放。演示使用虚构称谓和座次。

| 角色 | 业务权限 |
|---|---|
| admin | 激活座次修订和签开厅 |
| operator | 录临牌、实际摆位、异动及厅巡查，提交复核 |
| viewer | 读布局、当前待办和开放单 |

## 当班操作

1. 16:00 值班查 `DY-EVENING` 的厅桌布局。青玉厅和松宴厅各有 `A-01`。
2. 16:10 管理员导入座次稿第一版，青玉厅为迎宾主桌，松宴厅为志愿后勤。
3. 16:15 登记两块实物宴牌，在松宴厅发现迎宾主桌牌也放到了 A-01。
4. 16:20 提交历史公告文本复核，模型建议青玉厅，实际巡查以座次稿为据。
5. 16:23 更正牌位后，两厅分别完成第一版的巡查。
6. 16:25 收到第二版座次，迎宾牌换到青玉厅 A-02。第一版巡查失效。
7. 16:30 重新摆牌并提交双方厅巡查，签开放。开厅单保存两张巡单和对应摆位指纹。

初始化预置两个厅、复用的座号和八条历史公告。宴席稿与实物操作由 API 录入。

## 逐桌开席（厅-桌-座复合身份）

两厅各两张桌，桌号在厅间重复，桌内座号在同厅不同桌之间也重复，因此座位身份是
`(hall, table, seat)` 三元组，不能只按“厅 + 座号”核对——同厅另一桌的同号位不能顶替。
预置布局在青玉厅 `JADE`、松宴厅 `PINE` 下各有 `JIA`（甲桌，座 `01/02/03`）与
`YI`（乙桌，座 `01/02`），并保留演示用的 `A/B` 桌与 `A-01` 座码。

当班布置复核入口逐桌核对（`GET /banquets/{code}/table-reviews` 一次返回当前稿全部桌，
或 `GET /banquets/{code}/halls/{hall}/tables/{table}/review?edition=` 单桌）：

- 本桌的**桌牌**（`POST /banquets/{code}/table-placards` 登记，`kind='table'`）必须有
  最新观察落在同一 `(hall, table)`；
- 座次稿中本桌每位客人的**宴牌**（`POST /banquets/{code}/placards` +
  `POST /placards/{code}/sightings`）必须逐人落在同一 `(hall, table, seat)`；
- 牌在别桌（同厅同座号也算）或别厅，该桌 `complete=false` 并给出
  `wrong_hall / wrong_table / wrong_seat` 原因；现场位于本桌但归属别桌/别厅的牌列在
  `strays`，只提示错放，不替代本桌牌面。

核对齐全后由 admin 逐桌签发开席单：

```sh
curl -X POST "$API/banquets/DY-EVENING/halls/JADE/tables/JIA/opening" \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"edition":1,"order_ref":"OPEN-JADE-JIA-V1"}'
```

- 开席单 `table_openings` 冻结所据座次稿（`edition`、`source_ref`、该桌名单与
  `roster_sha256`）和当时摆位（相关牌面最新位置、桌内在场牌、`placement_sha256` 与
  单调 `placement_watermark`，完整内容在 `snapshot`）。
- 按厅桌回查：`GET /banquets/{code}/halls/{hall}/tables/{table}/opening`
  （返回最新单 `opening` 与历史 `orders`）；事件级清单 `GET /banquets/{code}/openings`；
  按单号 `GET /banquets/{code}/table-openings/{id}`。
- 每张单的 `valid` 在读取时按当前状态推导：`active_edition` 变化返回
  `edition_changed`；该桌牌面出现新观察或位置变化返回 `placement_changed`。
  稿或摆位一变，旧单即不能再当开席凭据，需重新核对并签新单；旧单保留可回查。
- 同一桌在同一稿、同一摆位状态下重试（同 `order_ref` 或换 ref）只返回原单
  （`200 {"created": false}`），不重复开单；状态唯一索引与并发兜底保证一桌同时至多一张
  有效单。
- 临近开席导入晚到换桌稿（`POST /banquets/{code}/roster-editions`，带
  `previous_edition` 乐观版本）后，旧单全部自动失效；客人座位条按原稿发出时，新稿复核
  会以 `wrong_seat` 拦住签开，直到按新稿重新录摆位。
- 路径别名：`.../tables/{table}/check|verify`、`.../open`、
  `/banquets/{code}/tables/{hall}/{table}/review|opening`、
  `/banquets/{code}/tables/{table}/opening?hall=`、集合式
  `POST /banquets/{code}/table-openings`（body 含 `hall/table`）。
  桌与座的录入支持 `table` / `table_code` / `table_name`（桌号或中文桌名）字段。
- 新桌布局可由 operator/admin 用 `POST /banquets/{code}/tables` 登记
  `{hall, table, table_name?, seats[]}`；既有 `A-01` 式“厅+座”旧契约与厅巡查、
  事件级 `/opening` 开厅流程保持可用。

## 运行

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

地址用 `docker compose port gateway 80` 查，访问 `GET /health` 和 `GET /openapi.json`。 `POST /auth/login` 收 `username`、`password`；后续请求带 Bearer Token。默认账号 `admin`、`operator`、`viewer`，密码分别为 `admin-wangxu-demo`、`operator-wangxu-demo`、`viewer-wangxu-demo`。

- `GET /banquets/DY-EVENING` 查看厅布置、巡查、事件开放状态与各桌最新开席单。
- `POST /banquets/DY-EVENING/roster-editions` 录座次稿并携带其期望原版本（座次可带 `table`/`table_code`/`table_name`）。
- 值班员走 `/banquets/{code}/placards`、`/placards/{code}/sightings` 和 `/placards/{code}/hall-reviews` 写牌和提交文本复核；桌牌用 `/banquets/{code}/table-placards`，新桌座点用 `/banquets/{code}/tables`。
- `GET /banquets/{code}/floor` 对比现状与当前稿，`POST /banquets/{code}/halls/{hall}/sweeps` 各自巡查，管理员用 `/banquets/{code}/opening` 签发整厅开放。
- 逐桌流程：`GET /banquets/{code}/table-reviews`（或 `.../tables/{table}/review`）核对，管理员 `POST .../tables/{table}/opening` 逐桌签开，`GET .../tables/{table}/opening` 按厅桌回查开席单及其失效状态。

| 组件 | 用途 |
|---|---|
| Python 3.12 / FastAPI | 宴务、权限和开放接口 |
| scikit-learn | 字符 n-gram TF-IDF、ComplementNB |
| PostgreSQL | 坐席、版本、实物、巡单与签发 |
| Redis | worker 心跳 |
| Nginx | HTTP 网关 |
| Docker Compose | 服务隔离及健康检查 |

`.env.example` 提供端口、数据库、JWT 和种子控制。初次可设置 `DEMO_ADMIN_PASSWORD`、`DEMO_OPERATOR_PASSWORD`、`DEMO_VIEWER_PASSWORD`，关闭样例用 `SEED_DEMO=false`。本机安装 `backend/requirements.txt`，配置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，运行 `uvicorn main:app` 和独立 `python -m core.queue_worker`。

## 模型和实现

将各厅历史布置公告及当前称谓向量化，使用字符 2 至 4 gram 和次线性词频的 TF-IDF。ComplementNB 按其他类别的特征计数估计类别倾向，返回各厅候选分数及训练摘要。每厅三条有效样例是最低要求。无已知词或头名分数低于 0.58 只保留候选列表。开放看实物位置与座次稿，并核对每厅当前巡查指纹。

`backend/domain/` 含宴席、座次、实物宴牌、巡查和开厅模块。 `backend/migrations/` 定义实体和复合外键，`backend/core/` 提供基础设施。当前牌位状态 `CardStatus` 见 `domain/contracts.py` 与 `domain/floor_state.py`。MIT License，见 [LICENSE](LICENSE)。

## 目录结构

```text
├── backend/                    FastAPI 应用、业务处理和后台任务
│   ├── main.py                 应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile              构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt        Python 依赖清单
│   ├── core/                   运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py           读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py      登录和身份查询接口
│   │   ├── jobs.py             后台任务入队与状态查询
│   │   └── queue_worker.py     从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/                 宴席场地、改版座次、宴牌错位筛查和开场签认
│   │   ├── routes.py           业务 API 的路由入口
│   │   ├── roster_editions.py  登记带版本的纸质座次清单
│   │   ├── hall_text_model.py  基于历史布置文字辅助筛查错厅
│   │   ├── hall_sweeps.py      保存宴会厅的现场巡查记录
│   │   ├── door_opening.py     核对巡查状态并签发开放记录
│   │   ├── tasks.py            为 worker 注册本项目的异步任务
│   │   └── seed.py             准备业务演示数据
│   ├── migrations/             按编号执行的 PostgreSQL 迁移，覆盖厅桌布局、座次宴牌和开场记录
│   │   └── 001_core.sql        创建账号、审计事件和任务队列表
│   └── scripts/                演示环境初始化命令
│       └── seed_demo.py        初始化演示账号并导入业务样例
├── gateway/                    Nginx 网关配置
│   └── default.conf            转发 HTTP 请求到 API，并限制登录频率
├── .env.example                本地启动所需的环境变量示例
└── docker-compose.yml          编排网关、API、worker、PostgreSQL 与 Redis
```
