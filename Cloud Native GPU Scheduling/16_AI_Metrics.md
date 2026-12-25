# 16 AI 平台专项监控

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./15_Observability.md) · [下一章](./17_K8s_Development.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [面试案例与验收](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. GPU 利用率](#topic-1)
- [2. GPU 显存使用率](#topic-2)
- [3. GPU 温度与功耗](#topic-3)
- [4. GPU 空闲率](#topic-4)
- [5. 任务排队时间](#topic-5)
- [6. 训练任务成功率](#topic-6)
- [7. 推理请求延迟](#topic-7)
- [8. Tokens/s](#topic-8)
- [9. GPU 小时与资源成本统计](#topic-9)

</details>

**先学会读百分位与目标。** 将 100 条延迟从小到大排好，按最近秩方法，P95 就是第 95 条的延迟。不同系统的插值和直方图估算可能略有差异。SLO 是明确的服务水平目标，例如“五分钟内至少 95% 的有效请求在一秒内完成”。还必须说明错误和超时是否计入分母。指标合同把名称、单位、对象、时间窗、分母和缺失值规则写在一起。

**学习目标** 为 AI 算力平台写出可验证的指标合同，区分分配、使用、产出和费用。给定任务事件、GPU 遥测和推理请求数据，能解释口径、核对异常以及做容量和成本决策。

**读法** 先从 [第一课](./starter/README.md) 区分模型预测的 11 ms 与实际测出来的请求耗时。读 1～4 节时把设备是否被分配、是否在忙、是否产生有效结果分别写成三列。读 5～8 节先用纸笔算时间、比例和分母，再用 [15 的查询与监控实验](./15_Observability.md) 接入数据。最后做 9 节和本章两项 Python 练习，从事件回放走到账单与扩缩决策，无需 GPU。

## 核心知识

<a id="topic-1"></a>

### 1. GPU 利用率

GPU 在一段时间内可能计算、等待或搬运数据。用率可以有不同口径，最常见的设备活动率描述采样期间里 GPU 是否经常在做工作。它回答有多少时间出现了工作，没有同时回答每个计算单元有多忙、做的是有效训练还是重复计算。业务人更关心每分钟成功训练多少样本、每秒返回多少符合 SLO 的 token，工程师要把两种信号对齐。

例如同一模型 GPU 活动率从 60% 到 85%，而每秒样本从 800 降到 650。先确认 batch、数据和采样范围相同，再比较 rank 通信、数据加载、训练步失败与重算。用率上升可能来自反复执行无产出的步骤。反过来，分配了 8 卡只能看到 7 卡时，面板中的池平均少了一台；先标覆盖率和设备 UUID，再判断那个未观测设备的工作情况。节省资源的决策还要看峰值和排队，不能由设备活动率单独决定。

“GPU 利用率”先定义采集字段和单位。常见设备利用率表示采样期内执行 GPU 工作的时间比例。某些 profiling 指标衡量 SM 活跃、Tensor Core 活动或内存访问。忙碌时间比例高只表示设备常有工作，进一步结合每步时间、实际训练样本/s、模型输出 token/s、SM 执行和访存指标评估效率。设备空闲能由数据加载、CPU 分词、通信等待、入队不足等造成。

以 8 卡训练为例，平均设备利用率 87% 时仍可能有一张卡只到 25%。在同步训练中，余下 rank 在集合操作上等待慢 rank。看每卡活动与每 rank 步时，用 P50/P95 或 max-min 找偏差，再与 CPU、网络、数据 shard、拓扑和 GPU 时钟对照。记录缺失或不支持的设备、采样间隔和标签范围。窗口跨越 Job 轮换时，按分配区间关联设备 UUID 和任务 attempt。

<a id="topic-2"></a>

### 2. GPU 显存使用率

显存类似 GPU 旁边的工作台。模型权重占固定的一部分，每条请求的缓存、计算临时数据和框架留作重用的空闲块占另一部分。显存占了很多不说明 GPU 正在大算，计算忙也不必正好占满显存。不同命令显示框架张量、分配器预留或整张卡显存，想比较两个数前先确认读它们的层和分母。

例如 24 GiB 卡训练完成一轮后设备显示 20 GiB 已用，PyTorch 报当前张量 14 GiB、预留 18 GiB。现有数据支持“分配器里有一些余量”，约 2 GiB 来自其余设备使用者或运行时开销的可能性也需查证。把 batch 加倍后 OOM，不能单从两次采样的平均推出峰值；保存失败时刻、请求长度、每进程显存、框架的峰值和错误信息。生产要给模型加载、长序列和通信工作区留余量，按卡型和切片粒度独立设阈值。

遥测的 used framebuffer 常表示驱动层已占用的设备显存。框架可能把已释放张量的内存留作缓存，模型引擎可能预留一个 KV 池。比较设备读数、框架 allocated/reserved、引擎 KV 占用率与请求长度变化。MAT 乘、CUDA graph、通信与图编译也可能引发瞬时峰值，低频采样可能漏掉。

对同一资源粒度计算 used / 穿透同一粒度的 capacity。前 40 GiB 卡用了 20 GiB，后 80 GiB 卡用了 60 GiB。平均设备比率为 62.5%，按总容量加权比率为 80 ÷ 120 ≈ 66.7%。前者适合描述一台典型设备，后者适合描述整个资源池的总量。MIG 实例和物理卡分别统计，实例 capacity 由配置决定。

<a id="topic-3"></a>

### 3. GPU 温度与功耗

功耗是每时刻消耗能源的速率，瓦数大时同样运行一分钟会耗掉更多电。温度是设备当前热状态，受到功耗、散热和机房情况共同影响。设备可因功率上限或温度改变时钟；同样观察到频率下降，可能是负载阶段变化。排错按同一节点上负载相似的时段，比对温度、功耗、时钟和实际产出。

设一张卡在训练中由 250 W 升到 270 W，温度上升 12°C，稳定样本吞吐下降 15%。先查时钟和可见的限制原因，再核对训练数据、batch 和散热。热机柜里同一排卡同时下降会支持设施相关假设，只有一个 rank 下降需排除盘和网络。节能试验固定任务目标，减少 5% 功率若延长时间 10%，粗略总能耗会增加约 4.5%。看能耗/成功产出和恢复时间，比只设一个低瓦数更有参考价值。

监控功耗应结合功率上限、核心或显存时钟、温度和启动阶段。训练从加载权重进入稳定计算后，功耗和吞吐理应一起变化。若同一模型、batch 与数据量下吞吐下滑，温度显著变高且时钟下降，再检查硬件暴露的限频原因。若功耗下降且 I/O wait 抬高，更可能是前端供数或同步热点。

在稳定窗口整合功率随时间的积分，换算瓦时。两张卡各平均 220 W，持续 30 分钟，GPU 电能合计约 220 Wh，约 0.22 kWh。机柜电能另含主机、网络和制冷，成本归集需写明使用设备估计值还是计量表。功耗采样缺口单独标注，避免当作零功耗。

<a id="topic-4"></a>

### 4. GPU 空闲率

先用时间线区分三个画面。A 卡没人用也没分配，是池里的空余。B 卡已给某任务，但长时间等数据，是已分配空闲。C 卡没有回报指标，状态未知。只将测得的空闲分钟纳入特定统计，避免把坏采集器解释成可回收容量。还要先约定阈值和持续窗口，例如小于 5% 且六个连续有效采样点。启动和检查点也会短暂空闲。

例如一张卡留作低延迟推理热实例，半小时里没有请求，但收到请求便无需重新读模型。把它收回能提高池利用率，却会增加冷启动时间。评审分别列出保留的成本、缺卡时新增任务等待和重新加载后的 SLO。若一个已占卡训练批次经常卡在 I/O，先确认持续时间和对应步骤，再尝试修复数据供给或让调度器把资源还给池。作业结束与物理设备回收还须使用状态事件确认。

制定可落地的空闲定义。例如，设备在已分配期间连续 5 分钟 GPU 活动低于 5%，且期间样本覆盖充分，则该时段计入已分配空闲。未分配时段记录为供给空闲。各资源池分别标出已分配忙碌、已分配空闲、未分配与遥测缺失四条时间序列。MIG 或共享资源按约定的实例或权重统计。

例：10 卡时观测中，2 卡时数据缺失，4 卡时未分配，已分配且可观测为 4 卡时，其中空闲 1 卡时。已分配空闲率为 25%，遥测覆盖为 80%。若需要全池闲置率，明确是否将未分配 4 卡时计入、是否仅以已观测 8 卡时为分母。夜间等待、模型常驻、启动阶段、共享承诺预留意味着低利用率可能符合设计。回收资源时量化再次加载和等待影响。

<a id="topic-5"></a>

### 5. 任务排队时间

“提交”通常是用户点按钮，平台也许还要验权、检查配额、排队、拿到节点、下载镜像才开始运行。将这条线拆开是因为不同团队能修不同的问题。队列长可能是公平策略、预算、特定卡型或要求多卡同节点；启动长可能来自下载、挂载或驱动。统一时钟与阶段开始的来源，再给每个区间定义代码和报表。

例如 10:00:00 提交，10:00:05 入队，10:05:05 准入，10:05:35 调度，10:06:50 开始运行。队列恰好 300 秒，准入后启动 105 秒。若某天已准入的 P95 看似更好，但四个分布式训练仍没有结束等待，这四个作业不会出现在已准入样本。再看等待年龄、取消率和任务规模，画出最老任务时间。比较两次调度策略时固定同批请求、相同硬件可用性与统计窗口，避免把较重任务存住后只给成功组算改善。

至少记录 `submitted_at`、`queued_at`、`admitted_at`、`scheduled_at`、`resources_bound_at`、`started_at`、`finished_at`。不同平台可以跳过某阶段，建议把定义写在事件 schema 中，以控制面实际事件和同一时钟基准计时。排队等待用 admitted_at - queued_at，启动耗时折成调度与拉取准备，长分布按优先级、池和请求规模分组。

完成准入样本的尾延迟会漏掉仍在队列里的任务。同步监控 pending counts、oldest waiting age、等待超过目标的数量和取消率。若 P95 准入时间回落但最老任务等待增加，检查小任务通过造成的选择偏差。核对配额、公平策略与拓扑碎片后，才归因为卡不够。按逻辑任务和 attempt 两种视角区分多次排队。

<a id="topic-6"></a>

### 6. 训练任务成功率

用户要的是“一次想训练的任务最后成功了没”，工程侧还会看为这一次用了多少次尝试。一个 job 可能跑三回，第一次节点中断、第二次 OOM、第三次完成。它对业务是一个成功任务，对底层运行是两次失败和一次成功，还消耗了额外的 GPU 小时。把逻辑任务 ID、attempt 编号、终态和失败类型落到可核对的事件，报告分母才清楚。

例子是上午提交 100 个任务。80 成功、10 失败、5 取消、5 还在运行。排除取消和运行，要明确这是当前终态样本中的 80/90≈88.9%；若业务衡量提交后两小时内拿到结果，尚未完成者仍会影响达标率。对“平台成功率下降”调查时，先比较提交验权和运行失败的来源，找出集中于哪个池、镜像或数据版本，用一次稳定任务对照。取消、可重试和用户数据错误不要合成一个无从行动的失败类别。

提交结果、运行尝试与逻辑任务三个分母回答不同问题。平台接单成功率反映 API 可用性；每 attempt 成功率看执行稳定性；逻辑任务成功率看重试后最终结果。定义窗口为终态完成队列或提交 cohort，并显式标出取消、进行中和超时的分类。队列始终堆积时，只按已完成任务计算会低估未完成影响。

若过去 1 小时 18 个任务成功、2 个失败、3 个取消，排除取消后逻辑任务成功率 90%。其中成功任务中 5 个曾失败后重试，attempt 失败数至少 7。对用户统计前者，对集群稳定性和费用分析另看后者。失败原因保留稳定枚举，例如镜像、数据、基础设施、用户代码、超配额和超时。保存原始退出和对象事件供追溯。

<a id="topic-7"></a>

### 7. 推理请求延迟

延迟可以指等待第一段内容，也可以指等到完整结果。模型使用场景不同，用户容忍度不同。交互聊天通常在意快速出现内容和后续连贯，离线批调用更关心按时完成。给每个路径定义从哪里起算、什么时候完成和失败如何归类。客户端、中间网关、引擎都有计时，将它们分开能避免把外部网络问题误改成模型问题。

例如上午收到 100 条请求，90 条在 0.3 秒内完成，另外 10 条皆 30 秒超时。只算完成请求会得到很漂亮的 P95，而 10% 用户已收到超时，应该进 SLO 分母。若 p95 周期性上升，按模型、请求长度、短长输出、路由版本及 warm/cold 对照。动态限流后可能少接较长请求，成功样本变快却未真正提高用户总体体验。看排队、执行和送达的同时校验拒绝、取消、截断、总到达数。

用用户边界定义客户端 TTFT、完整响应 E2E，组合源侧队列、处理与通信段。以 route 和模型版本做隔离，按输入输出 token 范围聚合，桶边界贴近 SLO。比较分位前首先检查超时、客户端取消、响应截断和采集缺口。HTTP 200 的流可以中断，应用应提供流成功终止的指标。

| 临时观测 | 对照 | 常见解释 |
| --- | --- | --- |
| P95 TTFT 涨，TPOT 基本不变 | 等待、长 prompt 比例、网关和入口限额 | 排队、prefill 或输出缓冲 |
| TPOT 涨，TTFT 基本不变 | 活跃 seq、KV 占用、通信与显存带宽 | decode 阶段竞争或上下文变长 |
| 两者都涨，吞吐不再增加 | 请求率、缓存换出、超时与排队长度 | 饱和后排队和执行相互挤压 |
| 成功样本延迟看似变好，失败率变高 | 对照 timeout/cancel 与用户侧探测 | 最慢样本在完成分布中缺失 |

<a id="topic-8"></a>

### 8. Tokens/s

用“每秒写几个 token”来量速度时，先说是谁的速度。单条回复首末相隔 2 秒生成 101 个 token，首个以后平均约 50 token/s。多会话同时服务时，一个副本墙钟 2 秒共生成 400 个 token，总输出为 200 token/s。再汇总若干副本时确认它们观测的时间窗一致。单条慢和总产出高可以共存，不能拿总数直接承诺单个用户的体验。

计数器还要描述何时增长、数的是生成还是成功送达。若用户 4 秒取消，服务背后继续算了 50 token，这些计算产生资源消耗但未送到客户端。记录输入、输出、被取消输出、满足目标的输出及对应请求数。先固定分词器、模型、流量组合与生成上限，减少换模型后 token 长度改变的干扰。训练用样本/s、推理用 token/s 时同样要一起记录成功质量和成本窗口。为图表和报表加上同一指标口径与窗口说明。

区分总输出 token/s、输入 token/s、单序列有效速率和 SLO 下吞吐。使用 counter 时按单序列求 rate 后分模型和实例聚合；进程重启、计数器是否只在请求完成后更新、token 是生成还是最终返回等都会影响读数。streaming 用户可能断连，引擎计算量和实际发送量适合分开计费与分析。

例：60 秒生成 12,000 token，总量 200 token/s。若其中只有 9,000 token 来源于满足 SLO 的请求，有效输出量为 150 token/s；同时报告 SLO 达标请求/秒。用同一 tokenizer 和模型计量，跨模型比较时明确 token 粒度差异。归因时记录输入长度、输出长度、缓存命中和有效请求数。

<a id="topic-9"></a>

### 9. GPU 小时与资源成本统计

卡小时把“独占多少张卡”和“用多久”乘起来。4 张卡占用 30 分钟等于 2 卡小时。它不要求在这 30 分钟里一直忙。费用再乘合同约定的单价；同一任务跨费率、区域或账期要先按时间区间拆分。用于排队的承诺和设备已被绑定得出的账单，也要分别记录。出账时保留原始 allocation ID、事件时间和价格版本，便于复查。

例子是一次工作用了 2 张卡 45 分钟，前 15 分钟 8 元/卡小时，后 30 分钟 12 元/卡小时。前段 0.5 卡小时计 4 元，后段 1 卡小时计 12 元，共 16 元。若重复收到释放事件，去重后价格不变，不应减两次。账单与大盘对不上时先看 UTC 窗口、计费起点、价格有效区间和卡型，再查分配重叠与丢失。优化时保留每次成功训练或单百万达标 token 的成本，能看出重算和过载损失。另把网络、存储与平台开销列出，比较全成本时不要漏掉。

卡时量按“卡数 × 分配持续小时”对区间求和。数据至少包含租户、逻辑任务、attempt、资源类型、物理设备或可追溯分配 ID、开始与结束。分配区间和 GPU 活动窗口是两类合同。成本按型号、区域、时间和共享规则映射单价；用固定小数精度保存金额，说明舍入在账单汇总阶段还是账单行阶段实施。

| 名词 | 口径示例 |
| --- | --- |
| 分配卡时 | 实际占用或保留资源的卡小时，按货币账期与时区拆分 |
| 活动卡时 | 可观测的分配期间，将 GPU 活动比例按时间积分 |
| 成本 | 分配卡时 × 区间单价，另计 CPU、存储、网络或平台管理分摊 |
| 任务单位成本 | 同类最终成功任务的归集成本 ÷ 成功产出，包含按策略分摊的失败重试 |
| 共享计费 | 按实例、分配份额或约定基准，另展示物理成本与分摊差额 |

以半开区间 `[start, end)` 避免边界双计。价目或账期切换时拆段。重复交付按事件 ID 幂等去重；发现同一 ID 内容不同需隔离并调查。迟到事件应按账期状态补差或重开账单，保留原始事件和调价版本。用资源池物理容量约束检查账本。例如 8 卡设备 1 小时内独占分配总量最多 8 卡时，超过时先查区间重叠与重复消费。

## 指标合同与查询样例

先定义上报的一份观测合同。以下指标名为自建示例，与框架的实际指标经过映射后再使用。

| 信号 | 类型与标签 | 单位与起点 |
| --- | --- | --- |
| `train_queue_wait_seconds_bucket` | Histogram，pool/priority/le | 入队到准入，秒 |
| `train_oldest_queued_age_seconds` | Gauge，pool/priority | 当前最老未准入任务等待秒数 |
| `train_jobs_terminal_total` | Counter，pool/outcome | 每个逻辑任务最终只上报一次 |
| `infer_eligible_total` / `infer_slo_good_total` | Counter，service/model | 前者包含可归责超时等有效请求，后者为满足目标的成功请求 |
| `infer_output_tokens_total` | Counter，service/model | 生成端实测 token，按成功、失败或中断分类可使用有界 outcome |
| `gpu_allocated_seconds_total` | Counter，pool/sku | 按分配区间累积 GPU 秒；账本另存事件和价目 |

~~~promql
histogram_quantile(0.95,
  sum by (pool, le) (rate(train_queue_wait_seconds_bucket[30m]))
)

sum by (service, model) (rate(infer_slo_good_total[5m]))
/
sum by (service, model) (rate(infer_eligible_total[5m]))

sum by (model) (rate(infer_output_tokens_total[5m]))
~~~

第一条只覆盖已准入样本，应同图观察队首等待时间。第二条分母为零时报告无事件，并保留事件数量。对 SLO 99% 的服务，若 5 分钟内良好率是 95%，该窗口的错误预算消耗速率为 `(1−0.95)/(1−0.99)=5` 倍。生产告警可组合短窗和长窗，并结合最小请求量，减少偶发单请求中断触发高优先级告警。账单从持久化原始事件重建，仪表板计数适合看趋势与差距。

<a id="practice"></a>

## 实践 · 事件表回放与价格切换

以下纯 Python 实验只需 Python 3.10+。保存为 `metric_lab.py`。示例以事件发生时间的统一时钟表示，并把安装时区与业务账期拆分。故意乱序并重复投递一条释放事件，核算是否仍是同一账单行。

~~~python
from datetime import datetime
from decimal import Decimal
import sys

def stamp(hhmm):
    return datetime.fromisoformat(f"2026-12-16T{hhmm}:00+00:00")

def score(events, tariff_at):
    seen = {}
    attempts = {}
    for event in events:
        event_id, attempt, kind, timestamp, cards = event
        if event_id in seen:
            if seen[event_id] != event:
                raise ValueError(f"conflicting event ID {event_id}")
            continue
        seen[event_id] = event
        state = attempts.setdefault(attempt, {})
        if kind in state and state[kind] != (timestamp, cards):
            raise ValueError(f"conflicting {attempt}/{kind}")
        state[kind] = (timestamp, cards)

    for attempt, state in attempts.items():
        if "bound" not in state or "released" not in state:
            print(attempt, "incomplete allocation, awaiting reconciliation")
            continue
        start, cards = state["bound"]
        end, released_cards = state["released"]
        if cards <= 0 or released_cards != cards or end <= start:
            raise ValueError(f"invalid allocation interval: {attempt}")
        # 分时费率，单位为元/卡小时。该实验只包含一次切换。
        cut = min(max(tariff_at, start), end)
        def gpu_hours(left, right):
            seconds = (right - left).total_seconds()
            return Decimal(str(seconds)) * cards / Decimal(3600)

        before = gpu_hours(start, cut)
        after = gpu_hours(cut, end)
        amount = before * Decimal("8") + after * Decimal("12")
        print(attempt, "gpu_hours=", before + after, "yuan=", f"{amount:.2f}")
        if {"queued", "admitted"} <= state.keys():
            queued, _ = state["queued"]
            admitted, _ = state["admitted"]
            if not queued <= admitted <= start:
                raise ValueError(f"invalid admission order: {attempt}")
            print("queue_min=", (admitted - queued).total_seconds() / 60,
                  "startup_min=", (start - admitted).total_seconds() / 60)

release = ("e4", "job-a/1", "released", stamp("10:38"), 2)
records = [
    release,
    ("e1", "job-a/1", "queued", stamp("10:00"), 0),
    ("e3", "job-a/1", "bound", stamp("10:08"), 2),
    ("e2", "job-a/1", "admitted", stamp("10:06"), 0),
    release,
]
if len(sys.argv) > 1 and sys.argv[1] == "conflict":
    records.append(("e4", "job-a/1", "released", stamp("10:40"), 2))
score(records, stamp("10:23"))
~~~

~~~bash
python metric_lab.py
python metric_lab.py conflict
~~~

预期第一条输出 1.0 GPU 小时、10.00 元、排队 6 分钟、准入后启动 2 分钟。其中 0.5 卡时按 8 元计，另 0.5 卡时按 12 元计。第二条以 `ValueError` 失败，避免按冲突事件静默改变账单。将计费起点移到 10:06，时间仍在低价区，多 4 卡分钟，即约 0.53 元，最终约 10.53 元。随后移除所有 release 事件，应显示等待对账，练习区分未完成区间与实际零用量。可用含缺失事件的固定示例时间序列复验这些边界。实验只生成标准输出，结束后保留脚本和结果即可。

## 生产演练 · 用数据覆盖率决定能否回收 GPU

一张低利用率大盘不足以决定扩缩。把账单分配区间、设备活动样本和产出看在同一窗口。区间统一为事件时间、UTC 与半开区间。对独占设备按 UUID 归并，设备忙碌样本只归给覆盖它的分配，数据缺口分开保留。以下实验只依赖 Python 3.10+。

保存为 `coverage_lab.py`。模拟两个 UUID 的一分钟桶。这个样本假设每个值已通过一分钟内原始遥测汇总并校验有覆盖，连续空闲一定时长的生产口径需另行实现。先运行默认模式，再加入重叠故障。

~~~python
from collections import defaultdict
import sys

def reconcile(allocations, samples, idle_at):
    assigned = {}
    for gpu, tenant, start, end in allocations:
        if start >= end:
            raise ValueError(f"invalid half-open interval: {(gpu, tenant)}")
        for minute in range(start, end):
            key = (gpu, minute)
            if key in assigned:
                raise ValueError(f"overlapping exclusive allocation: {key}")
            assigned[key] = tenant

    observations = {}
    for gpu, minute, ratio in samples:
        if not 0 <= ratio <= 1:
            raise ValueError(f"invalid activity ratio: {ratio}")
        key = (gpu, minute)
        if key in observations and observations[key] != ratio:
            raise ValueError(f"conflicting telemetry: {key}")
        observations[key] = ratio

    result = defaultdict(lambda: {"allocated": 0, "observed": 0, "idle": 0, "activity": 0.0})
    for key, tenant in assigned.items():
        stats = result[tenant]
        stats["allocated"] += 1
        value = observations.get(key)
        if value is None:
            continue
        stats["observed"] += 1
        stats["idle"] += value < idle_at
        stats["activity"] += value

    return result

allocations = [("gpu-A", "team-a", 0, 6), ("gpu-B", "team-b", 0, 4)]
if "--overlap" in sys.argv:
    allocations.append(("gpu-A", "team-b", 5, 7))
samples = [
    ("gpu-A", 0, .75), ("gpu-A", 1, .60),
    ("gpu-A", 3, 0.), ("gpu-A", 4, 0.),
    ("gpu-B", 0, .80), ("gpu-B", 1, .65),
    ("gpu-B", 2, 0.), ("gpu-B", 3, 0.),
    ("gpu-B", 4, .1),  # 已释放后的设备读数
]
stats = reconcile(allocations, samples, idle_at=.05)
totals = {key: sum(team[key] for team in stats.values())
          for key in ("allocated", "observed", "idle", "activity")}
missing = totals["allocated"] - totals["observed"]
print("coverage", totals["observed"] / totals["allocated"])
print("known idle share", totals["idle"] / totals["observed"])
print("activity bounds (gpu-minutes)",
      round(totals["activity"], 2), round(totals["activity"] + missing, 2))
for tenant, team in stats.items():
    print(tenant, team["observed"] / team["allocated"], "telemetry coverage")

assert (totals["allocated"], totals["observed"], totals["idle"]) == (10, 8, 4)
assert round(totals["activity"], 2) == 2.8
~~~

~~~bash
python coverage_lab.py
python coverage_lab.py --overlap
~~~

第一轮覆盖率 80%，观测桶中的空闲比例为 50%。8 个可观测卡分钟累计活动 2.8 卡分钟，考虑另外两分钟的未知活动，总量可能在 2.8～4.8 卡分钟。团队 A 只有 66.7% 覆盖，团队 B 为 100%，池均值掩盖了单租户差异。释放后的样本不进入 B 的分配分母。第二轮在 gpu-A 第 5 分钟检测到独占分配重叠并失败。保留失败日志，定位原始分配 ID，修复重复或迟到记录后再重算。

### 用可逆的试点决定是否回收

- **数据放行** 先设最小覆盖率。示例验收要求每个拟回收资源池有 95% 有效样本，独占分配设备分钟重叠为零，生产账单与原始时段可重放。采样缺口、活跃但未分配以及跨租户误归因都进入单独工单。共享 GPU 的活动按资源粒度讨论，物理卡样本不能直接分摊给共享 Pod。
- **算力放行** 在一个低风险池冻结新增并观察一个需求周期，同时保留容量恢复手段。对照未调整池，保存最大可行单节点卡数、不可准入等待年龄、调用失败率和单位有效产出成本，核对需求和模型组合是否相近。
- **回退条件** 预填风险上限，如关键任务等待超过原 SLO、尾延迟超出同一 SLO、故障恢复余量不足或监控覆盖跌破阈值。任一成立便恢复原池标签、调度份额或预热副本，再比对恢复前后指标。上述示例覆盖不足，应先修遥测。脚本仅打印结果，无需清理运行资源。

## 分层自测 · 把指标和决策对应起来

- **入门** 两张 40 GiB 卡各用 20 与 36 GiB，问总显存使用率。答案思路先在同一粒度把用量和容量分别相加，得到 56/80=70%。这个数不能回答是否有一张卡能再放 10 GiB。
- **进阶** 在事件回放脚本去掉释放行，另跑遥测覆盖实验。答案思路是前例得到待对账的未完整区间，后例缺样本的设备活动存在上下界。账单的未确认与遥测缺失分别修复，二者都别填零来“对齐”。
- **生产** 两个池一个平均 70% 忙，一个 20% 忙，后者被考虑缩容。答案思路是依据资源粒度、覆盖率、峰值可行容量、队列与用户目标做小范围试点。将回收额度、等待 SLO 和恢复证据写进决策，覆盖率下滑或关键作业积压就退回原配置。

<a id="review"></a>

## 面试案例与验收

- **GPU 平均利用率只有 30%，财务要求收回一半。** 用分配率与遥测覆盖率拆解各池，分型号和时段看节点峰值、任务排队与恢复代价。找实例长时间已分配空闲的证据，分别评估空闲回收、共享、资源池合并等措施，并用排队 P95、启动失败和单位成本验证。
- **新调度策略让等待 P95 下降 40%，可以上线吗？** 同时比较未准入的等待年龄、取消率、按规模和优先级的结果、任务成功率与总吞吐。设同等负载和观察时段，检查是否忽视大型作业或积压，保留回退阈值。
- **任务失败后自动重试三次，账单与仪表板差几个小时。** 追踪逻辑任务到 attempt，再到 alloc ID，重放原始事件并检查 clock、去重、重叠、价目时区与迟到事件。以约定账本为计费来源，对比监控延迟和损失范围。
- [ ] 从给定日志重算队列时间、逻辑成功率、GPU 卡时和 SLO goodput。
- [ ] 为一项 GPU 利用率改进写实验报告，包含适用池、排队/吞吐约束、成本收益和观测缺失处理。

## 官方参考

- [NVIDIA DCGM 功能与指标文档](https://docs.nvidia.com/datacenter/dcgm/latest/user-guide/feature-overview.html)
- [Prometheus 仪表化实践](https://prometheus.io/docs/practices/instrumentation/)
- [Google SRE Workbook · SLO 告警](https://sre.google/workbook/alerting-on-slos/)
- [vLLM 生产指标](https://docs.vllm.ai/en/stable/usage/metrics/)
- [FinOps FOCUS 规范](https://focus.finops.org/focus-specification/)
