# 漏停复议与补讲

主持在 `POST /rounds` 的原请求上可加 `appeal_seat`，取 `A` 或 `B`，指定本场唯一可登记复议的席。资格随发行冻结，现场凭本站装载件辨明。省略时按普通场发行。仍可按原场号复领已冻结发行，原发行及旧册照常读回。受理原件沿用 README 的受信场务约定，场务通过 JSON HTTP 转交完整原件。

## 办理入口

下表中各 `operation_id` 为调用方的非空字符串。`registration` 和 `ruling` 是服务给出的可转交 JSON 对象，按原样提交。案号 `appeal_id` 可直接作为查询路径的一段。新增写入口首办成功返回 200，办理成功后同入口、同号同参复领原响应。成功号改参返回 409，待办、格式错误或拒绝办理的请求尚未办成。

| 入口 | 请求字段 | 成功可见内容 |
| --- | --- | --- |
| 席端 `POST /timing-appeals/register` | `round_id`、`completion_id`、`stop_receipt_id`、`operation_id`。结段号取自 `/finish` 的 `completion.completion_id`，停表号取自 `/clock` 的 `receipt_id`。 | `appeal_id`、`mode`、`registration`。登记件能辨明场、发行、席、段及所依据的原结段和停表。 |
| 裁判 `POST /timing-appeals/rule` | `registration`、`operation_id`、`verdict`。核准用 `approve` 并给整数 `corrected_end`。驳回用 `reject` 并给非空 `reason`。 | `appeal_id`、`ruling`、`deducted_seconds`。裁定件对应本案及原依据，驳回的扣秒为零。 |
| 席端 `POST /timing-appeals/apply` | `ruling`、`operation_id`。 | `appeal_id` 和首次落席的 `status`，取 `rejected`、`record_only` 或 `supplement_available`。|
| 席端 `POST /timing-appeals/supplement` | `appeal_id`、`operation_id`、`action`，动作为 `start` 或 `stop`。 | `appeal_id` 和 `receipt`。实补原执标明案、站、动作、办理号和受理拍 `tick`，含累计 `elapsed` 与 `interval`。开表原执的 `interval` 为 `null`，停表原执给出半开区间的两个端点。 |
| 两端 `GET /timing-appeals/{id}` | 路径中的案号。 | `appeal_id`、`status` 及本端已有原件。席端待裁、可补和正在补讲分别为 `waiting_ruling`、`supplement_available`、`supplement_running`，返回 202。终局 `rejected`、`record_only`、`supplemented` 返回 200。裁判端有原裁定时返回 200 和 `ruling`，可查其已知办理信息。查询只读。 |

## 计时与核收

只收已结段的倒数第二段，且其末次实际停表的非空有效区间耗尽该原段时限。自动到额后直接结段而从未交来末次实停的情形无复议资格。登记须早于次段首次成功开表和结段。同场仅有一次登记和一次裁定。更正终拍可取该有效区间的起拍，须小于原终拍。扣秒为原终拍减更正终拍。

全服务采用一种 `mode`。`reserve` 表示登记后暂缓次段首次开表，裁定驳回后可开，裁定核准后等补讲结清才可开。`at_receipt` 表示待裁期间可正常开次段。核准落席时，次段只要曾成功开表，即使已停，也只更正旧账。核准件抵达席端才可兑现补讲权。先后以本站实际受理为准，同拍亦然。持有对应裁定件时，裁判端停机也可落席和补讲。

### 统一口径

- 一套服务在同一发行周期内只采用一种 `mode`，登记件回显该值。默认口径为 `reserve`；部署时可用环境变量 `QINGYU_APPEAL_MODE=at_receipt` 切换为 `at_receipt`，缺省或非法值一律回落到 `reserve`。
- 写入口首办成功返回 200，同入口、同案号同参重开复领原响应；成功号改参或业务冲突（串件、无资格、受保护首开、伪增实补等）返回 409；待办的只读查询与受保护的次段结段返回 202；新增入口的未知引用返回 404；字段不合法返回 422。
- 席端状态机为 `waiting_ruling →（rejected | record_only | supplement_available）→ supplement_running → supplemented`；前三种待办态的 `GET` 为 202，终局 `rejected`、`record_only`、`supplemented` 为 200。
- 裁判台与席端各自持久化，凭可转交的 `registration`、`ruling` 原件对账；服务重开沿用原库，已办办理按号复领。

补讲按本站受理拍计一个半开区间，到额即停止计秒，以一次成功停表结清。提早停只计实讲，同拍启停计零秒。复议等裁定、等开补讲或等补讲停表时，原 `/finish` 的次段首次结段返回 202 并说明欠项。受保护的次段首次开表、无资格补讲、串件及其他业务冲突返回 409。新增入口的未知引用返回 404，字段不合法返回 422。

结清案件随原 `/finish` 的末段 `report` 给出 `appeal`，至少含 `appeal_id`、`registration`、`ruling`、首次落席完整响应 `application` 和有序 `supplement_receipts`。无实补时该列表为空。席报须能核实落席和次段首开的先后，原段证据仍以原格式提供。`POST /seat-reports` 对应本台裁定核收。已裁定案件缺附项、错用原执、伪增实补或与次段首开矛盾的席报返回 409。正式旧段秒数为原段秒数减核准扣秒加实补秒数。次段照原计时。`POST /volumes` 仍等两席核齐，封册在原段 `sources[seat][segment_id].appeal` 留同案经过核实的证据，原段 `completion` 和 `receipts` 保留。普通席报及无复议的赛册仍用原格式。

## 请求样例

甲的 P 限 5 秒，Q 限 6 秒，乙也有名为 P 的段。甲在拍 0 开 P，拍 8 停表并结段，原实计 [0,5)。裁判核准终拍为 3。拍 9 落席，裁判停机后本站仍可在拍 10 开补讲、拍 15 停，实际补讲为 [10,12)。Q 在拍 16 至 19 实计 3 秒。册中甲的正式时间为 P 5 秒、Q 3 秒，能读回旧段原据及两秒补讲的独立原执。

若改为拍 10 请求开 Q、拍 11 核准落席，`reserve` 下该次首开请求冲突，落席后可补讲。`at_receipt` 下首开成立，旧段正式计 3 秒且无补讲，拍 13 停 Q 后 Q 实计 3 秒。驳回时 P 仍计原来的 5 秒，Q 依法完成。只有一席核收时仍能查到欠席，补齐后可按册号查原件。

## 本地运行

`.pointwise-runtime.json` 登记运行入口，当前 `verify` 跑完整原回归并串联四场复议 HTTP 演练（`verify_appeals.py`），`demo` 先跑普通 Q17 再跑全部复议演练（`run_appeal_demos.py`），两者任一失败都以非零退出码上报，原 `check_project.py` 与 `demo.py` 入口仍可单独使用。`python3 -B appeal_demo.py baseline` 可用现有服务走完 P、Q 和封册。功能就绪后，`python3 -B appeal_demo.py early`、`python3 -B appeal_demo.py ordered` 和 `python3 -B appeal_demo.py rejected` 通过真实 HTTP 核对复议。将新业务核验和实际演示接入现有运行清单，原回归入口继续可用。
