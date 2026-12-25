# 11 AI 任务调度

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./10_K8s_GPU.md) · [下一章](./12_Distributed_Training.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [生产排障与资深面试](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. Kubernetes 默认调度器的局限](#topic-1)
- [2. Gang Scheduling](#topic-2)
- [3. Queue 队列管理](#topic-3)
- [4. Fair Sharing 公平调度](#topic-4)
- [5. 资源抢占与回收](#topic-5)
- [6. GPU 资源碎片问题](#topic-6)
- [7. 拓扑感知调度](#topic-7)
- [8. Volcano](#topic-8)
- [9. Kueue](#topic-9)

</details>

**先把图里的名词翻成一次训练。** worker 是参与训练的工作进程或工作单元，rank 是进程在通信组里的编号，rendezvous 表示它们相互发现并会合。flavor 在资源管理语境下表示一类资源规格。SLO 是对一段时间内服务表现设定的目标，例如“95% 的作业在提交后十分钟内获准运行”。会合慢和等待准入慢，要记录不同的时间点。

**学习目标** 用可验证的策略在多租户中平衡 GPU 利用率、队列延迟、任务完成时间和训练中断成本。能解释任务成组、配额准入、节点放置和运行时就绪的不同状态。

## 先把任务生命周期建模

~~~text
提交 → 排队 → 预留名额 → 准入 → Pod 绑定 → 所有必需成员就绪
                                              ↓
                            rendezvous → 第一训练步 → 完成 / 被回收 / 失败
~~~

检查点、GPU 配置、镜像、数据、网络和算子共同决定任务是否能训练。队列只能保证策略能力范围内的约束。记录 `job_uid`、队列、flavor、优先级、目标最小规模、状态时间戳和失败原因。排队业务 SLO 可按提交到准入计时，启动 SLO 可按准入到第一训练步计时。只看第一批 Pod 创建会漏掉 rendezvous 或数据准备慢的任务。

## 学习顺序与证据

第一课中，一个可独立回答预测的副本只要能启动就有用。本章将它和“必须等四个 worker 到齐”的同步训练比较。先把队列许可、实际放置、训练开始当成三个独立事件。

1. **从纸面开始。** 先读 1～3、6，做实验 B。写下每一台机器空余量、头部作业最低组合和能启动的具体时间。
2. **能运行后看控制面。** 有 CPU kind 和 Kueue 时做实验 A，故意制造配额不足。没有集群可先跑实验 C 的标准库程序。
3. **进入资深题。** 读 4、5、7～9，拿相同批作业对照延迟、资源份额、完成时间和重算量。GPU 型号与拓扑相关的决策按 [19 互联实测](./19_HPC_Networking.md) 标记验证范围。

## 核心知识

<a id="topic-1"></a>

### 1. Kubernetes 默认调度器的局限

第一次部署服务的时候，把副本从 1 扩到 2，哪一个先准备好都可以接请求。训练要是要求两个进程共同更新参数，先启动一个也无法完成第一步。普通 scheduler 合理对待每个待放置的 Pod，却不一定知道这些 Pod 共同组成一个不可拆开的训练。

设两节点各剩 1 卡，同时进入训练 A 与 B，每个训练有两个 Pod，每 Pod 要 1 卡。如果先分别绑定 A 的一个 Pod 和 B 的一个 Pod，A 与 B 各拿到一张，剩余两个 Pod 都不能再绑定，两个作业都不能开始训练。判断时分别记录 Pod 的 nodeName 和 `first_step`。每组可以有一个成员 Running，同时训练进度为零。小规模先用队列或成组策略避免部分持卡，再评估拓扑与优先级。无 GPU 时，保留相同 Pod→任务的关系，用实验 B、C 在纸面或 Python 看出差别。

默认逐 Pod 的路径依次处理已通过准入的待调度 Pod。对传统分布式任务，Job 有四个同步 worker 时，即使已有三个 Pod 绑定，训练仍必须等第四个。两个这种 Job 同时各拿到部分资源就会持卡空等，直到有更多资源释放或任务被终止。集群如果启用了适用版本的 workload-aware/group 调度功能，应按实际实现评估；用 07 的 Pod 级流程作为基础模型。

可以把调度问题拆为两层。首先在集群或队列决定哪个 workload 可以开始，这里关注 SLA、配额、优先级、借用。其次找到每个成员的实际节点，这里关注容量、设备类型、拓扑、卷、亲和和污点。即使准入时判断理论容量足够，绑定也可能因为残余碎片、其他 scheduler 竞争、节点状态变化或缓存延迟失败。

<a id="topic-2"></a>

### 2. Gang Scheduling

Gang Scheduling 可以理解为要求一组乘客一起登机。机票配额够用而且每个乘客可以坐到可用座位时，才让整个训练组开始。最小成员数取决于训练协议；可弹性完成任务的作业才适合更低门槛。

例如一个进程负责协调，四个 worker 要同步前进。把 minMember 设 3 可能允许协调器与部分 worker 占着资源等剩下成员，计算持续为零。按固定规模先列角色和每个资源请求，把 5 个必要成员及其约束纳入检查。若角色最小数可用框架重组，再测 3 人和 5 人配置下的有效批量与产出。排查要看“资源能否一起放置”和“所有容器能否在超时前就绪”两个阶段。把已准入但单个节点拉镜像失败、组长期不起的时长记录到启动 SLO，超时要将预算释放并按规则重试。

一个 gang 表示共同启动的一组 Pod。成组可运行的门槛包含最小成员和资源，有些系统额外检查拓扑可行性。对 8 个固定 rank 的 DDP 作业通常应把 8 个可构成完整 group 的 worker 纳入门槛，对弹性任务再由框架确认最小有效规模。异构训练可能有一类 coordinator 和一类 worker，门槛应保证角色和数量都够。调度层允许 8 个 Pod 放置仍不能保证它们同时完成镜像下载或进入 NCCL。设置 startup/rendezvous 超时，观察已分配但未加入训练的 GPU 时间。超时释放后用指数退避和有限重试，防止持续回收后立刻挤回队列。

<a id="topic-3"></a>

### 3. Queue 队列管理

队列记下谁在等、需要什么、谁可以先开始。好比门口等号，队列负责人有时允许短任务穿插，但要知道什么时候有足够资源给大任务。队列可按租户、卡型、线上与批任务的目标分开，让容量账有明确来源。

例如 A 在 10:00 入队，10:03 获得配额，10:04 首个 Pod 绑定，10:12 才有第一训练步。入队等待是 3 分钟，准入到首步是 9 分钟。要降低前者看配额和队列；后者看镜像、卷、节点可用性或等待 rank。写任务对象时明确哪种 flavor 可以用、等待期限、数据位置与最小规模。当运营看到“长期有空闲卡但排队很长”，先按 flavor 查看真实可行性。配置更积极的回填能帮短任务，仍应保留无法被不断插队的大任务启动机会。

队列提供等待顺序与租户预算。对不同机器类型分别建资源池或 flavor，避免通用 GPU 数量掩盖可运行性。生产可用队列级准入控制保持长训练与在线服务的边界，但在线服务一般另有扩缩容和最低副本 SLO。记录名义配额、借用上限、优先级类、可抢占条件、可接收租户和最长等待。对头部无法满足的情况可用 backfill；如果低优先任务占用了未来的窗口，则需要可抢占策略、时限估计或预留。按被阻塞的大任务数量和最长排队时间判断饥饿。

| 策略 | 优势 | 代价与证据 |
| --- | --- | --- |
| 严格 FIFO | 顺序可解释 | 头部阻塞时空闲卡可能增加 |
| 按资源适配回填 | 小任务更快、碎片可利用 | 大任务等待长，需跟踪同优先级饥饿 |
| 预留或 aging | 为长期等待任务创造完整放置窗口 | 预留期间可能闲置，需记录最终收益 |
| quota + borrowing | 闲时复用租户容量，忙时保障份额 | 回收触发需要可解释审计与中断预算 |

<a id="topic-4"></a>

### 4. Fair Sharing 公平调度

公平可以定义为“每个团队有合理机会使用共享资源”，也可以定义为“在过去一段时间累计按比例使用”。生产系统需要选定一个可公开解释的口径。同一团队在高峰同时发很多小作业，如果只比较数量，就可能把同时间消耗四卡的任务和一张卡的小实验等同。

假设窗口 10 分钟，共有 4 GPU，因此有 40 GPU·分钟。A 消耗 24，B 消耗 4，A 的累计份额是 60%，B 为 10%。用历史份额让 B 获得接下来一轮，可以减少少提交团队的长期等待，但公平结果还取决于 CPU 这一资源是否更紧缺、租户权重与能放在哪。再看实验 C，B 的尾部等待下降时 A 可能上升。报告应给各团队样本数、P95 和最大等待，以及仍在队列里的任务，不把总完成量提高当成公平性已达标。

公平的可比较指标需先定义。可比较每个租户当前占总资源比例、历史一段时间 GPU 小时、等待延迟或借用额度。DRF 的简化思路是按峰值份额比较多资源使用。例子中集群有 64 CPU 和 8 GPU，A 使用 8 CPU/4 GPU，主导份额为 50%；B 使用 32 CPU/1 GPU，主导份额也为 50%。如果租户权重不同或资源不可互换，要对资源池和策略定义归一化方式。不要把“较少 Pod”自动视为使用较少。Kueue 等有具体公平算法与作用域，设计评审时应核对已用额度与借用份额、时间窗口及抢占条件。

<a id="topic-5"></a>

### 5. 资源抢占与回收

抢占就是高优先级作业需要空出资源时，中断正在运行的部分工作；回收通常指把借给其他队列的预算按规则收回来。它让空闲资源有机会被利用，也会让刚跑完若干训练步的进程从旧检查点重新做一遍。

例如一个重要的 8 卡任务满足配置但缺 2 张一节点上的卡。候选受害者 X 正在使用 2 张卡，离上次成功 checkpoint 2 分钟；候选 Y 也用 2 张，在另外节点且已有 14 分钟未保存。先按能不能真正释放拓扑指定容量过滤。若两者都可行，再比重算时、迁移与恢复时间、服务保护条件。已经发出驱逐也不表示立即可用，必须确认旧 Pod 退出、额度与节点资源释放。设最小保护期、上限和恢复机制，防止同一低优先级训练被反复中断。

节点层的 Kubernetes Pod preemption 根据 Pod 优先级尝试腾出可行节点。队列层的配额回收可以终止或挂起被借用预算的 workload。这两种抢占需要防止叠加放大。对有进度的训练估算损失。假设 8 卡作业每 15 分钟保存一次，均匀随机中断平均损失 7.5 分钟计算，加上 2 分钟恢复，共约 `8 × 9.5/60 = 1.27 GPU 小时`。成本更高的作业可以限制抢占次数、设最低运行保护期或将可重试和不可重试工作分池。

抢占决策要记录受益任务、受害 workload UID、策略原因、释放时间和恢复情况。优先款待已持久化 checkpoint 且靠近终止窗口的小损失任务。检查故障和任务完成时候选状态已变化的情况，实施 cooldown，避免重复驱逐和预算不一致。

<a id="topic-6"></a>

### 6. GPU 资源碎片问题

碎片指有资源余量，却凑不成任务需要的形状。最直观的是两处各空两个位置，一个必须一起占四个位置的任务无法被安放。GPU 类型、同机互联、CPU 配比和 MIG profile 也会改变所需形状。

设三台机器各 4 卡，空余为 `[2, 2, 3]`，集群总空闲 7 张。单机 4 卡任务的候选数为 0。让小任务优先装填最满的节点，或等待一个已有任务安全退出，可能让某台机器空到 4 张。不能将“7>4”写成能够直接运行的结论。在监控或拿真实队列历史复盘时，用每种形状的候选节点数与不可放置时长做证据。排队小任务并不都适合迁移，先看恢复成本、分布式通信布局和推理高可用。高峰压测时记录多池跨成本与排队的实际变化。

碎片不仅体现为节点剩余卡数，还涉及 device 型号、GPU 互联域、内存限制和 MIG profile。两台各空半台的节点无法满足单机整台需求。可选办法包括小作业优先装填已部分使用的节点、为大任务保留高速域、把等待型小任务回填到短期空闲窗口，以及支持 checkpoint 的安全迁移。线上推理还重视高可用和热点，不能全都紧密装填到同机架。

一种简单量化手段是：按任务规格统计当前“满足整机 N 卡并且符合标签/拓扑”的候选节点数，再与“累计空闲卡数”对照。定期记录 1、2、4、8 卡作业的可放置概率、排队 P95 以及闲置 GPU 小时。局部拓扑和未来资源释放时间要进入队列预估。

<a id="topic-7"></a>

### 7. 拓扑感知调度

拓扑描述设备之间的距离和带宽，也描述它们所在的节点、机架和区域。同一项训练需求可能能放进多种组合，在快速互联上能显著减少同步时间。硬约束表示必须满足，软偏好表示同样能运行时更倾向某位置。

比如 8 个 rank 用 (TP=4, DP=2)，可以先构造两个机内各四卡的 TP 组，再让 DP 在两节点间通信。若只有两卡余量分散在四台机上，继续等待通常比忽略层内互联要求更靠谱，但需用测过的训练速度决定。计算候选时对照任务的卡型、网络域、数据位置和单机余量，确定为何被过滤。真实拓扑标签应来自可信资产，不靠人手照抄。改策略前比较同输入固定规模的跨域与机内时间，报告用训练更快节约了多少、等待多了多少。[Kueue 拓扑感知调度](https://kueue.sigs.k8s.io/docs/concepts/topology_aware_scheduling/)

先描出 GPU 间以及 GPU 到 NIC 的拓扑。把节点、机架、高速域记录成可信标签与资源视图。每个任务表明可接受的最小拓扑，例如“四个 tensor parallel rank 同节点，data parallel 可跨同机架节点”，调度按强约束过滤，然后以更快互联、负载或成本评分。Kueue TAS 等可用层级标签和 PodSet 需求表达，依赖版本和实际资源 flavor。不要对没有性能证据的任务一律强制同架。

例子：同域需排 20 分钟、训练 60 分钟，跨域需排 5 分钟、训练 85 分钟。若目标是尽快完成，预计分别是 80 和 90 分钟。用观测步时和每日负载验证该估计，并观察严格同域增加的尾队列延迟。

<a id="topic-8"></a>

### 8. Volcano

Volcano 面向 Kubernetes 的批量作业调度。它把多个相关 Pod 放到 PodGroup 里，执行由配置决定的队列、成组、分配或回收策略。只有实际由对应 scheduler 处理且插件启用了相关策略的作业，才能按预期享受这里的行为。

设一个 VolcanoJob 的 PodGroup 最小成员是 4，请求每个 Pod 两张同型号卡。队列配额是 8 卡，两台同型号节点也各余 4 卡。仍应核对该工作负载的 schedulerName、组状态和约束，因为挂载要求同节点或两台都带特定标签可能阻止完整放置。如果等待超过目标时长，按 VolcanoJob → PodGroup → 队列 → scheduler Events → Pod 建立时间线。重启 operator 或扩大队列前先读当前配置，已有资源分配可能正常，错误在 job 的 minResources、卷拓扑或一个节点不可用。[Volcano PodGroup](https://volcano.sh/docs/concepts/podgroup/)

Volcano 会根据当前 scheduler 配置和插件处理队列、Job/PodGroup、放置、gang 和回收。有最小成员的 VolcanoJob 可由控制器生成 PodGroup，确认 batch workload 使用正确 scheduler；已有集群可能给部分队列或资源配置不同插件。生产不能只拿同名 Helm chart 推定策略一致，记录 effective 配置、启用的 actions/plugins、队列状态、capacity/weight 及实时用量。排障顺序为 job/PodGroup 是否为正确队列、minMember 和 minResources 是否可行、队列是否可接纳、节点约束有无冲突以及成员就绪超时。

<a id="topic-9"></a>

### 9. Kueue

Kueue 在业务作业开始前做准入。用户向所在命名空间的 LocalQueue 提交，平台配额由其指向的 ClusterQueue 控制，ResourceFlavor 描述可用资源类型。收到预算后，可能还要等 admission checks，实际绑定再由节点侧调度机制完成。

以实验 A 为例，队列 CPU 额度 300m，两项各需 200m。第一个得到额度时，第二个只有 100m 可用，应先挂起。第一个结束后第二个可准入。若请求改为 400m，条件在队列层始终不能满足。若请求 200m 已获准但硬性要求某不存在的节点，Pod 仍会卡住，视拓扑和就绪检查配置也可能更早拒绝。学会用 Workload 条件、Job suspend、Pod Events 与首次训练步分层取证。自动化测试须锁定 CRD 版本和 queue 标签，兼容不同版本字段名和条件语义。[Kueue 准入流程](https://kueue.sigs.k8s.io/docs/concepts/admission/)

| 资源 | 关注的含义 |
| --- | --- |
| Workload | 表达待准入的 PodSet 和资源需求，检查状态条件与分配 |
| LocalQueue | 命名空间内入口，指向 ClusterQueue |
| ClusterQueue | 跨命名空间管理可接受来源及按 flavor 定义的资源配额 |
| ResourceFlavor | 表达资源池属性，可用于匹配节点标签与其他约束 |
| Cohort | 将有关系的队列放入共享配额结构，借用和回收依据版本与策略 |

Kueue 负责 workload 的 admission，普通 Job 通常在准入前由集成保持挂起，准入后由负责节点绑定的 scheduler 放置。Kueue 还可使用 admission checks、拓扑与就绪检查协助完整启动。观察 `QuotaReserved`、`Admitted`、Pod Scheduled 与应用日志分别解决哪层问题。一个已经准入但长时间不能开始的 workload 会占用预算。如果配置 PodsReady 超时、回收与重排，要记录它怎样释放预算并避免互相阻塞。多队列时核对 quota 借贷与实际节点容量随时间的一致性。

<a id="practice"></a>

## 实践与自测

### 实验 A · 在 CPU kind 演练 Kueue Workload 的准入与阻塞

要求独立 kind 测试集群，至少有一个节点可调度一个请求 200m CPU、64Mi 内存的 Pod。课程的 `lab-api:v1` 已加载到这个集群，并有按官方版本安装、已就绪且开启 batch/Job 集成的 Kueue。先查看 API 提供的版本，示例使用 v1beta2。如果本机只有其他 API，按安装版本的文档调整，而不是混用两个版本的 YAML。

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k api-resources --api-group=kueue.x-k8s.io
k get --raw /apis/kueue.x-k8s.io
k create namespace queue-lab
k label namespace queue-lab purpose=queue-lab
~~~

保存下方为 `queue-resources.yaml`。使用空 flavor 让通用 CPU 节点可用。ClusterQueue 的 CPU 预算是 300m，两个 Job 各占 200m，因此该队列一次最多准入其中一个 Job。

~~~yaml
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: queue-lab-cpu
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: ClusterQueue
metadata:
  name: queue-lab-budget
spec:
  namespaceSelector:
    matchLabels:
      purpose: queue-lab
  queueingStrategy: BestEffortFIFO
  resourceGroups:
    - coveredResources: ["cpu", "memory"]
      flavors:
        - name: queue-lab-cpu
          resources:
            - name: cpu
              nominalQuota: 300m
            - name: memory
              nominalQuota: 256Mi
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: LocalQueue
metadata:
  name: lab-jobs
  namespace: queue-lab
spec:
  clusterQueue: queue-lab-budget
~~~

保存下方为 `queue-job.yaml`。两个 run 共用一个模板，用 generateName 避免覆盖。

~~~yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: queue-lab-run-
  namespace: queue-lab
  labels:
    kueue.x-k8s.io/queue-name: lab-jobs
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: sample
          image: lab-api:v1
          imagePullPolicy: IfNotPresent
          command: ["python", "-u", "-c", "import time; print('started'); time.sleep(30); print('finished')"]
          resources:
            requests:
              cpu: 200m
              memory: 64Mi
~~~

~~~bash
k apply --dry-run=server -f queue-resources.yaml
k apply -f queue-resources.yaml
k create -f queue-job.yaml
k create -f queue-job.yaml
k -n queue-lab get workloads.kueue.x-k8s.io -w
# Ctrl+C 停止 watch，再读取资源条件与事件。
k -n queue-lab get jobs,pods -o wide
k -n queue-lab get events --sort-by=.metadata.creationTimestamp
k -n queue-lab get workloads.kueue.x-k8s.io -o yaml
~~~

预期第一个获得配额准入，第二个先挂起，再在第一个结束后准入。若都无 Workload，核对 batch/Job 集成与队列标签；若卡在准入后，先看节点事件、镜像和条件。改第三个 Job 的 CPU 请求为 400m，作为超过预算的故障对照；应不准入。另可将请求改回 200m，加一个不存在的节点标签，观察名额与节点条件是否被独立处理，确切表现视准入的拓扑与就绪检查配置而定。

保存时间戳和失败原因后执行 `k delete namespace queue-lab` 和 `k delete clusterqueue queue-lab-budget`、`k delete resourceflavor queue-lab-cpu`。这些资源名仅为独立实验使用，先确认上下文和名称。重跑时可对比同一模板的两个不同队列策略。

### 实验 B · 离线推演碎片、成组调度和回填

两台 4 卡节点 X 和 Y 各剩 2 卡。任务 A 需同机 4 卡，任务 B 需两机各 2 卡。若让 B 占用部分 rank 后等其余 rank，实际训练仍为零。把 B 的所有要求当作一组检查。给定 X 的旧作业将在第 10 分钟释放其余 2 卡，Y 的任务在第 40 分钟释放。比较三种结果：

| 策略 | 假设 B 用时 8 分钟 | A 预计何时开始 |
| --- | --- | --- |
| 严格排队 | slot 空闲，等 A | 第 10 分钟 |
| 安全回填 B | B 在第 8 分钟前结束 | 第 10 分钟 |
| 未考虑时长的回填 | 若估时偏差使 B 一直运行到第 25 分钟 | 至少第 25 分钟 |

让 B 用时成为不确定量，构造带 P90 保守估计、预留和检查点抢占的三种政策。用相同到达记录比较每种的 P95 等待、有效训练 GPU 小时、重算税、饥饿比例和总完成时间。确定你愿意付出多少空闲容量来实现目标大任务等待上限。

### 实验 C · 回放多租户到达序列，检验公平性指标

这一轮把重点放在租户间分配。21 章会另测长作业的预留和回填。这里的数据假定集群有 16 CPU 和 4 GPU，A 在第 0 分钟提交 8 个作业，B 在第 1 分钟提交两个更耗 CPU 的作业。先按可运行的最早作业分配，再用最近 6 分钟累计 CPU/GPU 的最大归一化用量调整机会。同一时刻用当前分配量、到达时间和任务 ID 打破平局。用 Python 3 运行以下脚本。

~~~python
from collections import deque
from dataclasses import dataclass
from math import ceil

@dataclass(frozen=True)
class Job:
    id: str
    tenant: str
    arrival: int
    duration: int
    cpu: int
    gpu: int

capacity_cpu, capacity_gpu = 16, 4
jobs = [Job(f"a{i}", "A", 0, 4, 4, 1) for i in range(8)]
jobs += [Job(f"b{i}", "B", 1, 2, 6, 1) for i in range(2)]
assert all(j.cpu <= capacity_cpu and j.gpu <= capacity_gpu for j in jobs)

def replay(use_history):
    waiting = []
    running = []
    recent = deque(maxlen=6)
    weights = {"A": 1, "B": 1}
    waiting_by_tenant = {"A": [], "B": []}
    gpu_minutes = 0

    def usage(pool, tenant=None):
        selected = [job for job, _ in pool if tenant is None or job.tenant == tenant]
        return sum(j.cpu for j in selected), sum(j.gpu for j in selected)

    for now in range(100):
        running = [(j, end) for j, end in running if end > now]
        waiting.extend(j for j in jobs if j.arrival == now)
        if not running and not waiting and now > max(j.arrival for j in jobs):
            break

        def order(j):
            if not use_history:
                return j.arrival, j.id
            cpu_min = sum(row[j.tenant][0] for row in recent)
            gpu_min = sum(row[j.tenant][1] for row in recent)
            active_cpu, active_gpu = usage(running, j.tenant)
            score = max(cpu_min / capacity_cpu, gpu_min / capacity_gpu) / weights[j.tenant]
            active = max(active_cpu / capacity_cpu, active_gpu / capacity_gpu)
            return score, active, j.arrival, j.id

        while waiting:
            cpu_used, gpu_used = usage(running)
            fits = [j for j in waiting
                    if cpu_used + j.cpu <= capacity_cpu and gpu_used + j.gpu <= capacity_gpu]
            if not fits:
                break
            job = min(fits, key=order)
            waiting.remove(job)
            running.append((job, now + job.duration))
            waiting_by_tenant[job.tenant].append(now - job.arrival)
        recent.append({tenant: usage(running, tenant) for tenant in weights})
        gpu_minutes += usage(running)[1]

    assert not waiting and not running
    assert sum(map(len, waiting_by_tenant.values())) == len(jobs)
    p95 = {t: sorted(samples)[ceil(len(samples) * 0.95) - 1]
           for t, samples in waiting_by_tenant.items()}
    return p95, gpu_minutes, now

fifo = replay(False)
fair = replay(True)
print("earliest eligible:", fifo)
print("historical share:", fair)
assert fifo[0]["B"] == 7 and fair[0]["B"] == 3
assert fifo[1] == fair[1] == 36
~~~

预期 B 的 P95 等待从 7 分钟降为 3 分钟，A 的 P95 从 4 分钟升为 6 分钟。两种策略都在第 10 分钟结束，分配 36 GPU·分钟。这里每租户样本量很小，P95 等于靠近最坏值的观测，提交报告时同时写各租户任务数和原始等待列表。

| 故障或政策变量 | 怎么改 | 如何验收 |
| --- | --- | --- |
| 单一租户突发积压 | 继续追加 A 的作业，给 B 持续低频到达 | 记录 B 的等待分布和 A 的最大排队年龄 |
| 权重差异 | 将 A 或 B 的权重设为 2，保持相同输入 | 查看等待变化与资源计费，解释哪个租户受到影响 |
| 资源比例变化 | 提高 B 的 CPU 请求，用同样 GPU 请求重复 | 识别空闲 GPU 被 CPU 配比阻断，以及哪个余量缺口主导 |
| 长任务风险 | 添加占满单节点的长任务并限制可回收性 | 联合检验 21 章的预留与回填，判断是否需要队列最大等待保护 |

该程序使用单资源池、整数分钟和请求量积分，便于复核决策。生产按 flavor、实际可放置形状和组织权重建模。Kueue 的历史用量准入机制按部署版本支持的配置与窗口实现，具体公式与此示例分开核验。上线前先用脱敏历史记录影子回放，保存每项决策的入队时间、拒绝原因、用量窗口和可行集合。用固定租户级 SLO 设扩批与回滚门槛，保留上一版队列配置。比较时包含等待中的作业，避免只统计完成作业导致“饥饿者从报表消失”。[Kueue Admission Fair Sharing](https://kueue.sigs.k8s.io/docs/concepts/admission_fair_sharing/)

<a id="review"></a>

## 生产排障与资深面试

| 现象 | 优先证据 | 策略调整前的反证 |
| --- | --- | --- |
| 有空闲 GPU 但大训练挂起 | 节点逐卡余量、flavor、拓扑、配额、PodGroup | 是否存在同节点或同机架完整组合 |
| 已准入未创建 Pod | Job suspend 状态与 controller Events | 是否有 webhook、配额或控制器阻塞 |
| Pod 运行但训练无吞吐 | rank READY 与首次 step、镜像、数据、rendezvous | 是否所有必需成员都在同一个运行时 attempt |
| 稳定吞吐但尾排队变差 | 队列策略、大小分布、旧作业年龄和借用额 | 是否小任务持续抢到可释放容量 |
| 抢占频繁但 GPU 利用率高 | 恢复次数、重算区间、失败路径 | 高利用率中有多少属于重复执行 |

- **需求从 10 个单卡任务变成每晚多个 32 卡训练。** 按规模和拓扑记录到达率、时长及 SLO。建议以可放置概率评估碎片，从队列预留或安全回填开始。写出最小节点规模、回退策略、可对照前后的指标。
- **两个团队借用，如何同时保证公平和利用率？** 定义名义配额和可用资源层级，说明借用与回收条件、对长任务的保护、审计和告警。用时间序列、被回收任务的损失和公平口径验证。
- **任务准入很多但生产加卡后收益不大。** 分开约束 API、controller、节点和训练启动。比较 `t_admitted - t_queued`、`t_bound - t_admitted`、`t_first_step - t_bound`，然后定向调整节点准备、卷缓存、CRI 并发或调度策略。
- [ ] 画出项目的两个租户和两种 GPU flavor，给出招聘面试可解释的配额和风险权衡。
- [ ] 提供“准入不足、放置不足、启动不足”三类可复现证据。
- [ ] 给出减少碎片和饥饿的指标、测试负载和失败退出条件。

## 分层自测

1. **入门。** 四个 rank 各要一张卡，已运行三个 Pod，平均显卡活跃度低，训练是否已经开始？先看 `first_step` 和各 rank rendezvous 状态。部分 Pod 起来时仍可能零训练吞吐。
2. **动手。** 根据实验 A 的 300m、200m、400m 复现两种队列结果。若把正好 200m 的作业改成不存在的标签，把日志解释写成“选择器过滤的具体条件”，并记录有效准入与节点绑定是否都发生。
3. **诊断。** A 的 P95 从 4 分钟变 6 分钟，B 从 7 分钟变 3 分钟，完成时间和 GPU·分钟相同。先选择适合按租户衡量的 SLO，再分析谁受益；若 A 的上限为 5 分钟，这组策略不能直接扩批。考虑调整份额、权重或保护 A 的老作业。
4. **资深。** 两个团队共享一个 16 卡池，临时新增一份 16 卡训练。如何防止长期等不到完整资源？给出 reservation、reshuffle 或回收的候选，估算停机 9.5 分钟乘受害作业卡数的损失，并选择观察窗口、暂停阈值与旧配置回滚。

## 官方参考

- [Kueue 的 ClusterQueue 与队列策略](https://kueue.sigs.k8s.io/docs/concepts/cluster_queue/)
- [Kueue 运行 Kubernetes Job](https://kueue.sigs.k8s.io/docs/tasks/run/jobs/)
- [Kueue 拓扑感知调度](https://kueue.sigs.k8s.io/docs/concepts/topology_aware_scheduling/)
- [Kueue PodsReady 与 all-or-nothing](https://kueue.sigs.k8s.io/docs/tasks/manage/setup_wait_for_pods_ready/)
- [Volcano PodGroup](https://volcano.sh/docs/concepts/podgroup/)
- [Volcano 调度器的动作](https://volcano.sh/docs/scheduler/actions/)
