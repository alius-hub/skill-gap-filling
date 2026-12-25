# 13 AI 训练平台

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./12_Distributed_Training.md) · [下一章](./14_LLM_Inference.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [生产设计与资深面试](#review)

<details>
<summary>展开本章 11 个知识点</summary>

- [1. Kubeflow](#topic-1)
- [2. Kubeflow Trainer](#topic-2)
- [3. Ray / KubeRay](#topic-3)
- [4. JupyterHub / Notebook](#topic-4)
- [5. MLflow 实验管理](#topic-5)
- [6. Argo Workflows](#topic-6)
- [7. 训练任务提交与状态管理](#topic-7)
- [8. 数据集管理](#topic-8)
- [9. 模型版本管理](#topic-9)
- [10. 训练日志管理](#topic-10)
- [11. 训练失败重试与断点续训](#topic-11)

</details>

**先读图中的数据记录。** CLI 是命令行工具，DB 表示数据库。run 标记一次逻辑训练，attempt 标记为完成它进行的某次尝试。假设提交后平台重试两次，就可能有一个 run 和三个 attempt。outbox 是与业务记录一起保存的待发送事件，帮助后台在故障后继续处理。模型谱系则回答一个模型由哪版数据、代码和哪次训练得到。

**学习目标** 将 12 的可恢复训练扩展为团队可用的控制面。能设计提交 API、执行后端、跨租户隔离、队列、数据和模型谱系，定义可追溯的成功条件，并在失败后做到可恢复、可诊断、可结算。

## 平台分层与对象关系

~~~mermaid
flowchart LR
    U[CLI 或 Notebook] --> API[训练 API 和策略]
    API --> DB[run 记录与 outbox]
    DB --> C[调谐与提交控制器]
    C --> Q[队列与准入]
    Q --> E[Trainer / RayJob / Kubernetes Job]
    E --> P[训练 Pod 与各 rank]
    P --> S[数据、检查点与模型存储]
    P --> O[日志、指标与事件]
    S --> T[实验追踪与模型注册]
    E -. 状态观测 .-> C
    C -. 更新 run 与 attempt .-> DB
~~~

最小实现可用一个 Kubernetes Job 驱动训练程序、一个持久输出卷和一次失败恢复。生产平台可把执行引擎做成 adapter，统一描述 `run_id` 与 attempt，继续保留后端原始状态和调试信息。Kubernetes 的 Pod、Job、TrainJob 或 RayJob 表示执行资源，run 记录表示平台对外承诺。运行时可能先结束，平台仍需要确认输出完整、验证报告和注册状态。

## 学习顺序与实验衔接

如果第一课可通过 API 得到 `batch=5 → 11.0`，现在尝试让另一位同学从提交训练直到取得可用模型，整个过程无需同事登录机器代为操作。先手动跑明白两个 attempt，再讨论框架平台、配额和长周期治理。

| 阶段 | 任务 | 可交付证据 |
| --- | --- | --- |
| 入门 | 读 7～11，给一次训练取编号，区分代码、数据、进度、日志与模型 | 写出一份包含 run、attempt 和数据版本的执行计划 |
| 本地动手 | 结合 [12 的训练基础](./12_Distributed_Training.md) 跑实验 A 与 C | 一份损坏检查点被排除、最终结果一致，坏模型或旧代次发布被拒绝 |
| 上 Kubernetes | 有实验环境时做 B，再看 1～6 中哪些工具能接住对应职责 | 两次 Job 生命周期、同一 run 和独立持久卷的证据。无集群继续用标准库脚本 |
| 进阶设计 | 把队列、可观测、资源授权和回滚连起来 | 产品可见的进度状态、处置规则、任务归属和部署验证能贯穿同一个版本 |

## 核心知识

<a id="topic-1"></a>

### 1. Kubeflow

第一课需要手动在终端开始服务，另一个窗口检查它。训练平台的客户可以是 20 个团队，他们希望提交任务、看状态、找到产物，不必挨个登录机器。Kubeflow 提供面向训练、交互、流水线等环节的一组可组合工具，平台可以选择已有组件满足需求。

例如每周一跑一次数据准备 → 训练 → 评估，执行可从一个普通 Job 起步。以后需要兼顾 4 机分布式和多步依赖，再分别评估 Kubeflow Trainer 的运行模板与 pipeline。安装套件之前写出已具备的队列、身份、对象存储和日志系统，明确一类对象由哪个控制器创建。如果两个组件同时把相同的 run 当作要执行的任务，可能创建两份子 Job。试点演示同一 run 的提交、失败恢复、权限与数据链接，证明最小功能可用后再铺模块。

Kubeflow 生态把多类 ML 管理能力组合起来，例如 Notebook/交互环境、Trainer、Pipelines 和实验工具。模块可单独评估和安装。选择组件前画出用例与已经具备的能力：只有可恢复批任务时普通 Job 足够做 MVP；多节点多框架且模板统一时 Trainer 更合适；多步骤数据-训练-评估需要 DAG 或相应 pipeline。单 namespace 中的各组件若有相同任务能力，应只指定一个创建方和一个队列准入源，避免双重控制。

| 工具层 | 放什么 | 保留什么可追踪证据 |
| --- | --- | --- |
| Notebook | 调试运行环境、样本探索 | 限时访问、镜像、数据版本 |
| Trainer | 分布式进程模板与执行资源 | runtime/ref 和后端条件 |
| Pipeline | 有向依赖、工件交换和缓存 | DAG 版本、输入输出清单 |
| 模型与实验管理 | 指标、评估、谱系与版本 | run ID、模型版本和签名摘要 |

<a id="topic-2"></a>

### 2. Kubeflow Trainer

Kubeflow Trainer 用 Kubernetes 对象表达训练。平台同学规定“团队通常怎样运行这种框架”，将镜像安全边界、容器规格和进程布局写成 Runtime。用户填写 TrainJob，引用模板并提供本次代码、模型、数据和规模。相比每个人拷贝完整 Pod YAML，一份批准过的模板更易统一升级和定位。

比如运行时定义了 PyTorch 的 worker 模板，用户填 2 个节点、每节点 4 卡。平台期待产生符合配置的 JobSet 及相应 Pod，再由队列和调度放置。若 TrainJob 能创建但迟迟无下游作业，读 Runtime 引用、对象级 conditions 和控制器日志。若 JobSet 已有、Pod 尚未调度，则继续查队列和节点约束。运行时升级前把旧版本固定为可引用来源，确保历史 run 可以按旧镜像和规格复现。集群 v1 的 PyTorchJob 与 v2 的 TrainJob 在操作之前以实际 API 资源区分。[Kubeflow Trainer Job 模板](https://trainer.kubeflow.org/en/latest/operator-guides/job-template.html)

Kubeflow Trainer v2 的 TrainJob 通过 runtime 引用复用可审计的训练模板。训练运行时可区分命名空间级 TrainingRuntime 和平台级 ClusterTrainingRuntime，模板包含角色拓扑、Pod 规格和相应框架策略。平台维护 runtime 版本、资源上限、身份、优先级和镜像兼容矩阵。训练用户提交代码、数据、配置引用和规模。使用前以安装版本 `kubectl api-resources --api-group=trainer.kubeflow.org` 及 `kubectl explain` 核对 schema；现有 v1 Training Operator 的 PyTorchJob 等接口与 v2 TrainJob 不能直接复用同一 YAML。

任务要记录 runtime UID/版本、JobSet 或相应子资源，以及框架训练的首个 step。扩展至多节点时比较 runtime 产生的 master/worker 规格、LocalQueue 与 Pod 节点放置，好定位是模板问题、队列问题还是训练初始化问题。更新 runtime 不应让历史 run 无法重放，保留旧模板版本并逐池灰度。

<a id="topic-3"></a>

### 3. Ray / KubeRay

Ray 把 Python 的一项工作拆成任务和执行者。Task 可把一次函数计算交给别处运行，Actor 类似持有内存状态的持续执行者。KubeRay 则负责在 Kubernetes 创建和管理这些执行资源。使用者需要同时关注 Pod 实际拿到了什么，以及 Ray 调度层认为还有哪些逻辑资源。

例如一份预处理要求 4 个每个占 1 CPU 的 task，Ray 集群头已运行，worker 也 Ready，但当前逻辑可用 CPU 只有 2，剩余 task 会等待。先用 `kubectl get pod` 排除容器启动错误，再看 Ray 逻辑资源、排队任务与 placement group。如果悬挂的是两卡必须成组的工作，也需要确认支持的 bundle 放置。另一个问题是 Job 应用成功后 RayCluster worker 留着产生机器成本，记录 Job 提交、执行、集群回收三个时点。使用热集群还是每次建集群，由冷启动、多人隔离、失败半径和资源成本共同决定。[Ray Placement Groups](https://docs.ray.io/en/latest/ray-core/scheduling/placement-group.html)

Ray 的 Task 通常以函数形式运行，Actor 带长期 Python 状态并由调度器放置，Object Store 用于跨任务共享数据。Ray 适合流水式数据处理、并行实验和需要 Actor 生命周期的工作。KubeRay 的 RayCluster、RayJob、RayService 分别管理集群、批作业及服务相关的生命周期。排查要分 Kubernetes 和 Ray 两层。Pod Ready 仍可能由于 placement group 条件或逻辑资源不足而等待；Ray job 应用成功，也可能尚需要回收 worker 和 submitter 资源。

规划资源时同时核对 Pod requests/limits、Ray 逻辑 CPU/GPU 资源、worker group 配置、共享内存与对象存储容量。RayJob 看 infra 的 deployment 状态与应用状态，两者都要记录。对短作业评估自建集群的启动成本，已有热集群则要处理租户隔离、公平与资源释放。给空闲 worker、失败 submitter 和遗留 object store 设计回收策略与监控，不让 CPU-only 耗尽 GPU 池节点。

<a id="topic-4"></a>

### 4. JupyterHub / Notebook

Notebook 给用户一个能边改代码边运行的交互环境。JupyterHub 从认证用户身份开始，通常给他们单独启动会话，统一网络路由、CPU 内存、镜像和挂载位置。这让算法同学能从浏览器探索数据。需要连续跑数小时并在断线后可追踪的任务，可以在 Notebook 中提交给正式训练队列。

例如用户 A 将 30 分钟处理成果写到 `/tmp/run1`，空闲回收 Notebook Pod 后，目录可能消失。把成果写到用户的持久目录，再用重新启动后读取确认。GPU 配额只有一台而 Notebook 一整夜空闲，要有明确回收通知、保存点和恢复条件。数据下载应从当前用户的可访问存储前缀读取，团队之间分别验证创建会话、访问卷和调用训练 API 的权限。只换 Notebook 镜像也可能改变本地器件或 Python 状态，记录实际 image digest，才能把调试成功转为可复现的训练请求。

JupyterHub 负责用户认证、spawn 用户环境、代理路由和资源管理。持久数据应挂在可跨 Pod 保留的 home 或项目目录；临时缓存可以单独放 emptyDir。环境用版本化镜像声明，避免在运行 Notebook 中临时改依赖造成难以重跑。为 GPU Notebook 设置闲置回收、最大持续时间和有审计的访问权限。回收前确认持久卷正常和用户输出已保留。Notebook 适合原型验证和日志排障，长训练应从受管理任务提交，浏览器断线不能影响实际训练。

区分 Git 工作区、用户 home、训练数据和输出，分别设置只读与写权限。统一单点登录、短期对象存储凭据和最小权限身份。检查 namespace 配额和 Notebook idle culler 行为，实测误回收会不会打断不可重试的工作。

<a id="topic-5"></a>

### 5. MLflow 实验管理

MLflow Tracking 主要回答“哪个实验用过哪些参数，最后得到了什么”。先有 Experiment，把相关尝试归为一组。一个 Run 记录某次执行的参数、标量曲线、指标与产物路径。模型权重保存于制品存储，页面能看见曲线只说明元数据系统有记录，还需要验证制品读取。

比如尝试 A 用 LR 0.001，validation accuracy 0.91；B 用 0.0003，得到 0.93。只有两者使用同一冻结验证版本、样本划分和评估规则时，才有根据判断变化有益。训练从失败恢复可以保留 `run_id` 以及 attempt=1/2 两次日志，避免后一次成功擦掉首个错误。产物失踪时分别检查 Tracking 后端的 uri、制品存储对象版本与授权。对照实验 C 把一个注册模型关联到训练 run、数据、镜像和实际被评估制品。写出权限和保留规则，便于别人用可回放证据复查。

MLflow Tracking 的 Experiment 和 Run 记录参数、指标、产物和关联信息。把平台 run_id、attempt、数据快照、代码提交、镜像 digest 与运行时版本存为标签或仓库可查询字段。长任务每步都写大量指标会淹没 backend，按采样聚合并保留重要阶段数据。在失败后重新执行时，平台保持同一 run 记录，MLflow 可用关联标签或父子 run 保留不同 attempt，按约定避免覆盖失败的原样信息。

服务端 metadata 与 artifact 可由不同存储承担。查看实验列表正常不代表模型文件可下载。分别演练数据库备份、artifact 校验、凭据过期和跨租户读取。模型注册关联不可变产物与评估结果，避免只链接临时 workspace 路径。

<a id="topic-6"></a>

### 6. Argo Workflows

Workflow 将任务之间的先后依赖写成图。比如只有准备好数据才能训练、训练完成才能评估、评估通过才允许注册。箭头只朝后，形成 DAG。Argo Workflows 在 Kubernetes 上跟踪这些节点状态，并按配置处理并发和重试。

一个示例是 A 准备 100 MB 特征并写不可变对象，B 拿到对象路径训练，C 再读模型评估。如果 A 已成功，B 因节点重启失败，重试 B 可以使用 A 的同一次输出。若 A 的代码或数据清单改变，需要新的路径或缓存键，防止 B 启动却训练旧数据。错误类别也决定是否重试。网络瞬断可二次试，评估 0.83 未达 0.90 更适合明确结束或更改配置重新提交。注册环节必须能识别同一次版本请求，减少重复写。查看时间线时保留 task ID、外部制品状态和 retry policy。

Argo Workflows 的 DAG 将 `prepare-data → train → evaluate → register` 表达为可审计依赖，适合步骤有输入输出和重试边界的工作流。步骤之间用不可变对象路径、hash、引用参数传递，避免把大权重塞入 YAML 或状态字段。为中间产物标明保留时间、所有权与重跑复用条件。缓存 key 需要包含数据与代码版本，防止重跑复用过期模型。

针对暂时的网络和 API 错误使用受限退避重试，对用户参数或评估失败标记确定性错误。不要让 workflow、Job 和平台三层都进行无上限重试。控制器重启与工作流重放时，注册模型、发送通知、写账单等有副作用的步骤需使用幂等 ID 和可查询的状态。

<a id="topic-7"></a>

### 7. 训练任务提交与状态管理

平台提交请求类似网购下单。客户端得到单号后可以查询进度，是否发货还要看后续事件。训练 API 返回稳定的 run ID，底层执行可能为同一 run 创建多个 attempt。如果平台把用户的每次 HTTP 重试都开成一个新的 run，可能重复训练，导致 GPU 额度和费用翻倍。

例如客户端提交 `requestId=t123`，HTTP 超时并重试。同租户同键且内容相同，应该返回已有 run 的 ID；同键却更换 GPU 数则要明确冲突。控制器第一次创建了 Job 但写数据库记录前崩溃，重启应按稳定资源标识找回，不能仅按“DB 没有状态”再创一个副本。排查 Submitted 很久时，按 run 与 attempt 查队列、Pod、首步和产物。取消操作要在状态更新与底层释放两个阶段提供证据，避免把“已接受取消”显示成“GPU 已释放”。生产对账用 UID 和修订号处理晚到事件。

平台 API 可返回 `202 Accepted` 和稳定的 run ID。请求包括租户、镜像 digest、代码与配置引用、数据版本、训练后端、资源规格和截止时间。不在请求或日志中传明文长期密钥。将鉴权、资源登记、数据/模型权限、镜像 allowlist 和配置校验放在提交路径，再用持久化 outbox 驱动控制器。消息可以重复，控制器用稳定命名、UID 和标签识别已创建的子资源。API 请求超时但子资源成功创建时，可从同一幂等键恢复。

| run 状态 | 对用户的含义 | 前进依据 |
| --- | --- | --- |
| Accepted | 请求验签并已记录 | 企图提交到执行层 |
| Queued | 在队列等待额度/资源 | 队列准入条件 |
| Starting | 已获准，准备 Pod、数据与 rendezvous | 主训练进入首个有效 step |
| Running | 当前 attempt 有训练进度 | 心跳、当前 step、最后 checkpoint |
| Verifying | 训练进程结束，正在验收结果 | 模型与评估清单完整、可读 |
| Succeeded / Failed / Cancelled | 平台终态，带状态码和描述 | 与 attempt、产物和释放一致 |

取消先改变期望状态为 CancelRequested，控制器停止创建新 attempt 并清理当前 run 资源。以资源 UID 与 DB 的 version 或 observed_generation 做 CAS，避免晚到的失败或成功覆盖终止状态。用时序监控接受、排队、准备、首步、结束、验收。人工干预需报告对应动作和已经释放的节点资源。处理 controller 失联后状态对账与 orphan sweep，并用标签范围避免误删其他任务。

<a id="topic-8"></a>

### 8. 数据集管理

数据集是模型训练和评估的输入契约。数据版本不仅是目录名，还要能回答有哪些样本、怎样分成训练和验证、怎样预处理、由哪类身份访问，以及读取这份快照时内容是否保持一致。目录里某个“latest”文件被覆盖，会让相同版本名产生不同结果。

想象清单写着 `images-v5`、1000 项、训练 800、验证 200，并保存各分片校验值。若损坏一个 100 样本分片，平台应在预检报告哪一个路径和预期 hash，避免训练只剩 900 样本继续运行。验证发现训练目录和评估目录都来自同一批用户生成内容时，应按用户或时间边界重新拆分。记录快照和 schema 的兼容关系，以及授权读取对象的前缀。这样错误可定位为数据版本、网络 I/O、权限还是结构变化。吞吐设计再考虑缓存和批量读取。

数据集版本应引用不变清单，最少包含文件路径、hash 或对象版本、分片表、数据 schema、预处理版本、分组拆分算法及许可范围。评估数据与训练数据按正确实体边界拆分，避免同一用户、样本副本或时序未来信息进入两侧。访问平台优先授予当前任务所需数据前缀的临时凭据和只读权限。统一区分“数据不可用”“权限不允许”“schema 变更”和“读取结果并非当前约定版本”。

吞吐评估同时测对象接口、缓存热命中、metadata 请求速率、读字节、格式解码和 dataloader 预取。将样本 ID 或 shard 范围同主训练进度映射，以支持重启消费语义。生产删除需要根据 retention、模型谱系和审计回溯协调，防止留下可查 run 但无法访问的产物或数据。

<a id="topic-9"></a>

### 9. 模型版本管理

训练可能产出多个 checkpoint。模型注册版本应该包含可部署工件和依据，例如权重、词表或特征规则、推理配置、独立评估，以及训练的唯一标识。生产别名类似指引用户到某个当前版本的可更新地址，具体对象应该保持可追溯。

例如 v1 与 v2 都使用同版本 tokenizer，v2 的准确率更高。发布系统把 `production` 从 v1 切到 v2 前，还应把别名解析成不可变版本，记录对应产物摘要，再对 v2 实际做 smoke test。若发现线上输入字段不兼容，回滚不是修改 v2 的文件，而是更新服务确定版本并验证 v1 的契约、P95 和错误率。实验 C 用并发代次与评估哈希演练。生产要提前保留在用与可回退版本、对应容器和运行时依赖，避免想回滚时旧制品已清理。

模型版本绑定权重、分词器、模型配置、代码签名、训练与评估 run、模型卡和兼容运行时。版本内容不可变，候选、生产和回滚使用可更新的 alias 或显式版本指针。服务若根据 alias 找候选版本，发布时先解析为具体 model version/digest 并记录，方便回滚和重现。一个本地 checkpoint 可恢复训练，服务部署包可能只需要合适的权重、配置和 tokenizer，应独立验证 schema/模型接口与 14 的推理测试。

发布门槛建议至少检查 artifact manifest 完整、推理烟测、质量评估、资源需求和可观测准备。跨租户只允许需要的模型访问，评分指标与原始敏感数据分范围。

<a id="topic-10"></a>

### 10. 训练日志管理

训练日志是程序逐步留下的执行记录。有了 run、attempt 与 rank，能把一次训练中的多个进程串起来。时间线特别需要最早的信息。网络 timeout 可能是首个报错的传播结果，并非实际起因。相同错误每秒打出几千行也可能掩盖关键记录。

例如 attempt 2 的 rank 3 在 12:00:03 报 CUDA OOM，rank 0、1 在 12:00:33 报 NCCL 超时。先从 rank 3 的最后一步、输入大小、设备显存查，再对同一步的时间线。若 Pod 已由控制器删除，用集中式日志按 UID 查询已结束 attempt，不能把第二次 Pod 的日志冒充第一次。训练 runner 写模型数据、agent 采集日志、用户查日志要分别授权。保留采集延时和截断状态，与业务日志一起读，才能区分“没产生错误”与“错误记录未抓到”。

日常收集 stdout/stderr 的结构化日志，带 run、attempt、rank、Pod UID、node、UTC 时间、step 和 severity。应用级日志、K8s events、GPU 设备指标和队列事件可以各有采集路径，通过 run ID 关联。按最早的 root cause 排序，防止其他 rank 的 collective 超时淹没第一条 OOM。大量训练时 rank 0 输出聚合指标，其余 rank 保留错误与少量结构化诊断。

筛选数据集、路径或参数中可能包含的凭据或敏感样本，把身份和权限控制到租户与团队。Kubernetes 上 `kubectl logs --previous` 只在可用的前次容器日志下有效，已删除的重试 Pod 要依赖集中式存储。平台 API 流式日志需能回查 attempt、输出截断和数据留存情况，避免把日志采集失败报告成训练失败。

<a id="topic-11"></a>

### 11. 训练失败重试与断点续训

重试的目的，是让临时失败后的训练从已安全保存的进度继续。用户写错配置时，再跑同一份配置通常只会消耗更多 GPU；节点失联或对象存储短时错误时，可以按策略有限重试。若多 rank 训练需要所有进程同步，重启也常以整个 group 为单位。

例如作业每 5 步保存，第 7 步失联，第 5 步已提交。由新 attempt 从 5 完整恢复，重做 6、7。若旧节点回来还在写“最新”，会出现两个版本冲突。平台同时验证旧 attempt 的令牌/租约和发布代次，拒绝过期写入更新活动指针，并保留分离的路径供诊断。只读上一个完成快照时还要检查样本消费、优化器与种子。用实验 A、B 验证错误类型、首个可恢复进度、总重试与计费。为确定性失败设置早退出，为暂时错误设置退避和全局并发限制。

把重试分类成数据/参数错误、容器或模型兼容性、暂时 I/O、节点被回收、设备错误、分布式 timeout 和用户取消。参数缺失或固定 shape 反复 OOM 时优先返回可操作错误，应用配置不变的盲目重试浪费卡时。暂时网络异常或节点掉线从最新已完成 checkpoint 恢复，设置最多次数、总 deadline、退避和租户故障预算，避免大面积重排时打爆存储。

分布式训练常要求成组重启，使用统一 attempt ID，先停止旧 rank 再允许新的 owner 写共同的最新结果。用单 writer lease 或 fenced attempt 支持并发控制，旧任务迟到时只可写它自己的隔离路径。每份 checkpoint 写到不可变目录，所有分片完成以后提交带 hash 的 manifest，恢复只选协议认定完整的版本。将 workload 服务端“已完成”与“可恢复点已验证”的时间分开。

<a id="practice"></a>

## 实践与自测

### 实验 A · 用 Python 标准库模拟可恢复训练与损坏文件

在空实验目录保存 `platform_run.py`。用简单整数状态模拟训练步，重点检查 artifact 提交、跳过半成品、恢复与对照；实际训练可替换成 12 的模型、优化器和采样器状态。这个实验假设本地目录且同一时间只有一个 writer。

~~~python
import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DATA_VERSION = "synthetic-v1"

def json_bytes(data):
    return (json.dumps(data, sort_keys=True) + "\n").encode()

def emit(run, attempt, event, **extra):
    print(json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                      "run": run, "attempt": attempt, "event": event, **extra}),
          flush=True)

def publish_local(path, data):
    temp = path.with_name(path.name + ".inflight")
    temp.write_bytes(data)
    os.replace(temp, path)

def checkpoint(root, state, publish_marker=True):
    step = state["step"]
    base = root / f"checkpoint-{step:04d}"
    data = json_bytes(state)
    publish_local(base.with_suffix(".json"), data)
    if publish_marker:
        digest = hashlib.sha256(data).hexdigest()
        publish_local(base.with_suffix(".sha256"), (digest + "\n").encode())

def latest_checkpoint(root, run, attempt):
    def index(path):
        suffix = path.stem.removeprefix("checkpoint-")
        return int(suffix) if suffix.isdecimal() else -1

    candidates = sorted(root.glob("checkpoint-*.json"), key=index, reverse=True)
    for payload in candidates:
        marker = payload.with_suffix(".sha256")
        try:
            data = payload.read_bytes()
            expected = marker.read_text(encoding="utf-8").strip()
            state = json.loads(data)
            if hashlib.sha256(data).hexdigest() == expected and (
                state["run"] == run
                and state["dataset"] == DATA_VERSION
                and state["step"] == index(payload)
                and isinstance(state["value"], int)
            ):
                return state
        except (OSError, ValueError, KeyError, TypeError):
            pass
        emit(run, attempt, "checkpoint_ignored", file=payload.name)
    return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run", default="training-lab")
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--fail-at", type=int, default=-1)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)

    state = {"run": args.run, "dataset": DATA_VERSION, "step": 0, "value": 0}
    if args.resume:
        state = latest_checkpoint(args.root, args.run, args.attempt)
        if state is None:
            raise SystemExit("No committed checkpoint for the specified run")
    emit(args.run, args.attempt, "started", from_step=state["step"])

    for step in range(state["step"] + 1, args.steps + 1):
        state["step"] = step
        state["value"] += step * 3
        if step == args.fail_at:
            checkpoint(args.root, state, publish_marker=False)
            emit(args.run, args.attempt, "injected_failure", step=step)
            raise SystemExit(26)
        if step % 5 == 0:
            checkpoint(args.root, state)
            emit(args.run, args.attempt, "checkpoint_committed", step=step)

    publish_local(args.root / "result.json", json_bytes(state))
    emit(args.run, args.attempt, "completed", **{"step": state["step"], "value": state["value"]})

if __name__ == "__main__":
    main()
~~~

在 Bash 中分别执行，第二条故意退出 26。

~~~bash
python platform_run.py --root baseline --attempt clean
python platform_run.py --root recovery --attempt first --fail-at 7
python platform_run.py --root recovery --attempt second --resume
cmp baseline/result.json recovery/result.json
~~~

预期第二条写入 checkpoint-0005 的 payload 和 hash，同时留下没有 hash 的 checkpoint-0007。第三条输出 `checkpoint_ignored` 再 `started from_step=5`。最后两份 result.json 一致，10 步 value 为 `3 × (1 + … + 10) = 165`。另在新目录生成第 5 步完整 checkpoint 后改动 JSON 中的 value，不重算 hash，再用 resume 验证会拒绝。这个例子使用原子替换降低单 runner 半写风险。生产还需不变目录、对象存储的独立 manifest、持久性与并发 fencing 设计。

### 实验 B · 在 Kubernetes 上验证 attempt 与 PVC 独立生命周期

在 kind-infra-lab 实验集群预先加载 02 的 `lab-api:v1`，准备默认可用的 StorageClass。本实验用 ConfigMap 挂载上文解释用脚本；生产会随版本化镜像提供脚本。从 `platform_run.py` 所在目录执行：

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace training-lab
k -n training-lab create configmap training-script --from-file=platform_run.py
~~~

将下方保存为 `platform-first.yaml`。fsGroup 是否能让同一个卷写入取决于供应器，在实验前参照 06 章验证。

~~~yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: checkpoint-store
  namespace: training-lab
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 1Gi
---
apiVersion: batch/v1
kind: Job
metadata:
  name: attempt-one
  namespace: training-lab
  labels:
    training.example/run: demo
spec:
  backoffLimit: 0
  activeDeadlineSeconds: 300
  template:
    spec:
      automountServiceAccountToken: false
      restartPolicy: Never
      securityContext:
        runAsUser: 10001
        runAsGroup: 10001
        fsGroup: 10001
      containers:
        - name: train
          image: lab-api:v1
          command: ["python", "-u", "/lab/platform_run.py"]
          args: ["--root", "/state/demo", "--run", "demo", "--attempt", "first", "--fail-at", "7"]
          volumeMounts:
            - name: script
              mountPath: /lab
              readOnly: true
            - name: state
              mountPath: /state
      volumes:
        - name: script
          configMap:
            name: training-script
        - name: state
          persistentVolumeClaim:
            claimName: checkpoint-store
~~~

执行 `k apply -f platform-first.yaml`，用 `k -n training-lab wait --for=condition=failed job/attempt-one --timeout=120s` 与 `k -n training-lab logs job/attempt-one` 验收第一次失败。若因卷 Permissions 提前失败，先修复实验供应器授权，不用成功的测试日志代替。复制其中 Job 文档为 `platform-second.yaml`，改名 `attempt-two`，args 中将 `first` 改为 `second`，把最后两项 `"--fail-at", "7"` 换成 `"--resume"`，保留同一 run 和 PVC。确认第一任务已终止再 apply 第二个：

~~~bash
k apply -f platform-second.yaml
k -n training-lab wait --for=condition=complete job/attempt-two --timeout=120s
k -n training-lab logs job/attempt-two
k -n training-lab get job,pod,pvc -o wide
~~~

两个 Job 对应不同 attempt，run 标签一致。第二次应略过未提交的第 7 步，从第 5 步恢复，最终输出 165。记录 Job UID、Pod 退出码、恢复起点和完成日志，附上 PVC 回收策略。只在专用实验 context 下用 `k delete namespace training-lab` 清理，并先保留需要的日志与证据。

### 实验 C · 模型版本发布需要证据、并发控制和回滚

训练完成后，在候选版本和生产别名之间增加一次可审计发布。每个候选版本绑定训练 run、attempt、不可变数据集版本、镜像摘要、产物内容摘要与独立评估证据。评估记录也应绑定被评估的产物摘要，避免换了文件继续复用旧评分。在发布时用比较并交换推动别名代次，两个流水线同时操作时只有拿到正确代次的更新成功。

下列 Python 3 示例用临时目录放置两份教学产物和 SQLite 账本。将代码保存为 `release_lab.py` 后运行。示例将 file hash、数值门槛和别名并发分别验收，不连接真实 registry 或生产流量。

~~~python
from contextlib import closing
import hashlib
import math
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

def digest(data):
    return hashlib.sha256(data).hexdigest()

def make_release(version, data, score):
    checksum = digest(data)
    return {
        "version": version,
        "run": "run-demo-" + version,
        "attempt": 2,
        "train_dataset": "train-snapshot-v1",
        "image_digest": "sha256:" + digest(b"example-build"),
        "artifact_sha256": checksum,
        "evaluation": {"dataset": "heldout-v1", "metric": "accuracy",
                       "score": score, "evaluated_sha256": checksum},
    }

class Conflict(RuntimeError):
    pass

def publish(db, meta, artifact, expected_generation, actor, reason):
    result = meta["evaluation"]
    checksum = digest(artifact.read_bytes())
    if checksum != meta["artifact_sha256"] or checksum != result["evaluated_sha256"]:
        raise ValueError("checksum or evaluation lineage mismatch")
    score = result["score"]
    if (result["dataset"] != "heldout-v1" or result["metric"] != "accuracy"
            or not math.isfinite(score) or not 0.90 <= score <= 1.0):
        raise ValueError("evaluation gate failed")

    with db:
        cursor = db.execute(
            "UPDATE aliases SET version=?, generation=generation+1 "
            "WHERE name='production' AND generation=?",
            (meta["version"], expected_generation),
        )
        if cursor.rowcount != 1:
            raise Conflict("generation changed")
        db.execute("INSERT INTO audit VALUES (?, ?, ?, ?, ?)",
                   (expected_generation + 1, meta["version"], actor, reason, checksum))

def expect_exception(error_class, call):
    try:
        call()
    except error_class as error:
        print("blocked:", error)
    else:
        raise AssertionError("release was incorrectly accepted")

with TemporaryDirectory() as directory:
    root = Path(directory)
    with closing(sqlite3.connect(root / "registry.db")) as db:
        db.executescript("""
            CREATE TABLE aliases (name TEXT PRIMARY KEY, version TEXT, generation INTEGER);
            CREATE TABLE audit (generation INTEGER PRIMARY KEY, version TEXT, actor TEXT,
                                reason TEXT, checksum TEXT);
            INSERT INTO aliases VALUES ('production', NULL, 0);
        """)
        first, second = root / "v1.bin", root / "v2.bin"
        first.write_bytes(b"model checkpoint v1")
        second.write_bytes(b"model checkpoint v2")
        v1 = make_release("v1", first.read_bytes(), 0.92)
        v2 = make_release("v2", second.read_bytes(), 0.94)

        publish(db, v1, first, 0, "deploy-a", "first healthy release")

        second.write_bytes(b"damaged artifact")
        expect_exception(ValueError, lambda: publish(db, v2, second, 1, "deploy-b", "candidate"))
        second.write_bytes(b"model checkpoint v2")

        weak = make_release("v2", second.read_bytes(), 0.88)
        expect_exception(ValueError, lambda: publish(db, weak, second, 1, "deploy-b", "candidate"))

        publish(db, v2, second, 1, "deploy-b", "approved candidate")
        expect_exception(Conflict, lambda: publish(db, v1, first, 1, "deploy-a", "stale rollback"))
        publish(db, v1, first, 2, "oncall", "validated payload contract regression")

        current = db.execute("SELECT version, generation FROM aliases").fetchone()
        history = db.execute("SELECT generation, version, reason FROM audit ORDER BY generation").fetchall()
        print("current:", current)
        print("history:", history)
        assert current == ("v1", 3)
        assert [row[1] for row in history] == ["v1", "v2", "v1"]
        backup = "\n".join(db.iterdump())
        assert "stale rollback" not in backup
~~~

预期看到三次阻止结果，分别是哈希校验、评估门槛和旧代次更新。成功记录为代次 1 → v1、代次 2 → v2、代次 3 → v1。回滚通过发布一次新代次完成，历史记录保留。临时目录会自动清理。要为项目保留证据，可将 stdout 导出到自己的实验日志。

| 接入生产时补充的证据 | 发布与回滚判据 |
| --- | --- |
| 制品在版本化对象存储中可重复读取，commit manifest 带签名和完整 hash | 只将通过 IAM、校验和独立评估的同一不可变对象版本交给服务 |
| 审计保存旧版本、目标版本、人或服务身份、理由、状态代次 | 重放同一发布请求时配合幂等键，失败时重新读取实际生产版本 |
| 线上部署版本、健康探针、代表性流量、质量和资源 | 将别名解析为明确版本，再做 canary、灰度或重新部署；别名变化本身不会切换已有实例 |
| 模型、运行时与请求契约可向后兼容 | 提前确认旧模型包和镜像仍可拉取，查看旧流量恢复的 P95、错误率和业务指标 |

为当前 demo 加一项并发验证，让第二个发布请求在主事务前读同一个代次，再检查只有一个成功。制品的完整性验证与更新之间存在时间窗口，生产使用不可变对象版本、短期凭证和受控的评估服务缩小风险。数据库事务只对发布元数据生效，网络部署和流量切换要通过状态调谐、幂等推进与回滚验证闭环。示例使用 SQLite 实现代次检查，实际 registry 执行需核对其原子更新和审计保证。[MLflow 模型注册与发布流程](https://mlflow.org/docs/latest/ml/model-registry/workflow/)

<a id="review"></a>

## 生产设计与资深面试

| 面试场景 | 需要完整说出的模型 | 验收证据 |
| --- | --- | --- |
| 设计数十团队的训练控制面 | 租户身份与预算、API 幂等、可恢复调谐、队列与执行、数据权限、作业可观测、成本与 retention | 重复提交只运行一次、控制器重启后对账、跨租户请求拒绝、故障任务可恢复 |
| 提交成功很久但没有训练进度 | API 到首步的状态时序、队列、Pod、挂载、数据、rendezvous | 用同 run ID 完整重建时间线，说明最先增长的阶段延迟 |
| 节点集体故障导致训练无限重试 | 故障分类、退避、上限、成组重启、checkpoint 与全局并发阈值 | 错误注入后最大并发、恢复时间、重算时间和 SLO |
| 业务训练结束后拿不到可部署模型 | 检查 artifact 事件、权限、校验清单、注册、别名解析 | 记录 model version → run/attempt → dataset 和镜像，重跑 smoke test |

构建作品集时优先完成可运行的薄切片：同一逻辑 run 在两个 attempt 间保持身份，自动保存状态，失败后只恢复完整 checkpoint，成功后产出不可变 artifact 和指标。再加入队列、Trainer/Ray adapter 与集中日志。演示报告应带实现图、事件日志、对照结果、环境限制、已知失败边界和一次恢复用时。区分本地实验、团队测试和真实生产承担范围。

- [ ] 能用一次失败重跑展示滚动生命周期、对应的存储证据与产物验收。
- [ ] 能解释在控制面崩溃与 API 超时后，如何保证一个用户请求只产生一个逻辑任务。
- [ ] 能把一次模型发布回溯到画像配置、数据版本、训练镜像、执行 run 与评估结果。
- [ ] 能选择只用 Job、Kubeflow Trainer 或 RayJob 的适用情景并说明迁移代价。

## 分层自测

1. **入门。** 为什么 run=demo 的 attempt 2 可以成功，而 attempt 1 的失败必须留存？思路是用 run 看用户任务，用 attempt 看每次执行的机器和错误。随后用训练进度和校验清单封闭“最终成功”的含义。
2. **动手。** 在实验 A 改坏 step 5 的数据但保留原 hash，预测程序会怎样。校验证据匹配失败，应拒绝恢复；另做 step 7 无标记版本，确认保持可恢复的 step 5 时能正确选择。区分故障退出码与训练最终结果。
3. **诊断。** 有 Run 记录没有模型工件。按 Pod 日志、上传完成事件、manifest、对象版本与权限顺序找第一个缺失条件。用同一预期 digest 下载验证，能定位是上传、发布还是访问失败。
4. **资深。** 两条发布流水线同时认为生产代次等于 2，打算切不同模型。演练实验 C 的冲突，让只有拥有正确代次的更新提交。对落败请求重新读版本，不自动覆盖。补充服务端灰度、失败时回到旧版本、旧流量恢复的监控阈值和审计。

## 官方参考

- [Kubeflow Trainer Runtime](https://trainer.kubeflow.org/en/latest/operator-guides/runtime.html)
- [Kubeflow Trainer v2 迁移](https://trainer.kubeflow.org/en/latest/operator-guides/migration.html)
- [Kubeflow TrainJob 生命周期](https://trainer.kubeflow.org/en/latest/user-guides/trainjob-lifecycle.html)
- [KubeRay RayJob Quickstart](https://docs.ray.io/en/latest/kuberay/getting-started/rayjob-quick-start.html)
- [JupyterHub 用户资源](https://z2jh.jupyter.org/en/stable/jupyterhub/customizing/user-resources.html)
- [MLflow Tracking](https://mlflow.org/docs/latest/ml/tracking/)
- [MLflow Model Registry](https://mlflow.org/docs/latest/ml/model-registry)
- [Argo Workflows 重试](https://argo-workflows.readthedocs.io/en/latest/retries/)
- [Kubernetes Job](https://kubernetes.io/docs/concepts/workloads/controllers/job/)
