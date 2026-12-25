# 10 Kubernetes GPU 管理

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./09_GPU_CUDA.md) · [下一章](./11_AI_Scheduling.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [生产排障与资深面试](#review)

<details>
<summary>展开本章 12 个知识点</summary>

- [1. GPU 容器运行环境](#topic-1)
- [2. NVIDIA Device Plugin](#topic-2)
- [3. NVIDIA GPU Operator](#topic-3)
- [4. K8s Device Plugin 工作原理](#topic-4)
- [5. GPU 资源申请与分配](#topic-5)
- [6. GPU 节点标签与调度](#topic-6)
- [7. GPU 资源配额](#topic-7)
- [8. GPU 共享与隔离](#topic-8)
- [9. MIG](#topic-9)
- [10. Time-Slicing](#topic-10)
- [11. MPS](#topic-11)
- [12. DCGM GPU 监控](#topic-12)

</details>

**辨认三种“数量”。** 节点上插了几张物理卡、调度器看见多少可分配资源、容器里实际能用几张卡，需要在三个位置分别核对。例如一台两卡机器上只有一张健康卡对外提供服务，节点的可分配量可以是 1。后面出现的设备插件负责上报及协助分配，Operator 负责按配置管理相关组件，DCGM 用来观测设备状态。

**学习目标** 能部署或接管 Kubernetes GPU 节点池，追踪从设备发现、节点资源声明到容器内核执行的链路，设计独占与隔离策略，并为驱动升级、故障和容量回收提供能演练的方案。

## 环境与资源模型

本章以 Linux GPU 节点和经典 Device Plugin 资源为主。在当前普通 CPU kind 上做资源声明、配额和 Pending 对照。GTX 1650 / WSL2 可单独练习 CUDA 与兼容的容器 GPU 测试，不能代替原生节点的 GPU Operator、MIG、DCGM 和多卡验收。生产应按 GPU 型号、镜像、OS、内核、驱动分支、CRI 和工具包建立测试矩阵，锁定实际验证过的版本。

~~~text
节点驱动 → Toolkit / CRI → Device Plugin → kubelet → Node.status
                                                   ↓
Pod spec → API/配额 → 调度器 → 绑定节点 → kubelet Allocate → 运行时注入 → 应用
~~~

## 学习顺序与环境

回忆 [第一课](./starter/README.md) 第三部分的 Kubernetes 部署。写出 YAML、集群接收、Pod 被放到节点、容器开始运行，分别发生在不同层。现在为训练任务多申请一种资源，任何一步都可能停住。练习用第一条证据确定应该查哪一层。

| 阶段 | 先做什么 | 得到什么 |
| --- | --- | --- |
| 看懂申请 | 读 1、2、4～7，画一个申请从 kubelet 到设备的流程 | 用纸笔解释可用、已借、团队可申请三种数量 |
| 无 GPU 练习 | 有 CPU kind 时做实验 A，尚无集群时用 5、7 的数字演算 | 能判断拒绝与 Pending 对应哪一步。保留模拟结果与实测结果的区别 |
| 单卡验证 | 匹配环境下做实验 B，并回看 [09 CUDA](./09_GPU_CUDA.md) | 先枚举设备，再运行实际计算，保存卡 UUID 和运行时版本 |
| 设计与变更 | 读 8～12 和实验 C，然后看 [11 队列](./11_AI_Scheduling.md) | 把共享、隔离、容量与驱动升级变成可量、可暂停、可回滚的方案 |

## 核心知识

<a id="topic-1"></a>

### 1. GPU 容器运行环境

第一课的 Python 服务只需要 CPU。把镜像原样放到装有显卡的机器上，容器仍然运行同一段 CPU 代码。要借到 GPU，需要程序会用 CUDA，宿主驱动能控制 GPU，容器 runtime 以受控方式暴露设备，Pod 又获得明确的设备申请。可以把这个链路理解成四次资格检查。

例如宿主 `nvidia-smi -L` 列出两张卡，Pod 申请一张。预期 Pod 只看到分配的那张，并在实验 B 的 (16 × 16) 矩阵乘法中得到 16.0。宿主能列卡，Pod 却报 `failed to create container`，先从 Events 看是不是 CRI handler 和注入配置。Pod 可运行且有卡，程序执行仍报某架构不支持时，用同一设备和已知正常镜像复验，定位 CUDA 依赖。用已有 CPU 容器顺手测 `nvidia-smi` 失败，只能作为控制组。需要 GPU 的真实任务还要运行一个 kernel。

宿主侧驱动提供设备能力，用户镜像提供应用和框架依赖，Toolkit 协助通过运行时暴露设备与驱动库。不同环境可能使用 NVIDIA runtime handler、默认 runtime 或 CDI 注入；基于节点池实际的 RuntimeClass、CRI 和设备插件策略验证。容器内 `nvidia-smi -L` 只能验证枚举；再用受支持框架的实际 FP32 算子确认计算。

现场排查先比较三个视角。登录 GPU 节点记录驱动和物理 UUID。通过节点运行时的只读方式确认 handler 或 CDI 配置。最后以和业务 Pod 相同 runtime、资源和镜像验证，避免把宿主 Docker 测试误认为 kubelet 使用的 containerd 测试。没有权限访问节点时收集 Pod Events、插件组件日志和平台团队的设备健康报告。

<a id="topic-2"></a>

### 2. NVIDIA Device Plugin

Kubernetes 默认能读取节点 CPU 和内存，厂商插件负责报告另一种资源，例如 NVIDIA GPU 的整数个数。设备插件会向 kubelet 发布节点里的卡以及健康信息，便于调度看到能借几张。节点上显示卡型的标签帮助选机器，标签和可分配计数分别承担不同职责。

比如一台节点有 8 张卡，Capacity 和 Allocatable 都报 8，绑定的三个 Pod 分别申请 2、1、4 张，按同一个整卡资源名看只剩 1 张。某张卡出现设备故障后，插件可能让 Allocatable 变为 7，而节点 Ready 依旧为真。对未调度 Pod，`kubectl describe node` 的已申请资源与 `describe pod` 的事件可以共同证明余量不足。若新加节点具有卡型标签却无资源，检查插件是否实际落在该节点、是否能探测设备、是否完成 kubelet 注册。查看卡数时同时记录 resource key，MIG 与共享配置下资源名和物理量可能差异很大。[Kubernetes 设备插件文档](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)

插件一般通过 DaemonSet 落到 GPU 节点。GPU Feature Discovery 提供型号、MIG 等标签，暴露资源和贴标签是不同动作。看到节点标签有 GPU 但 Node Allocatable 缺失时，检查插件实例是否正确放置、进程能否访问 NVML 或合适设备，以及 kubelet 注册情况。用以下命令区分资源类型与贴标签，仅在正确实验 context 读取。

~~~bash
kubectl get nodes -o custom-columns='NAME:.metadata.name,GPU:.status.allocatable.nvidia\.com/gpu'
kubectl get pods -A -o wide
kubectl describe node GPU_NODE
~~~

Capacity 反映 kubelet 报告的总资源，Allocatable 反映分配能力，其中可能扣去被插件标记为不健康的设备。Allocatable 不会随 Pod 使用量直接递减。可估算调度余量为该资源的 Allocatable 减已绑定 Pod 的有效请求。设备故障可能影响存量容器，即使 Node Ready 也需看设备健康。

<a id="topic-3"></a>

### 3. NVIDIA GPU Operator

如果每台新显卡节点都靠人工安装驱动、工具包、插件和监控，很容易漏掉一步或版本不一致。Operator 是在集群里对照声明反复确认状态的程序。GPU Operator 根据它管辖的资源部署需要的组件，节点负责驱动及硬件，运行时负责启动容器，插件负责设备分配。

假设新旧两批节点都报 Ready，旧节点可分 8 GPU，新节点始终为 0。先看新节点到底有没有驱动组件，再看 Toolkit、设备插件和 NVIDIA 验证器，找第一个未通过的地方。若平台镜像已经有驱动，先核对 operator 是否应该管理该层，避免两套更新纠缠。环境升级先固定旧配置和样本镜像，在试点采集物理设备 UUID、已加载驱动、新旧 Pod compute 和监控的一致性。节点管理、OS 和 Operator 各有升级权限时，明确由谁负责重启、节点替换与业务恢复。实验 C 给出容量限制和回滚证据。

GPU Operator 通过 operator 与 ClusterPolicy 等资源协调 driver、Container Toolkit、Device Plugin、Feature Discovery、DCGM Exporter、验证器和 MIG Manager 等组件。平台应给每层明确所有者。例如节点镜像预装驱动时，根据版本配置 operator 跳过驱动管理，确保内核升级和驱动装载由镜像/节点团队管理。某层是否可以跳过，需要以匹配发行版的文档和验证组件为依据。

上线建议以异构小池为单位。固定 chart、驱动和工具包版本 → 对照渲染条件 → 一台试点节点验证 → 检查 CUDA canary 和 DCGM 目标 → 扩批。记录哪些 Pod 能迁移、训练最近 checkpoint、在线服务剩余容量与回滚节点镜像。驱动变更有时需要 drain 或重启，先给调度和服务恢复留余量。排查 operator 显示不就绪时，按 operand 和节点拆分，比较一个健康节点与一个失败节点的镜像、Node labels、内核和验证器日志。

<a id="topic-4"></a>

### 4. K8s Device Plugin 工作原理

Device Plugin 是一套 Kubernetes 与设备厂商之间的约定，NVIDIA Device Plugin 则是其中一种实现。将它拆成“告诉集群我有什么”和“容器使用时给它装好环境”就好理解。前半段报告可用资源给 kubelet，调度时要有相应计数。后半段节点选具体设备，使用运行时暴露给容器。

例如集群有 A、B 两个节点，各报 4 张整卡。有 Pod 请求 2 张，scheduler 将 Pod 绑定 A，节点 kubelet 可实际选择 A 的 GPU UUID u1/u3。看到 `.spec.nodeName=A` 说明已经跨过调度；此时出现 Allocate 错误优先查 kubelet 和插件。若一直没有 nodeName，先查节点资源、污点、选择器和卷拓扑。节点重启时插件要重新建立注册关系，状态没有恢复时查注册事件和组件日志。生产有 DRA 路径时，自动化需了解本环境发布的是扩展资源还是 ResourceClaim。读分配证据按相应 API 获取。[Device Plugin 注册与监测](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)

插件启动后，向 kubelet 的设备插件端点登记资源名和 socket。kubelet 通过 ListAndWatch 得知设备 ID、健康状态和可选拓扑。调度器主要依据节点汇总的扩展资源选择节点，在容器创建前 kubelet Device Manager 选择实际设备并调用插件 Allocate。Allocate 响应可带设备、挂载、环境变量、注解或受支持的 CDI 引用。插件可实现 GetPreferredAllocation 或 PreStartContainer，视版本与配置而定。

这一分工解释了两类故障。**FailedScheduling** 表示还没有节点可绑定。绑定后出现设备分配或 runtime 错误，优先查 kubelet、插件与运行时。Kubelet PodResources API 可用于合规地读取已分配设备映射并提供给节点采集器。它是节点侧端点，应由受控 agent 使用。设备 ID 与可见逻辑序号可能不同，关联时保留 UUID。若环境使用 DRA，需另查 ResourceClaim、DeviceClass、驱动发布资源与运行时支持。这里的 Device Plugin 示例不能直接当作 DRA 清单。

<a id="topic-5"></a>

### 5. GPU 资源申请与分配

第一课的 Pod 只用了普通 CPU，所以一台机器可以在分时调度下同时运行很多份。整卡申请把 GPU 作为不能拆零使用的计数，scheduler 按 Pod 的申请以及节点剩余量做匹配。选中设备之后，进程才可以向这一设备提交 CUDA 工作。

集群有两个节点各剩 2 张卡，单个 Pod 申请 `nvidia.com/gpu: 4` 时，没有任何节点完整满足，结果是 Pending。若训练可以拆成两个需要 2 卡的 Pod，仍需训练框架提供进程同步、数据网络和故障策略。另一例是容器在已分到的一张卡上尝试把 9 GiB 参数放入 8 GiB 显存，申请计数满足也会 OOM。排查先确认是 Pod 调度失败、设备访问失败还是显存容量不足，再查 CPU quota、主机内存与容器退出状态。下载速度也可能主导启动，即使 GPU 数正确。

Kubernetes 扩展资源使用整数计数，例如 `nvidia.com/gpu: 1`。GPU 资源一般写于容器 limits，省略 requests 时其值与 limit 相同。若显式写两者，必须相等。一个 Pod 请求四张整卡通常要求单个候选节点上有四张同类可分配卡；跨节点训练需要多个 Pod 与对应训练运行时。GPU limit 提供设备计数语义，显存需求需要通过资源类型、MIG profile 或平台准入建模。CPU、内存、共享内存和存储准备也影响 GPU 作业实际可运行。

<a id="topic-6"></a>

### 6. GPU 节点标签与调度

标签为节点附加业务属性，例如型号、内存规格和使用池。选择器让任务声明必须在哪类节点执行，亲和性可以表达倾向。污点帮助节点拒绝不相容的 Pod，容忍意味着这个 Pod 可以待在该节点。标签、污点与资源余量是不同条件。

假设 A 节点有 4 张 GPU，标记 `pool=dedicated`；B 有 8 张 GPU，标记 `pool=shared`。一个整卡服务明确选择 dedicated 和申请一张 GPU。若 A 的污点值为 `gpu=dedicated:NoSchedule` 而 Pod 没有对应容忍，它仍会 Pending。补上容忍后，匹配标签且有空余的 A 才会入选。若只在清单中加容忍、没有选择器，就要核对会不会落到共享池。生产危害是卡型标签错误导致新任务运行于不同容量机器。通过节点资产标识和实际设备信息定期对账，维护有证据的池边界。

使用清晰的业务标签来表达池和合适的硬约束，再用设备标签提供可观测性。例子是 Pod 同时请求一张 GPU 并以 `nodeSelector` 选择 `training.example/pool: dedicated`。在 GPU 池上使用 taint 阻止普通工作流随意进入，GPU workload 使用匹配 toleration。toleration 仅允许进入，无法保证目标池；需要 nodeSelector 或 affinity。多卡作业进一步考虑节点内部 PCIe/NVLink 域、机架网络、NUMA 和数据卷拓扑。

<a id="topic-7"></a>

### 7. GPU 资源配额

配额类似团队可以登记的资源上限。即使节点空闲，团队申请达到上限也会被拒。即使团队额度充足，节点已没有合格资源也只能等待。配置时先明确约束是 API 允许创建的上限、队列准入预算，还是计费侧的使用量限制。

例如 `team-a` 的整卡 quota 是 4，绑定的两个 Pod 各请求 2，创建第五张会被 API 拒绝。若改为 6、但集群没有空闲整卡，新 Pod 可以创建，进入 Pending。在上层 controller 负责建 Pod 时，用户也可能先看到 Job 创建成功，需要去读 Job 的 `FailedCreate` 事件。命名空间 quota 在实验 A 可离线用单集群 CPU 复现。生产应明确同一标识是否是共享访问、整卡或 MIG profile，把共享档位与计费权重独立记录，一张共享访问不自动等于一张物理卡。

命名空间 `ResourceQuota` 可使用 `requests.nvidia.com/gpu` 等实际扩展资源名。超额创建 Pod 可被 API 拒绝。上层 Deployment/Job 对象有时创建成功，子 Pod 创建失败，需查其事件。通过配额的 Pod 仍可能因物理容量、标签、污点或 CPU/内存约束进入 Pending。ResourceQuota 的作用域和 Kueue/Volcano 的队列预算分别决定 API 接纳与可运行资源。多租户用量统计应区分卡数、共享访问数和 GPU 小时。

<a id="topic-8"></a>

### 8. GPU 共享与隔离

两份 Python 服务使用同一机器时，保护级别从共享 CPU 时间到隔离文件逐步增加。GPU 也要选择哪些资源可共享。常见需求有开发团队每个人能打开 Notebook、线上推理 p95 稳定、不同租户的显存或故障互不影响。先把目标写成可测条件，才能判断整卡、MIG、分时或 MPS。

举例划分 8 张支持目标功能的卡，2 张留给要求稳定 P99 的服务、其余用于低峰训练与开发。给开发池配置共享，测试 A 独占、B 独占与并发三组，若并发后总请求数从假设每秒 10 提到 15，但关键请求 P99 从 80ms 涨到 550ms，则共享策略只适用于目标允许这个尾部的队列。强业务隔离额外要求 namespace、网络与数据权限。同类型共享设备即使某个实验吞吐更高，仍要验证版本、异常影响、监控归属和排队变化。

| 策略 | 分配语义 | 典型用途 | 主要风险与监控 |
| --- | --- | --- | --- |
| 整卡 | 分配独占设备 | 大训练、时延严格的在线推理 | 卡级碎片和小时成本。按 UUID 统计物理容量 |
| MIG | 按硬件支持的实例规格分区 | 资源边界明确的小推理或互相隔离的任务 | profile 碎片、调整中断、业务可能不支持实例 |
| Time-Slicing | 发布同设备的多个共享访问份额 | 低频开发、小批量实验 | 无硬件隔离保证。共享显存争用和尾延迟要压测 |
| MPS | 通过控制服务协同 CUDA 进程 | 小 kernel 多进程且有容量干预需求 | 兼容与隔离限制需按版本验证，观察干扰和进程级使用 |

设计时先定义问题。要求的隔离是显存硬边界、错误影响范围、性能稳定性，还是“能安排更多低频任务”。GPU 分配也不替代 Kubernetes 身份、容器、网络与数据隔离。可用不同池名或资源名避免应用将共享设备误作整卡。

<a id="topic-9"></a>

### 9. MIG

MIG 可以在支持的 GPU 上切出预先定义的硬件实例，让任务取得特定处理能力与显存。它像切分一台大机器成若干已规定规格的小机器。可切类型与可同时组合的布局由设备确认。应用查看实例 API 的语义也会有所不同。

例如在常见受支持的 A100 40 GB 配置中，`1g.5gb` 是一种规格名，用户若申请这种小实例，应把应用峰值显存压在其实例预算内。实际模型若需要 8 GiB，即使库存在同卡其他小实例，也不能把两个切片随意拼成一份单模型显存。用正在使用的 profile 与训练实际可用的显存做验收，检查电源、固件和 MIG Manager 等边界。调整 profile 前确认节点常驻推理任务可以迁出，重配后重新检测资源发现、端到端计算与指标映射。不能用普通 GTX 1650 完成 MIG 实操，先在纸面推导布局与资源名。[官方 MIG 用户指南](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)

MIG 在支持的 GPU 内创建有限种类的实例规格，实例拥有相应计算与显存资源。同一张卡能组成哪些 profile 组合受到硬件布局限制。GPU Operator 的 `single` 策略可将满足同质配置要求的 MIG 设备以 `nvidia.com/gpu` 呈现；`mixed` 可用具体 profile 名如 `nvidia.com/mig-1g.10gb`，适合并存场景。先在节点确认实际 profiles，再编写 Pod 清单与队列 flavor。变更时按节点池隔离试点，先迁移或停止在用 workload，等待 MIG Manager 状态收敛。验证 UUID、实例规格、资源数量、Prometheus 指标与恢复能力。

<a id="topic-10"></a>

### 10. Time-Slicing

Time-Slicing 让多个应用轮流使用同一张物理卡，调度层可报告多个可申请名额。可以先类比同一个办公室分配了四张预约票。四张票代表有四个使用资格，设备显存仍由这些进程共同使用。该策略适合负载低或允许波动的开发流程。

假设单张 16 GiB 卡配置 4 个共享访问。两应用分别企图占 10 GiB 与 9 GiB，预期并发时可能因显存耗尽失败，哪一个失败取决于当时的分配。两个低频、各峰值约 2 GiB 的实验则可能并行并提高可用性。把同时访问数调高以前，先固定同负载做单任务、两任务和满访问数量的逐组实验。记录物理卡 UUID、错误、P95 和真实完成量。发生干扰时先用资源名与 quota 阻止新共享请求，保留适合生产 SLO 的整卡队列。

Device Plugin 为一种 GPU 资源配置每物理设备的共享访问数。假设 4 张设备、每设备 4 个共享访问，会报告 16 个访问请求，并不代表 16 张设备。启用 `renameByDefault` 可让共享资源带 `.shared` 后缀，配额与队列必须按真实资源名同步。插件支持时可用 `failRequestsGreaterThanOne` 避免用户把多个共享请求误当性能保证。做 A 单跑、B 单跑、A/B 同跑三组实验，对照可完成任务数、p95、峰值显存和错误率。时延敏感服务可在显存不足或干扰显著时回退独占池。

<a id="topic-11"></a>

### 11. MPS

MPS（Multi-Process Service）让若干 CUDA 应用通过共享控制服务并发使用 GPU，借此提高小计算并行占用并减少一些上下文切换开销。与分时相比，MPS 可在支持的配置下为进程控制部分计算与显存资源。租户、进程、硬件故障与吞吐隔离仍需要分开验证。

例如两个脚本每次只做约占设备 20% 可用容量的小 kernel，分别观察单跑吞吐与同跑总吞吐。若总吞吐改善且 P95 合格，才把类似负载迁入此池。若一个进程每次把计算单元吃满，另一个一直等，尝试 MPS 的收益就需要实验。把插件的适用限制包括设备类型、MIG 状态与版本写到变更记录。无法控制任务可信度或需要强隔离时，把独占卡或满足要求的 MIG 实例作为候选，把故障边界和运维代价一起评估。[NVIDIA Device Plugin 的共享模式](https://github.com/NVIDIA/k8s-device-plugin#shared-access-to-gpus)

MPS 控制服务协调多个 CUDA 客户端在同一 GPU 上并发，适合有多个小计算进程的受控环境。NVIDIA Device Plugin 的 MPS 模式与 time-slicing 在资源控制方式上不同，具体限制、支持级别与设备范围以部署版本的说明为准。预先验证所用 GPU、MIG 模式、CUDA 程序与指标。遇到吞吐不上升时检查实际并发、kernel 无法重叠的原因，以及数据供给和 CPU 的瓶颈。对多租户先评估共享服务的故障边界。

<a id="topic-12"></a>

### 12. DCGM GPU 监控

DCGM 提供设备监控数据，Exporter 将选定值供 Prometheus 抓取。可据此查某节点的显存、功耗、温度及支持的错误类事件。其价值在于把“它很慢”细化到哪个租户、哪张装置、用什么资源，通过时间和批次比较触发点。

假设两个共享 Pod 的记录都带着同一张 GPU-1 的 80% 活跃度，第三张 GPU-2 报 20%。按两张卡平均是 50%。若直接平均三条容器关联序列，`(80 + 80 + 20) / 3 = 60%`，重复计算了 GPU-1。先核对每条序列的 granularity，再按物理设备去重或按实例分析。故障时若 Exporter 目标失去抓取，应同时看 `up` 与数据新鲜度。指标变化后复查节点、Pod 和应用的计算探针，再决定是否停止新分配。恢复节点要验证设备报告、可分配量与代表性任务一起恢复。

DCGM Exporter 暴露设备度量，常见字段包括核心活跃度、显存占用、温度、功耗以及设备错误相关信息。采集字段因硬件、配置、驱动和 collector 版本变化。将 `cluster/node/gpu_uuid` 与 `namespace/pod/container` 对齐，并区分物理卡、MIG 实例和共享分配。物理 GPU 利用率跨关联的多个 Pod 标签时可能重复，按设备去重后再计算集群平均。接入后同时检查 `up`、指标缺失、数据新鲜度以及实际 GPU UUID。为设备失效定义“发现 → 禁止新分配 → 替换/修复 → 运行验证 → 恢复接纳”的闭环。

<a id="practice"></a>

## 实践与自测

### 实验 A · 在 CPU kind 对比配额拒绝和调度失败

在只用于此练习的 kind-infra-lab 上创建一个实验命名空间。需要 Bash、kubectl 与 02 的 `lab-api:v1` 镜像（提前加载），当前环境无需 GPU。

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k get nodes -o custom-columns='NAME:.metadata.name,GPU:.status.allocatable.nvidia\.com/gpu'
k create namespace gpu-lab
k -n gpu-lab create quota gpu-budget --hard=requests.nvidia.com/gpu=1
~~~

将下方保存为 `gpu-scheduling.yaml`。

~~~yaml
apiVersion: v1
kind: Pod
metadata:
  name: gpu-scheduling
  namespace: gpu-lab
spec:
  restartPolicy: Never
  containers:
    - name: lab
      image: lab-api:v1
      command: ["python", "-c", "print('scheduled')"]
      resources:
        requests:
          cpu: 100m
          memory: 64Mi
        limits:
          nvidia.com/gpu: 2
~~~

先用 `k apply --dry-run=server -f gpu-scheduling.yaml` 观察配额拒绝。将 2 改为 1，`k apply -f gpu-scheduling.yaml` 应创建 Pod。普通 CPU 节点无 GPU 时，`k -n gpu-lab describe pod gpu-scheduling` 应看到 FailedScheduling 与 GPU 资源不足。再保存一份命名为 `cpu-scheduling`、移除 GPU limits 的版本，对照正常运行结果。

~~~bash
k -n gpu-lab get pod -o wide
k -n gpu-lab describe quota gpu-budget
k -n gpu-lab logs cpu-scheduling
k delete namespace gpu-lab --wait=true
~~~

这组实验只验证 Kubernetes 资源模型。资源发布、Allocate、设备隔离和 CUDA 执行仍需物理 GPU 实验。

### 实验 B · 在托管或独立 GPU 节点验证设备注入

在专用 GPU 实验集群中先核对连接目标与节点资源。若平台已提供节点、Toolkit 和插件，沿用当前配置。下面示例适用于整卡资源名与默认 RuntimeClass 满足平台设置的环境。BUSINESS 环境只读取状态，测试留在专用命名空间。将镜像设置为平台批准的、包含兼容 GPU Build PyTorch 与 Bash 的镜像。

~~~yaml
apiVersion: v1
kind: Pod
metadata:
  name: gpu-compute
  namespace: gpu-lab
spec:
  restartPolicy: Never
  containers:
    - name: verify
      image: replace-with-approved-pytorch-cuda-image
      command: ["bash", "-ec"]
      args:
        - |
          nvidia-smi -L
          python - <<'PY'
          import torch
          assert torch.cuda.is_available(), "CUDA is unavailable"
          print("name", torch.cuda.get_device_name(), "count", torch.cuda.device_count())
          x = torch.ones((16, 16), device="cuda", dtype=torch.float32)
          print("verification", (x @ x)[0, 0].item())
          PY
      resources:
        requests:
          cpu: 100m
          memory: 256Mi
        limits:
          nvidia.com/gpu: 1
~~~

在选定的专用 context 创建 `gpu-lab` 后 apply。预期一张可见卡和 `verification 16.0`。镜像拉取慢时先等待状态，`kubectl -n gpu-lab describe pod gpu-compute` 拆分调度与拉取。仅用于实验的故障对照可以换成已验证不存在的节点标签，预期 Pending；或者用同一镜像去掉 GPU 申请并要求调度到非 GPU 节点，预期设备枚举或框架断言失败。时机对照后删除实验 Pod 与实验命名空间，保持节点与共享策略配置未变。

### 实验 C · GPU 驱动升级的小批次验收

在独立 Linux GPU 测试集群演练。准备一个试点节点、一个同型对照节点、两份预先核对的驱动配置，以及实验 B 的固定镜像 digest。提前确认工作负载迁移、检查点、在线最小容量与集群的驱动控制权。对容器化驱动，ClusterPolicy 更新可能覆盖全池。按安装版本选择具有独立选择器的驱动资源或官方的节点跳过机制，并先确认范围。宿主预装驱动应由节点镜像或节点包流程管理。把驱动、内核、容器工具及镜像变更分成不同实验或记录必须联动的兼容依赖。

按可用容量约束并行数。假设健康 GPU 池有 6 台同型节点，各 8 卡，当前峰值要求至少 38 卡，则可暂时退出的余量为 10 卡。一次最多升级 1 台，且在班前没有另一台不可用时才够。若还要预留额外整机故障余量，应先扩容或迁出相应负载。混合架构按每种资源和必需拓扑分别检查，避免把 MIG 份额与整卡相加。

用显式测试上下文抓基线。先设置以下环境变量为真实的测试上下文、试点节点、Operator 实际命名空间和已经创建的 canary Pod 名称。试点 Pod 继承实验 B 的 compute 校验，并用受控节点选择器指向该节点。

~~~bash
: "${GPU_STAGE_CONTEXT:?set the dedicated staging context}"
: "${GPU_CANARY_NODE:?set the staging GPU node name}"
: "${GPU_OPERATOR_NS:?set the operator namespace}"
: "${GPU_PROBE_POD:?set the canary pod name}"

k() { kubectl --context "$GPU_STAGE_CONTEXT" "$@"; }
k get node "$GPU_CANARY_NODE" -o yaml > canary-node.yaml
k get node "$GPU_CANARY_NODE" -o jsonpath='{.metadata.labels.nvidia\.com/gpu-driver-upgrade-state}{"\n"}'
k -n "$GPU_OPERATOR_NS" get pods --field-selector "spec.nodeName=$GPU_CANARY_NODE" -o wide
k get events --field-selector "involvedObject.kind=Node,involvedObject.name=$GPU_CANARY_NODE" --sort-by=.metadata.creationTimestamp
k -n gpu-lab get pod "$GPU_PROBE_POD" -o wide
k -n gpu-lab logs "$GPU_PROBE_POD"
~~~

1. 保存改动前的物理 GPU UUID、资源名和可分配数、插件和验证器状态、Pod 计算结果及 DCGM 抓取。有 MIG 时还要记录 profile 清单。用隔离节点池替换或已安装版本支持的驱动升级策略执行一次小批切换。
2. 升级控制器启用时跟踪当前节点的升级状态标签及 Events。从节点维度核对应用释放、驱动重载、验证、重新接纳。状态字段缺失也可能表示控制器关闭或尚未处理。通过 version 和日志交叉验证变更是否真正发生。
3. 重新创建 canary Pod，避免旧的终态日志冒充新测试。确认节点物理值和扩展资源恢复，镜像容器计算 `verification 16.0`，再连接正式业务的代表性镜像完成吞吐与内存比较。共享池再加一组并发与隔离测试。
4. 练习故障注入时，先运行一个约束到不存在节点标签的可丢弃 Pod，验证报告将调度失败与设备升级失败分别归因。演练记录中同时描述一次虚拟驱动回归处理，无需故意破坏测试节点驱动。

| 验收门 | 扩批条件 | 暂停与恢复 |
| --- | --- | --- |
| 容量 | 整卡或 MIG profile 的预期资源向量全部恢复。DCGM 刷新且物理 UUID/实例映射符合库存 | 暂停扩批，核对插件及容器运行时，保留一组健康节点服务 |
| 正确性 | 新 Pod 计算和目标应用 smoke test 都完成 | 检查 CUDA ABI、runtime、设备事件；必要时换回已验证节点镜像 |
| 回归 | 用事先确定的门槛衡量启动 P95、吞吐、分配失败和告警；例子是吞吐下降不超过 5% | 在相同负载下复测，恢复旧 GPU 池承接流量 |
| 恢复 | 工作负载完成首个训练步或推理通过健康烟测 | 确认恢复路径包括实际驱动、CRI、插件和指标。Helm manifest 回滚之后仍需验证节点模块 |

保留前后两份快照和一份节点级时序，记录平台是否曾因为升级缩小过可服务容量。实验结束只清理本次测试 Pod；执行节点回退方案时按测试池控制权恢复旧版本。驱动升级可能有 workload 驱逐及节点恢复步骤，核对所用版本说明。[NVIDIA GPU Operator Driver Upgrades](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-driver-upgrades.html)

<a id="review"></a>

## 生产排障与资深面试

| 现象 | 第一证据 | 接下来验证 |
| --- | --- | --- |
| Node Ready，但没有 GPU Resource | Node Allocatable、插件 DaemonSet、实际节点 | GPU 驱动及插件注册、标签是否陈旧 |
| 有资源，GPU Pod Pending | Pod Events、effective requests | 资源被占、污点、机型、CPU/内存、卷拓扑和队列 |
| 已绑定但 Allocation 失败 | kubelet 日志、插件日志、RuntimeClass | 设备 UUID 健康、Allocate、CDI 或 runtime 注入 |
| 容器可见设备，但应用 OOM | GPU 显存和应用错误、Pod OOMKilled 字段 | CUDA OOM 与主机 cgroup OOM 分开定位 |
| 某租户扩容后其他租户 P99 升高 | GPU UUID 归属、共享配置、按租户的队列等待 | 热点设备和显存压力，隔离池试验和回退 |

- **GPU 算力池的交付方案。** 先询问 GPU 型号、任务规模和隔离要求，给出整卡、共享与 MIG 池，建立驱动与镜像矩阵，补充配额、节点标签、设备健康和可复现的验收任务。再说明变更策略和故障回退条件。
- **节点报告 32 GPU，库存只有 8 张卡。** 澄清物理、可分配扩展资源和共享访问的统计口径。用 UUID 清单、插件配置、服务归属和 DCGM 指标交叉验证，然后修正配额和计费维度。
- **从单租户迁到多租户，怎样避免错误扩容？** 用严格的资源名与池约束、准入白名单、namespace 配额和可观察的干扰实验。测尾延迟、故障半径和成本。将优先级、排队、故障回收与共享策略分开评估。
- [ ] 画出 GPU 从节点驱动到框架 kernel 的链路，能列出每层最小证据。
- [ ] 用不同证据判定 API 拒绝、Pod Pending 和节点 Allocate 失败。
- [ ] 为一次 GPU 池升级给出 UTC 时间线、兼容矩阵、canary、监控阈值与回退。

## 分层自测

1. **入门。** Capacity 4、Allocatable 3、已绑定的同类请求为 2，另一个 Pod 要两张会怎样？根据节点记录计算剩余为 1，假设没有其他符合条件的节点，Pod 会 Pending。再分别说明这 4、3、2 是什么。
2. **动手。** 如何分别制造 quota 拒绝、节点条件不达标、设备不能实际运行三个故障？先在实验 A 限制 namespace，再添加一个不存在的选择条件。第三种在 Linux GPU 环境用通过调度的测试 Pod 收集节点注入或 CUDA 过程证据。对每种写出预期事件与修复确认命令。
3. **诊断。** 24 个共享请求在平台报表中看起来像 24 张物理卡。列出插件策略、节点资源名、卡 UUID、用量与指标标签。用物理卡 UUID 去重，另存共享访问计费维度，确认新的口径能解释历史数据。
4. **资深。** 6 台各 8 卡，新驱动只验证过一台，峰值服务刚需 38 张。按实验 C 先算同时能离线几台，说明若再保留 8 张容灾余量，应扩池或迁负载。写出入口关闭、设备恢复、Pod 真实计算和业务 P95 的回退门槛。

## 官方参考

- [Kubernetes Device Plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)
- [Kubernetes Schedule GPUs](https://kubernetes.io/docs/tasks/manage-gpus/scheduling-gpus/)
- [NVIDIA Kubernetes Device Plugin 与共享配置](https://github.com/NVIDIA/k8s-device-plugin)
- [NVIDIA GPU Operator 安装和版本约束](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/getting-started.html)
- [NVIDIA GPU Operator 的 MIG 配置](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-operator-mig.html)
- [DCGM Exporter](https://github.com/NVIDIA/dcgm-exporter)
