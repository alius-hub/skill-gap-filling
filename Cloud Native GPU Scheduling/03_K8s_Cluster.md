# 03 K8s 架构与集群部署

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./02_Docker.md) · [下一章](./04_K8s_Workloads.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 13 个知识点</summary>

- [1. Kubernetes 整体架构](#topic-1)
- [2. Control Plane 与 Worker Node](#topic-2)
- [3. API Server](#topic-3)
- [4. etcd](#topic-4)
- [5. Scheduler](#topic-5)
- [6. Controller Manager](#topic-6)
- [7. Kubelet](#topic-7)
- [8. Kube-proxy](#topic-8)
- [9. kubectl 常用操作](#topic-9)
- [10. 使用 Kind 搭建本地集群](#topic-10)
- [11. 使用 kubeadm 搭建多节点集群](#topic-11)
- [12. 节点加入、移除与维护](#topic-12)
- [13. 集群高可用与备份恢复](#topic-13)

</details>

**读图时会反复看到四个词。** API 是程序之间约定的操作入口，YAML 是写配置的文本格式，对象是集群中一条有类型和身份的记录，组件是负责读写记录或执行动作的软件。比如配置文件写“需要两个副本”，提交后留下的是集群内的对象。此时关掉写文件的编辑器不影响部署。

## 初学者先读 · 什么场景值得用集群

在 [02](./02_Docker.md) 中，容器退出后你可以自己看日志、选择机器、重建容器并修改访问地址。现在有 20 个团队、几十台机器，不同版本的模型还要连续升级。人工逐台操作很难随时回答“想运行几个、实际在哪、谁来补齐、请求发往哪里”。Kubernetes（简称 K8s）提供一套统一接口，记录目标，观察结果，并把不同动作交给不同的组件。

先弄清四个层次。**集群**是共同接受一套控制面管理的一组机器。**节点**是其中一台参与工作的机器。**Pod** 是放到同一节点运行的一组相关容器，一个 Pod 也可以只有一个容器。**容器**提供进程运行的环境。把一个 Pod 的副本数扩大到两个，通常会出现两个独立的 Pod 对象，各有自己的身份。

第一遍读 1、2、9、10，做本地建群和追踪实验。第二遍沿着一次请求回看 3～8，练习找出卡在哪个组件。11～13 涉及独立机器与数据恢复，读完 04～08 后再动手。使用 CPU 的 [预测服务](./starter/README.md) 也能完成前两遍学习。

**学习目标** 按 API、控制循环、调度和节点追踪一次应用部署，在 kind 中练习故障定位，理解 kubeadm 多节点环境的安装前提。

## 核心知识

<a id="topic-1"></a>

### 1. Kubernetes 整体架构

#### 读图前先理解“声明期望”

请比较两种操作。自己在两台机器上各执行一次 docker run 后，结果取决于两条命令是否成功。提交一个副本数为 2 的 Deployment 后，这个目标会保存在集群中。即使提交命令的终端已经关闭，控制器仍会观察到当前副本数偏少，并尝试补建。这个过程叫调谐。遇到机器不足时，系统会保留目标，并通过状态和事件告诉你尚未达成。

读下面的架构图时，用手指分别追两条路线。一条从开发者走到 Python 进程，另一条从客户端走到某个就绪副本。前一条负责改变系统，后一条负责完成预测。

假设你有三台 Linux 机器，想运行两个模型推理副本，每个副本独占一张 GPU。你希望客户端始终使用同一个域名，模型加载完才接流量，进程崩溃后能自动恢复。**Kubernetes 把这些要求分成一组可持久化的 API 对象，由多个长期运行的组件分别维护。** 理解架构，先分清对象、管理对象的进程和真正执行业务的进程。

#### 1.1 从三台机器看集群

以一台控制面节点和两台 GPU 工作节点为例。节点可以是物理机或虚拟机。控制面负责记录集群状态和作出决策，工作节点提供 CPU、内存、网络、磁盘与加速设备。节点角色可以重叠。这里假定控制面不承载推理业务，单控制面仅用于教学。

~~~text
开发者 / 平台后端 / 发布系统
          │ HTTPS，提交对象、查询状态
          ▼
┌────────────── 控制面节点 cp-1 ───────────────────┐
│  kube-apiserver ◄────────────────────► etcd     │
│        ▲                                        │
│        ├── kube-controller-manager  维护副本等   │
│        └── kube-scheduler           选择节点     │
└────────┬────────────────────────────────────────┘
         │ 节点组件通过 API 观察对象变化、回报状态
         ├─────────────────────────────┐
         ▼                             ▼
  工作节点 gpu-a                 工作节点 gpu-b
  kubelet → containerd           kubelet → containerd
  网络代理、设备插件、卷插件       网络代理、设备插件、卷插件
  Pod A → 推理进程 → GPU         Pod B → 推理进程 → GPU

业务流量（集群内，普通 ClusterIP Service）
客户端 Pod → DNS 查询服务名 → 获得 ClusterIP
客户端 Pod → 连接 ClusterIP:80 → 节点转发规则 → Pod A 或 B 的 IP:8000
~~~

图中上半部分表示管理通信，下半部分表示业务访问。调度器、控制器和 kubelet 通常各自连接 API Server，通过列举与监听（List/Watch）获知变化。调度器写入绑定结果，目标节点的 kubelet 观察到分给自己的 Pod 后开始执行。普通推理请求无需经过 API Server 或 etcd，因此控制面短时不可用时，已有转发规则和健康进程仍可能继续提供服务。[控制面与节点通信](https://kubernetes.io/docs/concepts/architecture/control-plane-node-communication/)

#### 1.2 组件分别解决什么问题

| 组件 | 常见部署位置 | 接收什么、做什么 | 如何观察结果 |
| --- | --- | --- | --- |
| kubectl 或平台 SDK | 管理机、平台服务 | 按 kubeconfig 或工作负载身份调用 API | 请求响应、目标集群与命名空间 |
| kube-apiserver | 控制面 | 提供统一资源接口，处理认证、授权、准入、校验、持久化和变更通知 | API 响应、审计日志、`/readyz` |
| etcd | 控制面同机或独立集群 | 持久化 Kubernetes 对象，借助 Raft 多数派提交写入 | 成员健康、写延迟、快照可恢复性 |
| kube-controller-manager | 控制面 | 运行多个控制器，维护副本数、Job 完成状态、节点生命周期和服务端点等 | 子对象、状态字段与事件 |
| kube-scheduler | 控制面 | 为待调度 Pod 过滤和评估候选节点，提交绑定 | Pod 的 `spec.nodeName`、调度事件 |
| cloud-controller-manager | 对接云平台时按需部署 | 调用云 API，协调云主机信息、路由或云负载均衡器，具体取决于云实现 | Node 地址、云资源、Service 外部地址 |
| kubelet | 每个运行 Pod 的节点 | 维护本机 Pod，协调卷、设备和运行时，执行探针、上报状态 | Node Conditions、Pod 状态、节点日志 |
| 容器运行时，如 containerd、CRI-O | 节点 | 经 CRI 接受沙箱、镜像和容器操作，调用底层运行时启动进程 | `crictl pods`、`crictl ps -a` |
| kube-proxy 或替代实现 | 通常在各节点 | 监听 Service 和 EndpointSlice，编程节点数据面，将连接送往后端 | 比较 Pod IP 与 ClusterIP 的连通性 |
| CoreDNS | 常以 Deployment 在集群内运行 | 根据服务信息回答集群 DNS 查询 | 从客户端 Pod 解析服务名 |

**怎样在真实机器上找到它们？** 在常见 kubeadm 部署中，控制面 kubelet 读取 `/etc/kubernetes/manifests/` 下的静态 Pod 清单，启动 API Server、调度器、控制器管理器和本地 etcd。这样即使 API 还没启动，kubelet 也能先把控制面拉起来。kubelet 和 containerd 常由 systemd 管理，通常不会出现在 `kubectl get pods` 的结果里。托管集群则可能完全隐藏控制面进程。[Kubernetes 组件说明](https://kubernetes.io/docs/concepts/overview/components/)

#### 1.3 Kubernetes 对象与实际进程如何对应

| 对象 | 在推理服务中的含义 | 谁维护关键关系 |
| --- | --- | --- |
| Node | 一台已注册机器的地址、标签、可分配资源与健康状况 | kubelet 注册并持续更新，节点控制器监测心跳 |
| Deployment | 期望两个副本，声明镜像、探针、资源及更新策略 | Deployment 控制器创建和调整 ReplicaSet |
| ReplicaSet | 某一版 Pod 模板应有几个副本 | ReplicaSet 控制器创建或删除 Pod |
| Pod | 最小调度单位，可含推理容器和辅助容器，它们共享网络命名空间，可挂载同一卷 | 调度器负责节点选择，kubelet 负责节点上的执行 |
| Service | 为一组后端提供稳定访问入口，如 `inference:80` | 通过标签选择满足条件的 Pod |
| EndpointSlice | 记录后端地址、端口和就绪等条件 | 对带选择器的 Service，由 EndpointSlice 控制器维护 |
| PVC 与 PV | 分别表达应用的存储需求、集群可供绑定的持久卷 | 卷控制器及相应存储组件协调绑定、供给与挂载 |

读 YAML 时先看 `metadata` 中的名称、UID、标签和属主，再看 `spec` 中的期望，最后看 `status` 中的实况。例如 Deployment 的 `spec.replicas=2` 与 `status.readyReplicas=1` 可以同时成立。前者是目标，后者是控制器上次观察到的就绪数。再查 ReplicaSet 和 Pod 才知道另一个副本卡在哪里。

**两种关系尤其容易混淆。** Deployment → ReplicaSet → Pod 通过 `ownerReferences` 体现管理关系。Service → Pod 则靠选择器匹配标签。同一命名空间中，Service 可以同时匹配新旧两个 ReplicaSet 的 Pod。这解释了为什么滚动发布时服务名可以保持不变，也解释了为什么标签误改会让运行正常的 Pod 收不到请求。

#### 1.4 一台 Linux 机器怎样具备运行 Kubernetes 工作负载的能力

从第 01、02 章的进程和容器往上看，Linux 内核提供隔离、资源控制和网络能力。安装节点代理、适配运行时和网络后，集群才有办法把一个 API 对象落实成机器上的进程。存储与加速设备则取决于具体工作负载。

| 能力 | 接口与实现举例 | 实际发生的动作 | 缺失或异常时的线索 |
| --- | --- | --- | --- |
| 运行容器 | CRI，容器运行时接口 | kubelet 请求 containerd 创建 Pod 沙箱及容器，常由 runc 配置 Linux namespaces 和 cgroups、启动进程 | kubelet 无法连接运行时，或沙箱创建失败 |
| 接入 Pod 网络 | CNI，容器网络接口 | 常见 Linux 环境中由运行时调用网络插件，为普通 Pod 配置网络接口、IP 和路由，网络方案负责跨节点可达 | Pod 事件出现网络配置错误，或跨节点通信失败 |
| 接入持久存储 | CSI，容器存储接口 | 按驱动能力供给卷、附加到节点，由节点插件配合 kubelet 挂载到 Pod | PVC 长期 Pending、FailedAttachVolume、FailedMount |
| 暴露 GPU | 以 NVIDIA Device Plugin 模式为例 | 插件向 kubelet 注册并报告健康设备，kubelet 上报扩展资源，节点侧配合驱动及容器运行时使设备对容器可用 | 宿主机可见 GPU 但 Node 无对应资源，或容器内初始化 CUDA 失败 |

CRI、CNI、CSI 是接口规范，分别让运行时、网络和存储实现接入集群。比如只部署 GPU 设备插件无法代替宿主机驱动。普通无状态 CPU 服务可以不使用 GPU 插件或持久卷。进一步实践见 [05 网络](./05_K8s_Networking.md)、[06 存储](./06_K8s_Storage.md) 和 [10 GPU 管理](./10_K8s_GPU.md)。

#### 1.5 推演一次双副本模型上线

假设两台 worker 各有一张可分配的整卡，无其他任务占用，CPU、内存与卷拓扑均满足要求。Deployment 的 Pod 模板带 `app=inference` 标签，每个 Pod 里只有一个推理容器，声明 `limits` 中的 `nvidia.com/gpu: 1`。Service 选择该标签，`port: 80`、`targetPort: 8000`。以下按依赖关系讲解，实际有些控制循环会并行执行。

1. **提交目标。** 平台分别提交 Deployment 和 Service。即使两者写在同一 YAML 文件内，也要分别检查创建结果。API 返回创建成功时，模型可能还没有开始加载。
2. **生成副本。** Deployment 控制器创建 ReplicaSet，ReplicaSet 控制器发现缺两个副本，创建两个独立的 Pod 对象。此时每个 Pod 都有 UID，尚可没有节点名。
3. **选择节点。** 默认调度器按资源请求和放置约束筛选节点。GPU 只写 limit 时，Kubernetes 会将该值用作请求。第一张卡计入分配后，同一节点再也容纳不了第二个副本，因此两台各放一个。若每台有多张卡，要求跨节点容灾还需要显式设置拓扑分布或反亲和约束。
4. **执行部署。** 目标 kubelet 协调所需的卷与设备，借助运行时建立沙箱、配置网络、准备镜像并启动容器。传统设备插件模式下，默认调度器选择节点，节点上的设备管理器选择具体设备并调用插件分配。调度成功无法证明 CUDA 可以正常工作。[设备插件机制](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)
5. **判断就绪。** 推理进程可能先监听 8000 端口，再加载权重、建立缓存并预热。将 readinessProbe 指向反映模型可服务状态的轻量接口。冷启动较慢时配置 startupProbe，避免存活探针在加载期间反复重启容器。此时 `Running` 与 `Ready=False` 可以同时出现。
6. **接入流量。** EndpointSlice 中可以提前出现 Pod IP。通常要等端点就绪，节点数据面才会将其作为普通新连接的候选后端。客户端用服务名解析到 ClusterIP，连接 80 端口，数据面选中某个 Pod 的 8000 端口。长连接可能持续落到同一副本，两个就绪副本并不保证请求数或生成 token 数均分。[Service 与后端](https://kubernetes.io/docs/concepts/services-networking/service/)
7. **持续纠偏。** 用户把副本数改成 3 后，第三个 Pod 可能因 `Insufficient nvidia.com/gpu` 持续 Pending。控制器已经创建了目标数量的 Pod，调度器却没有可用节点。此时应评估可用容量、扩容机制或调整副本目标，反复删除 Pending Pod 无法增加 GPU。

把推理服务改成一次性训练任务时，主要变化发生在控制器层。Job 控制器根据完成数、失败与重试策略维护 Pod。训练进程正常退出可以代表任务完成。若多个训练进程必须一起获得资源，还要单独评估组调度和失败恢复策略。底层的调度、容器启动和设备分配路径仍可复用。

#### 1.6 自愈的边界与发布容量

| 情形 | 哪一层会响应 | 预期证据与能力边界 |
| --- | --- | --- |
| 推理进程异常退出 | kubelet 按重启策略恢复容器 | 原 Pod UID 可保持不变，`restartCount` 增长，进程内缓存丢失 |
| 模型暂时无法接单，只有就绪探针失败 | kubelet 更新状态，端点控制器与数据面跟进 | 通常停止分配普通新连接，仅就绪探针失败不会触发重启 |
| 手动删除一个受管 Pod | ReplicaSet 控制器补建副本 | 新 Pod UID 改变，需要重新调度和加载模型 |
| 整台 GPU 机器离线 | 节点生命周期、驱逐与副本控制相关组件陆续处理 | 检测和驱逐有等待时间，剩余节点满载时替代 Pod 仍然无法调度 |
| 调度器不可用 | 已有节点继续运行已绑定工作负载 | 新建的普通 Pod 可能长期没有 `nodeName`，先检查所属调度器和调度门控 |
| API Server 无法提供服务 | 各组件无法正常同步集群状态 | 已有业务可能可用，跨节点修复、变更发布和状态回报受阻 |

**面试推演：两张卡能否无损更新两个单卡副本？** 假设两张卡全部占用，发布策略为 `maxSurge: 1` 和 `maxUnavailable: 0`。控制器允许多创建一个新 Pod，但第三张卡不存在，新 Pod 只能等待。由于必须维持两个可用副本，控制器也不能先缩掉一个健康旧副本。观察新旧 ReplicaSet、Pending Pod 和调度事件即可验证这一判断。

如果业务始终要求两个就绪副本，应在发布前预留一张满足约束的卡。若业务允许短时单副本，可评估 `maxSurge: 0` 和 `maxUnavailable: 1`，先确认单副本能承担峰值流量，并计入旧进程退出、设备释放、模型加载和预热时间。假设单副本满足延迟目标时最多承载 18 请求/秒，当前到达率是 30 请求/秒，单副本运行 60 秒就会积压约 720 个请求（假设不拒绝、无超时且处理速率稳定）。这时还要安排限流、分流或低峰发布。

#### 1.7 读图后的验收

完成下方「追踪一次发布」实验后，尝试不看图回答三个问题。

- [ ] 从 `kubectl` 到容器进程，能逐步说出每个组件读了什么、写了什么，谁直接接触 etcd。
- [ ] 从同命名空间的客户端连接 `inference:80` 开始，能解释 DNS、Service、EndpointSlice 和节点转发规则各自的作用。
- [ ] 给出一个无法服务的副本，能用节点名、容器状态、就绪条件和端点信息判断下一步应该查哪个组件。

<a id="topic-2"></a>

### 2. Control Plane 与 Worker Node

#### 2.1 为什么分开管理和执行

设想一台工作节点断电。控制面要记录它失联，判断哪些工作需要替代，并让调度器寻找其他机器。幸存节点的 kubelet 只负责让分配给本机的 Pod 跑起来。若把所有决策仅留在故障机器上，其他节点就很难知道还欠几个副本。集中保存对象、分散执行能让不同机器协作，但也带来了控制面可用性和通信的要求。

Node 是机器在 API 中的记录。`status.capacity` 表示上报的总资源，`status.allocatable` 表示可用于 Pod 分配的上限。已运行 Pod 的申请量还会继续占用这份预算。假设节点上报 8 核、可分配 7500m，已承诺 5500m，简化情况下还剩 2000m，即两个逻辑 CPU 的申请预算。这个值与当前 CPU 使用率是两种信息。

#### 2.2 将四种健康状态分开

| 要回答的问题 | 在下方建群后观察 | 一条成功结果仍不能证明什么 |
| --- | --- | --- |
| 管理请求能否被处理 | `kubectl --context kind-infra-lab get --raw='/readyz'` | 工作节点能运行新副本 |
| 节点有没有持续联系控制面 | 连续观察 kube-node-lease 对应 Lease 的 renewTime | 推理服务一定健康 |
| 模型进程是否可以接单 | Pod Ready 条件与就绪探针 | 用户入口和 DNS 一定通 |
| 用户请求是否符合要求 | 从实际入口调用预测并核对输出和耗时 | 故障切换也一定成功 |

Lease 是一份轻量的续约记录。续约停止可能来自断电、网络分区或节点代理异常。不要在只看见失联时就假定旧进程已经停止，尤其是同一份存储只允许一个写入者的任务。[节点状态与心跳](https://kubernetes.io/docs/concepts/architecture/nodes/)

控制面保存状态并决策，工作节点运行容器。节点 Ready 仅说明节点状况，仍需检查应用就绪。

将 `kubectl get nodes -o wide` 与 `kubectl -n kube-system get pods -o wide` 对照观察。kind 使用容器作为节点，kubeadm 通常使用独立 VM 或物理机，后者需要核对节点路由、时间和运行时。

在一种常见部署中，控制面组件由 kubelet 启动的静态 Pod 运行，控制器和调度器通过选举选出活动实例。工作节点运行 kubelet、CRI 运行时和环境所需代理。管理集群时，分开检查节点 Ready、控制面存活、API 可用和应用 SLO。API 停止时，节点上部分已有进程可能继续服务；新调度、控制器修复和状态写入会受影响。

<a id="topic-3"></a>

### 3. API Server

#### 3.1 用一个写请求理解身份、权限和内容检查

用户请求创建一个训练 Job。认证回答“请求属于谁”，授权回答“这个身份能否在这个命名空间创建 Job”。准入器还可以为请求补充默认值，或按集群策略拒绝实际内容，API 同时检查对象结构与字段约束。保存成功后，Job 控制器才能据此创建 Pod。若配额拦住的是后续 Pod 创建，前面的 Job 对象仍然可能已经存在。

| 看到的结果 | 从哪里继续 |
| --- | --- |
| 401 Unauthorized | 核对实际使用的凭证、是否过期和所选上下文 |
| 403 Forbidden | 看拒绝消息属于权限、配额还是准入策略，再查对应对象 |
| 409 Conflict | 读具体原因，区分重名、旧版本写入和声明式字段归属冲突 |
| 422 Invalid | 根据返回的字段路径对照资源结构或约束 |
| 429 Too Many Requests | 区分请求限流、驱逐被预算阻止等原因，按响应和场景退避 |

#### 3.2 为什么平台不用每秒遍历所有 Pod

客户端可以先 List 获得一批对象与版本标记，再用 Watch 接收变化。`metadata.resourceVersion` 由服务端提供，客户端应按接口语义原样使用。假设两个平台操作员读到同一份部署，甲先提交了修改。乙用过期版本整体写回会遇到冲突，应该重读并重算本次意图。若监听断线太久，历史已被清理，可能收到 410 Gone，需要重新列举再建立监听。[API 对象版本与监听](https://kubernetes.io/docs/reference/using-api/api-concepts/)

通过 Kubernetes API 提交写请求时，API Server 先认证和授权，再进入适用的准入环节。用 `kubectl auth can-i` 检查调用者是否具备请求所需的权限，再从错误信息区分授权和准入拒绝。

spec 表示期望，status 汇报观察。服务端 dry-run 可以验证准入规则而不持久化对象。403 时查身份和授权，校验失败按返回的字段路径检查清单。

读 API 响应时区分 401、403、409、422 与 429。409 可来自对象已存在、resourceVersion 冲突或 Server-Side Apply 的字段归属冲突。版本冲突应重读对象并重新计算更新，字段冲突则先确认谁负责该字段。持续观察资源时用 list/watch，减少逐对象轮询带来的请求量。

<a id="topic-4"></a>

### 4. etcd

#### 4.1 集群重启后怎么记住原来的目标

假设 API Server 已接受“运行两个副本”。控制器重启后可以重新读取对象，找出与目标的差距。这依赖持久化的状态。etcd 保存键和值并跟踪修订，集群成员用 Raft 协商一致的操作顺序。常见的 Kubernetes 部署中，API Server 通过受控连接访问 etcd，其他组件通过 Kubernetes API 操作对象。直接编辑底层键会绕过正常的校验和业务约束。

**自己算多数派。** n 个投票成员需要 `floor(n/2)+1` 个构成多数。两成员需要两票，失去一个就不能正常提交新写入。三成员需要两票，四成员需要三票，两者都只容忍一个故障。还要看分布位置。若三个成员中两个落在同一个故障域，失去该故障域会同时失去多数。快速的 CPU 也无法抵消缓慢的磁盘同步或跨域通信造成的提交延迟。

#### 4.2 快照里有哪些内容

把一次模型发布拆成三份记录。Deployment 指向镜像摘要，仓库保存镜像层，外部存储保存模型权重。恢复 etcd 后可以重新读到 Deployment 和 PVC 等资源定义。如果仓库已删除旧版本、权重路径失效，Pod 仍可能失败。在快照旁保存关联版本清单和恢复验证记录，恢复成功的最后一项应是调用指定版本并核对预测。

以一致性键值存储保存集群状态。快照覆盖 API 数据，外部卷和模型需要另行备份。

etcd 写入延迟会影响 API。分别备份快照、证书与加密配置、外部卷。隔离恢复后检查权限、资源和业务数据，并测量恢复点和用时。

一致性依赖多数派与磁盘持久写入。三成员跨故障域可容忍一成员失效，五成员可容忍两成员，成员变多也会增加复制成本。关注 fsync、提交延迟、存储配额和持久数据大小。生产恢复应在隔离环境演练并通过证书、加密配置、卷数据与快照对应关系验收。快照包含集群敏感数据，需要独立访问控制和保留策略。

<a id="topic-5"></a>

### 5. Scheduler

#### 5.1 在纸上调度一次

假设 Pod 要求单节点 2 核 CPU、4 GiB 内存、一张指定型号的 GPU。下表的剩余量已扣除现有申请，假定卷与其他策略都允许。

| 候选节点 | 剩余 CPU | 剩余内存 | 满足型号的 GPU | 过滤结论 |
| --- | --- | --- | --- | --- |
| A | 1500m | 20 GiB | 2 | CPU 不足 |
| B | 4 核 | 3 GiB | 1 | 内存不足 |
| C | 3 核 | 8 GiB | 1 | 可行 |

即使 A 和 B 的总资源足够，一个普通 Pod 也要在一台机器上同时满足要求。只有 C 通过时，挑选策略几乎没有余地。若还有 D 可选，打分插件才有机会综合负载分布、亲和偏好等因素比较。

#### 5.2 从等待到绑定

调度队列里的 Pod 进入一个调度周期，调度器过滤、打分并选择候选节点。插件可在绑定前预留内部状态、等待许可或协调外部资源。绑定完成后可以从 Pod 看到目标节点名，随后才轮到节点准备运行环境。失败重试可能出现退避，观察事件的首次与最近时间，区分长期无解的硬条件与临时状态。自定义调度器还要检查 `spec.schedulerName` 是否有对应实例处理。[调度框架扩展点](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/)

为未绑定 Pod 筛选可行节点并评分，提交绑定。看 FailedScheduling 事件定位失败条件。

检查 `kubectl get pod POD -o jsonpath='{.spec.nodeName}'`。为空时查调度事件，已绑定时转查镜像、容器沙箱和挂载故障。

Filter 先筛硬约束，Score 在可行节点中选更合适者。绑定不等同于启动，实际可能等待挂卷、拉镜像或分配设备。评估调度吞吐时区分队列等待、一次调度执行时间、失败后退避和绑定到 Ready 时间。

<a id="topic-6"></a>

### 6. Controller Manager

#### 6.1 多个控制器怎样协作

一个控制器持续比较“我负责的目标”和“我观察到的结果”，再提交使两者更接近的操作。Controller Manager 把许多这样的控制器组织进一个进程。以固定模板、稳定期的 ReplicaSet 为例，可以用下面的伪代码理解其职责。

```text
取得目标副本数和自己管理的活跃 Pod
若活跃数量不足 → 请求创建差额
若活跃数量过多 → 按规则选出待删除副本
重新观察对象和状态 → 需要时再次处理
```

**为什么已有两个 Pod 却只有一个就绪，系统没有补第三个？** 假设其中一个持续重启但仍是活跃 Pod。副本数已经满足，容器重启由 kubelet 负责，就绪条件反映能否接单。控制器无需仅因为探针失败就不断增加副本。发布期间的额外副本还会受 Deployment 更新策略影响。

#### 6.2 控制器失败后的正确性

实际实现要处理缓存延迟、创建超时、对象已删除和权限拒绝。平台控制器发出创建 Job 的请求后超时，服务端可能已经写入。重试前按稳定的业务标识查现有 Job 并核对属主，避免一次提交产生两个昂贵的训练任务。这个性质叫幂等，详见 [17 控制器开发](./17_K8s_Development.md)。检查发布状态时也要比较 observedGeneration 与当前 generation，即使相等仍需看可用副本和条件。

多个控制循环分别维护副本、节点和任务。观察 Deployment 到 ReplicaSet 再到 Pod 的 ownerReferences。

控制器可能尚未看到最新期望状态。比较 Deployment 的 generation 与 status.observedGeneration，结合新旧 ReplicaSet 判断发布是否推进。

用两条证据验证控制循环：事件和对象差异。控制器通常读取缓存并不断协调子资源。即使某个事件丢失，期望状态与实际状态的差异仍应能驱动修复。新策略上线要观察错误率、重试次数、API 延迟和资源增长趋势。

<a id="topic-7"></a>

### 7. Kubelet

#### 7.1 把“已调度”拆成节点上的实际动作

收到本机应运行的 Pod 后，kubelet 协调卷、网络沙箱、容器镜像和设备，启动需要的初始化容器与业务容器，持续执行探针并更新状态。各准备工作可以交错，事件适合用来找到最后通过的阶段。沙箱为一组容器提供共享的运行上下文，例如网络命名空间。

| 现象或事件示例 | 已知信息 | 有针对性的下一步 |
| --- | --- | --- |
| FailedMount | 卷准备失败 | 看声明是否绑定、节点插件与挂载错误 |
| FailedCreatePodSandBox | 沙箱创建未完成 | 从详细消息区分 CRI 连接、网络插件与地址分配 |
| ErrImageNeverPull | 要求只用本地镜像，目标节点没有对应引用 | 检查该节点而非只检查开发机镜像 |
| CrashLoopBackOff | 容器反复退出，重启处于退避 | 查上次终止原因、退出码、前一次日志及探针 |

假设模型加载需要 90 秒，进程启动后 15 秒内就被存活检查重启。先把日志时间与容器开始、终止时间对齐。若探针在同一加载阶段反复失败，给冷启动配置合适的 startupProbe，再验证探针通过之后真实预测能完成。只增大内存上限无法解决这个时序问题。

节点代理通过 CRI 请求运行时启动容器，执行探针并上报状态。已绑定但启动失败时查节点事件。

`journalctl -u kubelet -b` 查运行时连接、证书与节点注册；应用进程退出后查 Pod 日志和容器历史状态。对比同节点其他 Pod 是否正常。

kubelet 还负责探针、Pod 状态上报与终止时序。通过 API 查看节点 Conditions、事件和 `kube-node-lease` 命名空间中对应节点的 Lease，先保存时间线再考虑重启。kubeadm 节点上可对照 `journalctl -u kubelet -b` 与指向实际 CRI socket 的 `crictl pods`、`crictl ps -a`。kind 要进入对应节点容器读取 kubelet 日志，例如 `docker exec infra-lab-worker journalctl -u kubelet -b --no-pager`。

<a id="topic-8"></a>

### 8. Kube-proxy

#### 8.1 一个虚拟 IP 如何找到真实进程

设 Service 的 ClusterIP 为 10.96.0.50，服务端口为 80，后端有 `10.244.1.6:8000` 和 `10.244.2.9:8000` 两个可用地址。Service 的选择器匹配 Pod，端点控制器维护 EndpointSlice，节点上的代理依据这两类对象设置转发规则。以常见 Linux 内核转发为例，新连接发往虚拟地址时，数据面选择符合条件的后端，对目标地址和端口做转换，连接跟踪帮助后续报文沿用映射。

这解释了两个现象。第一，用 ss 搜索 80 端口可能找不到一个监听这个虚拟 IP 的普通用户进程。第二，一条复用的长连接可以连续把许多推理请求送到同一副本。代理管理规则，并不逐条读取模型请求的正文。不同集群的具体实现要结合网络方案判断。

#### 8.2 做三次独立验证

在同一个客户端 Pod 内先试后端 IP 和 8000，再试 ClusterIP 和 80，最后试服务名和 80。第一步失败应先查应用监听或 Pod 网络，第二步单独失败就比对端点和转发规则，只有第三步失败再检查服务名、命名空间与 DNS。使用同一路径且控制 Host 等变量。端口转发会走另外的调试路径，不能代替这组三次访问。到 [05](./05_K8s_Networking.md) 动手验证。

依据 Service 与 EndpointSlice 维护转发规则。部分集群使用其他数据面替代它。

分别访问后端 Pod IP 与 ClusterIP。仅后者失败时，检查 EndpointSlice、端口映射及是否使用 kube-proxy 或替代数据面。

转发规则依赖 Service、EndpointSlice、节点网络及实际数据面配置。回滚控制面发布也要验证数据面收敛，特别是已连接会话、节点间流量和外部入口。节点健康不代表每个规则都已下发。

<a id="topic-9"></a>

### 9. kubectl 常用操作

#### 9.1 看懂命令再执行

`kubectl` 是通过 API 管理集群的客户端。上下文把集群、身份和默认命名空间组合起来。先用 `kubectl config get-contexts` 列出已配置条目，空表表示当前配置中没有可用上下文。集群建好后再执行下面的只读命令。给出上下文是为了让你从命令行直接看见目标。

```bash
kubectl --context kind-infra-lab get nodes -o wide
kubectl --context kind-infra-lab -n kube-system get pods -o wide
kubectl --context kind-infra-lab -n kube-system get pods -l k8s-app=kube-dns
kubectl --context kind-infra-lab explain deployment.spec.replicas
```

`get` 是动作，pods 是资源种类，`-n` 限定命名空间，`-l` 按标签过滤，`-o wide` 增加输出列。Node 属于整个集群，Pod 属于某个命名空间。第三行依赖实际标签，若没有匹配项，先用 `--show-labels` 看真实标签。输出中的 NAME 是对象名，READY 对常见单容器 Pod 的 0/1 表示该容器未就绪，STATUS 为客户端汇总的状态摘要，RESTARTS 是重启信息。详细判断看对象 YAML 和事件。

#### 9.2 避免把示意命令当成字面命令

正文中的 POD、NODE、NAMESPACE 都要替换成实际名字。下文 `k()` 与 `kn()` 是 Bash 函数，分别固定上下文、实验命名空间，换窗口后需要重新定义。`"$@"` 把你补充的参数原样传给 kubectl。先跑 get 拿到名字，再 describe 查看事件，已有业务容器时才有应用日志可查。多容器 Pod 用 `-c 容器名` 指定目标。

`kubectl diff -f 文件名` 可对比计划和现状。发现差异时退出码可能为 1，排查流水线失败时要区分正常的差异与执行错误。

操作前查看上下文。get 读对象，describe 查事件，logs --previous 查上次容器输出，api-resources 查支持资源。使用 `kubectl explain pod.spec.containers` 从集群获取字段帮助。

事件有保留时间，生产故障复盘应保存对象快照、相关时间戳与环境标识。常用模板为 `kubectl --context CONTEXT -n NAMESPACE get pod POD -o yaml`。应用前先使用 diff 和服务端校验，回滚后用业务探针验证。涉及 Secret 时避免把完整对象导入共享证据。

<a id="topic-10"></a>

### 10. 使用 Kind 搭建本地集群

#### 10.1 本地三节点究竟有几层

kind 是 Kubernetes in Docker。以下按 Docker 作为节点提供者讲解。你的 Linux 容器环境先运行三个“节点容器”，每一个内部运行支撑 Kubernetes 节点的组件。节点内部的容器运行时再启动 Pod。宿主上的 `docker ps` 常看到三个节点容器，`kubectl get pods -A` 看到的是集群里的工作负载。

```text
电脑 → Docker Engine → infra-lab-worker 节点容器 → 节点运行时 → Pod → Python
                    └→ infra-lab-worker2 节点容器 → 节点运行时 → Pod → Python
```

`kind.yaml` 描述如何创建这个集群，应用 YAML 描述要放进现有集群的服务。前者交给 kind，后者交给 kubectl。宿主已存在 lab-api:v1 而 Pod 报缺镜像时，先看 `kind load docker-image` 的集群名，再查目标节点内部能否看到这个引用。镜像名、标签与拉取策略一起决定使用哪个产物。

若实验中两个工作节点都变慢，同时看宿主机内存、磁盘和 Docker 分配资源。它们共用底层机器，无法靠在这个集群上删除一个容器就验证机架级高可用。

用容器模拟节点，适合快速验证调度。宿主本地镜像需加载进节点或从仓库拉取。

测试镜像使用明确 tag，通过 kind load 导入正确集群。ImagePullBackOff 时对照各节点是否有镜像、镜像引用与 pull policy。

kind 节点可用 `docker ps --filter label=io.x-k8s.kind.cluster=infra-lab` 与 Kubernetes 节点对象对照。CPU、磁盘与网络都来自同一宿主，三节点 kind 可以验证调度与 API 流程，适合复盘故障链。跨真实机器网络、独立磁盘故障和 GPU 插件需单独验收。

<a id="topic-11"></a>

### 11. 使用 kubeadm 搭建多节点集群

#### 11.1 从三台空机器到可以接单的集群

kubeadm 负责引导和加入 Kubernetes 集群。先准备操作系统、可用网络、容器运行时与节点工具，再让它生成控制面配置、证书和启动所需资源。普通教学环境可按下表为每一段设定验收条件。

| 步骤 | 为什么做 | 失败时在哪台机器看 |
| --- | --- | --- |
| 规划稳定 API 入口和地址范围 | 所有节点都要访问控制面，Pod、Service、主机网络要避免冲突 | 在每台 VM 核对 DNS、路由和端口 |
| 在控制面执行 init | 建立信任根并启动核心组件 | 控制节点看 kubelet 日志和静态 Pod |
| 安装兼容的集群网络 | 给普通 Pod 准备可达的网络 | 分别看网络插件与节点条件 |
| 在 worker 执行 join | 发现控制面、验证身份、申请节点凭证并注册 | 新增节点查引导错误，控制面查 Node 与证书请求 |
| 验收两个节点上的实际应用 | 证明控制面和数据面都能满足工作负载 | 从客户端 Pod 测服务名、端点和预测结果 |

引导令牌用于受控的加入流程，CA 公钥摘要帮助节点确认目标集群身份。完整加入命令和管理员配置要作为敏感材料保管。命令输出成功后仍需看节点与工作负载状态。下文的 VM 实战与 kind 实验互相独立。

先准备每个节点的容器运行时和网络，控制节点 init，配置 kubectl 与 CNI，工作节点 join。核对网段不重叠。

在每台 VM 准备兼容的节点工具、CRI 和内核配置。记录唯一主机名、控制面入口、Pod/Service 网段与 CNI。init 后确认 API 可达，部署选定 CNI 并加入 worker。等节点、CoreDNS 和测试工作负载都就绪，再验证跨节点网络。

kubeadm 节点安装记录应包括控制面版本、kubelet 和 kubectl 版本偏差、容器运行时及 cgroup driver、镜像来源、DNS、网络地址和证书。使用经目标版本文档核对的配置文件，以便复建。控制面接入地址一开始就规划好，否则将来扩成高可用时，客户端、证书和其他节点都需要重新验证。

<a id="topic-12"></a>

### 12. 节点加入、移除与维护

#### 12.1 把节点维护当作一次有容量约束的迁移

加入会增加一台可供选择的机器，但现有 Pod 通常不会自动搬过去。cordon 将已有节点标成不可调度，现有服务仍会运行。drain 尝试通过驱逐等方式移走可迁移工作负载。真正的替代通常是控制器创建新 Pod，由新进程重新加载数据。卸下旧节点前要确认需要保留的状态已经转移，单独删除 Node 记录不会替你关闭主机或备份本地磁盘。

**推演两个副本。** PDB 是 Pod 中断预算，假设选择器只匹配两个健康副本，`minAvailable: 1`，允许先自愿驱逐其中一个。替代副本迟迟未就绪时，另一个健康副本通常不能再被自愿驱逐。检查 PDB 的 currentHealthy、desiredHealthy 和 disruptionsAllowed，再找新 Pod 的调度事件。若没有空闲 GPU，先补足容量或调整窗口。直接绕过预算会把维护阻塞转化成业务中断风险。[中断预算的语义](https://kubernetes.io/docs/tasks/run-application/configure-pdb/)

cordon 阻止常规新调度，drain 驱逐可迁移工作负载，维护后 uncordon。先检查 PDB 和本地数据。

维护前查节点 Pod、PDB、训练检查点和本地卷。排空后观察服务端点和训练任务状态。修复节点后确认 Ready，再恢复接收调度。

维护前先评估本节点占用的训练 GPU、检查点年龄及其他节点是否能容纳任务。PDB 约束使用 Eviction API 的自愿中断，Deployment 自身滚动发布按其发布策略控制。维护窗口分批推进，检查节点全面就绪、监控恢复与端点数，再进行下一台。

<a id="topic-13"></a>

### 13. 集群高可用与备份恢复

#### 13.1 先指定要抵抗的故障

三台控制面分别位于 A、B、C 三个故障域，每台各有一个 API Server 和一个 etcd 投票成员。客户端通过冗余入口访问健康后端。失去 A 后，剩余两个成员仍构成多数，控制器和调度器若失去活动实例还要完成重新选举。如果唯一的负载均衡入口也在 A，后端健康仍无法保证用户能访问。因此要逐层画出客户端、入口、API、状态存储、工作节点和模型仓库。

#### 13.2 量化备份能挽回多少

假设 10:00 是最近可用快照，10:17 发生故障，10:32 API 恢复，10:44 第一条完整预测通过。若从快照恢复且没有更新的日志可回放，可能丢失 17 分钟的控制面变更。以故障发生到业务通过为口径，恢复耗时 27 分钟。若要求 RPO 不超过 10 分钟、RTO 不超过 30 分钟，这次演练的丢失窗口超标，恢复耗时达标。模型和训练数据要单独计算，必要时再验证两份备份能否对应同一个任务版本。

快照频率、可恢复性与保留周期应分开评审。更频繁的快照无法自动修复已写入的错误配置，仍要保留多个时间点，并演练在隔离环境恢复。

把业务正常运行时切换控制面入口的演练，与状态已经丢失后从快照重建的演练分开记录。前者验证服务连续性，后者验证恢复能力。

三成员 etcd 可容忍一个成员失效。稳定 API 入口和 etcd 多数派都需验证。演练分别模拟节点停机、API 入口失效和快照恢复，记录恢复时间。

HA 规划要分别设置控制面可用目标和数据恢复目标。RPO 表示可容忍数据丢失窗口，RTO 表示恢复可用的时间目标。恢复演练核查 API 端点、认证、调度、DNS、存储访问、GPU 任务及外部服务入口。生产回滚要考虑版本兼容与已写入的数据结构。

## 三次复习怎样验收

- **第一次**拿一张白纸画出 API、控制器、调度器与节点。能说明“对象创建成功但还没进程”的原因即可开始建群。
- **第二次**遮住排查表，给自己一个状态组合。若 nodeName 已有值且 ErrImageNeverPull，先去目标节点核对镜像。若完全没有 Pod，先查上级控制器的事件。
- **第三次**为两张满载的 GPU 设计维护窗口。既要核算节点失效后还剩多少可用吞吐，也要说明 PDB、替代副本、预热和回退分别由谁检查。

<a id="practice"></a>

## 实践与自测

### 第一次建群之前

在 Ubuntu / WSL2 的同一个 Bash 终端执行。`command -v` 应分别打印三个工具的路径。缺少哪个就先补对应工具，再回到同一终端核对。Windows PowerShell 中能找到 kubectl，并不能保证 Ubuntu 里有相同的命令和配置。

~~~bash
uname -m
command -v docker kind kubectl
docker info --format '{{.OSType}}'
kind version
kubectl version --client
docker image inspect lab-api:v1 --format '{{.Id}}'
~~~

- Docker 未连接时，回 [02 的引擎自检](./02_Docker.md) 确认服务与 WSL 集成。最后一条提示缺镜像时回 02 构建静态实验镜像。
- kind 不存在时，按 [kind Linux 安装步骤](https://kind.sigs.k8s.io/docs/user/quick-start/#installation) 选择主机架构。通常 x86_64 对应 amd64，aarch64 对应 arm64。
- kubectl 不存在时，按 [Linux 安装与校验](https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/) 使用与目标控制面兼容的版本。初次建群前没有上下文是正常情况。

在同一个 Bash 环境确认 `docker info` 能连接 Linux 容器后端，并确认 `kind version`、`kubectl version --client` 和 `docker image inspect lab-api:v1` 成功。镜像来自 [02 的 Docker 实验](./02_Docker.md)。如已存在同名 kind 集群，先用 `kind get clusters` 和 `kubectl --context kind-infra-lab get nodes` 核对集群用途和节点数。新建集群时，在空目录保存 `kind.yaml`。

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
  - role: worker
  - role: worker
```

```bash
kind create cluster --name infra-lab --config kind.yaml --wait 2m
kubectl --context kind-infra-lab wait --for=condition=Ready nodes --all --timeout=120s
kubectl --context kind-infra-lab get nodes -o wide
kubectl --context kind-infra-lab get pods -n kube-system -o wide
kind load docker-image lab-api:v1 --name infra-lab
```

预期三个节点 Ready。找出控制面组件所在节点，以及哪些代理在每个节点都有副本。若启动停滞，保留 `kind export logs ./infra-lab-logs --name infra-lab` 的输出。04～08 会继续使用此实验集群，后续示例显式指定 kind-infra-lab 上下文。

### 追踪一次发布

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k get --raw='/readyz?verbose'
k create namespace infra-trace03
kn() { k -n infra-trace03 "$@"; }
kn create deployment trace-api --image=lab-api:v1 --replicas=2
kn rollout status deployment/trace-api --timeout=90s
kn get deploy,rs,pod -l app=trace-api -o wide
kn get events --sort-by=.metadata.creationTimestamp
~~~

在同一个 Bash 终端继续。这里用 02 章的 CPU 测试服务验证第 1 节的对象关系，无需 GPU。先核对两个 Pod 的属主、UID 和节点，再查看 Service 实际选中了哪些地址。

~~~bash
kn get rs -l app=trace-api -o custom-columns='RS:.metadata.name,OWNER:.metadata.ownerReferences[0].name'
kn get pods -l app=trace-api -o custom-columns='POD:.metadata.name,UID:.metadata.uid,OWNER:.metadata.ownerReferences[0].name,NODE:.spec.nodeName,IP:.status.podIP'
kn expose deployment trace-api --port=80 --target-port=8000
kn get svc trace-api -o wide
kn get endpointslices -l kubernetes.io/service-name=trace-api -o yaml
~~~

对比 EndpointSlice 的 `endpoints[].addresses` 和 Pod IP，再核对 `conditions.ready`、`targetRef.name` 和 `ports[].port`。控制器异步更新，刚创建时可能需要稍等重查。这里还没配置业务就绪探针，端点就绪只反映当前 Kubernetes 就绪判定，不能证明模型已完成预热。

下面仅删除实验命名空间中该 Deployment 管理的一个测试 Pod。记录删除前的 UID，观察控制器补建副本。

~~~bash
victim=$(kn get pods -l app=trace-api -o jsonpath='{.items[0].metadata.name}')
kn delete pod "$victim" --timeout=90s
kn get pods -l app=trace-api -w
~~~

留意新名字出现，等到两个不同且未进入 Terminating 的 Pod 都为 1/1 Ready。按 Ctrl+C 只停止观察。若 90 秒内仍未补齐，先看 ReplicaSet、Pod 事件和下面的排障表。一次 `rollout status` 可能读到删除前的旧状态，不能单独证明替代成功。继续在同一终端核对实际对象。

~~~bash
kn wait --for=condition=Ready pod -l app=trace-api --timeout=90s
kn get pods -l app=trace-api -o custom-columns='POD:.metadata.name,UID:.metadata.uid,OWNER:.metadata.ownerReferences[0].name,NODE:.spec.nodeName,IP:.status.podIP'
kn get endpointslices -l kubernetes.io/service-name=trace-api -o yaml
kn get svc trace-api -o wide
~~~

核对 EndpointSlice 的两个就绪端点是否对应当前两个 Pod 的名称和 UID。若仍指向旧 Pod，间隔几秒重新读取，直到端点更新。若长期不符，检查 Service 选择器、Pod 标签与就绪条件。

预期 ReplicaSet 名称和 Service 的 ClusterIP 保持不变，替代 Pod 的 UID 一定改变，节点和 IP 则可能复用。若发布卡住，先查 Pod 是否绑定节点，再按下表定位。保存证据后用 `k delete namespace infra-trace03` 清理本节资源。

| 现象 | 首查 |
| --- | --- |
| API 连接失败 | 当前 context、入口、证书和 API readiness |
| 有 Deployment 无 Pod | ReplicaSet 事件、配额与准入 |
| Pod 无节点 | 资源、标签、污点、卷拓扑 |
| 已绑定却起不来 | 镜像、CNI、挂载、运行时 |

- [ ] 能从 Pod 完整追到 Deployment、节点与容器，保存一次失败事件和解决步骤。
- [ ] 能解释 kubeadm 初始化后 CNI 与 worker 加入分别解决什么问题。

## 实战 · 三阶段定位和节点维护

使用本章的 kind 和 02 构建的本地镜像。下列练习只操作 `infra-lab`。集群中已存在同名对象时先核对用途。

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k get nodes
k create namespace infra-s03
k -n infra-s03 run broken-image --image=lab-api:missing --image-pull-policy=Never
k -n infra-s03 get pod broken-image -o wide
k -n infra-s03 describe pod broken-image
k -n infra-s03 get events --sort-by=.metadata.creationTimestamp
~~~

演示镜像未加载到节点。调度是异步的，若首次读不到节点或镜像事件，先用 `k -n infra-s03 wait --for=condition=PodScheduled pod/broken-image --timeout=30s`，再重新 describe。绑定后预期出现 `ErrImageNeverPull`，事件提示本地镜像缺失。与 07 的无匹配节点故障对照，后者没有 nodeName。保存事件后删除这个无控制器管理的 Pod，再开始排空实验，否则它落在所选 worker 上时会拦住 drain。

~~~bash
k -n infra-s03 delete pod broken-image
k -n infra-s03 create deployment move-api --image=lab-api:v1 --replicas=2
k -n infra-s03 patch deployment move-api --type=strategic -p \
  '{"spec":{"template":{"spec":{"containers":[{"name":"lab-api","readinessProbe":{"httpGet":{"path":"/health","port":8000},"periodSeconds":2}}]}}}}'
k -n infra-s03 rollout status deployment/move-api --timeout=90s
k -n infra-s03 get pod -l app=move-api -o wide
k -n infra-s03 create poddisruptionbudget move-api --selector app=move-api --min-available=1
k -n infra-s03 get poddisruptionbudget
~~~

这个 Deployment 用 02 镜像的 `/health` 检查就绪，让 PDB 更贴近应用实际可用状态。从上一步选一个承载实验副本的 worker。在独立 kind 集群先用 `k get pods -A --field-selector spec.nodeName=NODE` 检查目标节点，再执行 `k cordon NODE` 和 `k drain NODE --ignore-daemonsets --timeout=90s`。成功后等 `k -n infra-s03 rollout status deployment/move-api --timeout=90s`，对照旧、新 Pod UID 和节点分布。PDB 的 `minAvailable: 1` 限制自愿驱逐时的可用副本数。若两个副本原先同节点，可能需要等第一个替代副本就绪后才能继续驱逐。遇到超时按 PDB、无主 Pod 或本地数据继续排查。无论成功或中止都执行 `k uncordon NODE`，再用 `k get nodes` 确认节点可调度。最后用 `k delete namespace infra-s03` 清理实验工作负载。

## 生产故障复盘与面试

| 题目 | 答题证据链 |
| --- | --- |
| 昨晚模型服务还能访问，今早控制面 API 连接超时，怎样评估影响 | 分别测外部入口、业务 API 与控制面，确认超时位置。读已有状态和验证新写入分别看。恢复后按单副本变更验证控制循环和调度 |
| 扩节点后 50% Pod 长期 Pending | 按有无 nodeName 划分，检查新节点 Ready、可分配量、污点、CNI 及运行时。用具体事件量化每类原因，分批上线与回滚 |
| 需要跨可用区做 HA，如何验收 | 从可用目标确认故障域、etcd 多数派、API 入口与持久数据，演练单域失效及快照恢复，记录 RPO、RTO 和业务恢复条件 |
| 训练任务不允许随意中止，怎样升级 worker | 建立可用容量和任务可中断性列表，与任务 owner 协调检查点。用 PDB 与调度约束保护，先小批维护，再逐级扩展 |

- [ ] 能将同样的 Pending 表象拆成调度与容器创建两个阶段。
- [ ] 能从 API 健康、节点健康、业务请求可用三个层次给出独立证据。
- [ ] 能写出完整的 kubeadm 预检查和一份含验收标准的节点升级手册。

## 进阶实战 · 在三台 Linux VM 搭建 kubeadm 集群

准备一台控制面和两台 worker Linux VM，各自使用不同主机名和节点 IP。按目标 Kubernetes 版本的安装说明准备 kubeadm、kubelet 和容器运行时，核对 swap 策略、内核网络、CRI socket 与 cgroup driver。管理命令在控制面 VM 执行，显式指定该集群的 kubeconfig。为三台 VM 记录版本和 IP。确认 worker 可以访问稳定 API 入口，控制面可访问节点 kubelet，CNI 所需的节点间端口也在测试网段内可达。etcd 端口按实际控制面拓扑限制访问范围。[Kubernetes 端口与协议](https://kubernetes.io/docs/reference/networking/ports-and-protocols/)

| 阶段 | 验收 | 失败时 |
| --- | --- | --- |
| 节点预备 | 版本可追溯，containerd 与 kubelet 单元可读，CRI 连通 | 查运行时服务与实际 socket，核对 cgroup driver 和预检输出 |
| 地址规划 | VM、Pod、Service 网段互不重叠，稳定 API 入口可解析 | 核对 VPN、办公网、宿主 NAT、双网卡和防火墙路径 |
| 控制面初始化 | 本机访问 API 并通过 readiness | 查 kubelet 和静态 Pod，确认镜像仓库和证书 SAN |
| 安装 CNI | 插件配置已提交，随后检查各节点上的插件 Pod | 按所选插件核对 Pod 网段、节点接口、DaemonSet 或其他控制器事件 |
| 添加 worker | 注册两台 worker，全部节点和 CoreDNS 就绪，跨节点请求成功 | 核对 token、CA 校验、入口、节点心跳和 CNI |

先用 `kubeadm config print init-defaults` 查看安装版本的默认配置。以下命令在控制面 VM 执行。按实验网络填写四个变量。`API_ENDPOINT` 是所有 VM 都能访问的稳定 DNS 名或地址加端口，`CONTROL_PLANE_IP` 是当前控制面 VM 要通告的接口 IP。`POD_CIDR` 按所选 CNI 方案设置，`SERVICE_CIDR`、Pod 网段与 VM 子网、VPN 路由均需避免冲突。节点检测到多个 CRI 时，在 init 和 join 中显式指定各自的 `--cri-socket`。

~~~bash
sudo kubeadm init --kubernetes-version "$(kubeadm version -o short)" \
  --control-plane-endpoint "${API_ENDPOINT:?}" \
  --apiserver-advertise-address "${CONTROL_PLANE_IP:?}" \
  --pod-network-cidr "${POD_CIDR:?}" \
  --service-cidr "${SERVICE_CIDR:?}"
vmk() { sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf "$@"; }
vmk get --raw='/readyz?verbose'
vmk get pods -n kube-system -o wide
~~~

按选定 CNI 的版本文档安装一个插件，配置对应的 Pod 网段。清单安装命令通过 `vmk` 执行。若插件使用 Helm 等客户端，显式指定 `/etc/kubernetes/admin.conf`。随后把初始化生成的 `kubeadm join` 命令交给两台专用 worker，以 sudo 执行。需要更新命令时，在控制面用 `sudo kubeadm token create --print-join-command`。实验记录须移除令牌和管理员 kubeconfig 内容。CoreDNS 可能在 CNI 或可调度 worker 尚未就绪时保持 Pending，因此在 worker 加入后做最终验收。

~~~bash
vmk get nodes -o wide -L kubernetes.io/hostname
vmk wait --for=condition=Ready nodes --all --timeout=180s
vmk -n kube-system rollout status deployment/coredns --timeout=180s
vmk -n kube-system get pods -o wide
~~~

先确认节点列表确实有一台控制面和两台 worker。`--all` 只等待已经注册的节点，不能发现遗漏的 worker。然后按 [05 的后端 IP、Service IP 和 DNS 对照](./05_K8s_Networking.md) 检查跨节点请求。把服务端和客户端通过 `spec.nodeSelector` 分别放在两个 worker，并用 `get pods -o wide` 证实放置。复用 02 的镜像时，先把镜像推送到两台 worker 都可拉取的实验仓库，并把清单中的镜像改成对应仓库地址。若后端 IP 可达而服务名失败，再分别核对 Service 端点与 CoreDNS。归档测试结果后回收专用实验 VM 和实验资源。

### 高可用与升级演练设计

- 高可用至少规划多控制面副本、稳定入口和 etcd 多数派。以三个控制面成员为例，单成员不可用时验证 API 新请求与 replica 调谐，观察控制面恢复时间。不要同时注入第二个故障来模拟正常的单点保护。
- 升级前把 Kubernetes、运行时、CNI、CSI、GPU 组件版本写成兼容矩阵。先在同版本实验环境核对 kubeadm 升级计划和目标版本偏差，再分控制面与 worker 批次执行。
- 每批升级设置停止条件：API 错误或写入延迟异常、新节点不 Ready、EndpointSlice 中可用端点不足、训练恢复异常。继续前保留每阶段证据。

<a id="review"></a>

## 资深实战 · 从 etcd 快照恢复并量化丢失窗口

用两套彼此隔离的一节点 etcd 演习，分别代表事故前的源成员与从快照新建的恢复成员。需要 Bash 和 Docker Engine，使用发行方提供、同时包含 etcd/etcdctl/etcdutl 的固定版本镜像。实验不接入 Kubernetes，不发布端口，不接触宿主机或真实集群的数据库。能独立验证备份可读、恢复状态来自正确修订号，还须进一步演练 API 和工作负载恢复。

确认 `docker context show` 指向自用的实验 Engine。将下方脚本保存为 `etcd-restore-lab.sh`，用 `bash etcd-restore-lab.sh` 执行。示例固定为 etcd v3.6 系列的一个版本，可用 `ETCD_IMAGE` 指定其他兼容发布镜像。真实备份的工具与数据版本要按发布说明核对。

~~~bash
#!/usr/bin/env bash
set -euo pipefail
image="${ETCD_IMAGE:-quay.io/coreos/etcd:v3.6.0}"
docker pull "$image"
volume=$(docker volume create)
lab="infra-etcd-${volume:0:12}"
source="$lab-source"
restored="$lab-restored"
mount="type=volume,source=$volume,target=/lab"

cleanup() {
  docker container rm --force "$source" "$restored" >/dev/null 2>&1 || true
  docker volume rm "$volume" >/dev/null
}
trap cleanup EXIT

timestamp() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

start_lab_member() {
  docker run -d --name "$1" --network none --mount "$mount" \
    --entrypoint /usr/local/bin/etcd "$image" --name demo --data-dir "$2" \
    --listen-client-urls http://127.0.0.1:2379 --advertise-client-urls http://127.0.0.1:2379 \
    --listen-peer-urls http://127.0.0.1:2380 --initial-advertise-peer-urls http://127.0.0.1:2380 \
    --initial-cluster "demo=http://127.0.0.1:2380" --initial-cluster-token "$3"
}

ectl() {
  local member="$1"
  shift
  docker exec "$member" /usr/local/bin/etcdctl --endpoints http://127.0.0.1:2379 "$@"
}

wait_for_endpoint() {
  local member="$1"
  local attempt
  for attempt in {1..20}; do
    if ectl "$member" --dial-timeout=1s --command-timeout=2s endpoint health; then
      return 0
    fi
    sleep 1
  done
  docker logs "$member" >&2
  return 1
}

start_lab_member "$source" /lab/source-data source-lab
wait_for_endpoint "$source"
ectl "$source" put /lab/workload config-v1
ectl "$source" snapshot save /lab/snapshot.db
printf 'snapshot_saved_at=%s\n' "$(timestamp)"
docker exec "$source" /usr/local/bin/etcdutl snapshot status /lab/snapshot.db -w table
ectl "$source" put /lab/workload config-v2-after-snapshot
ectl "$source" endpoint status -w table
before=$(ectl "$source" get /lab/workload --print-value-only)
[[ "$before" == config-v2-after-snapshot ]]
printf 'source_value=%s\n' "$before"
printf 'source_stop_requested_at=%s\n' "$(timestamp)"
docker stop "$source"
printf 'source_stopped_at=%s\n' "$(timestamp)"
started=$SECONDS

docker run --rm --network none --mount "$mount" \
  --entrypoint /usr/local/bin/etcdutl "$image" snapshot restore /lab/snapshot.db \
  --data-dir /lab/restored-data --name demo \
  --initial-cluster demo=http://127.0.0.1:2380 \
  --initial-advertise-peer-urls http://127.0.0.1:2380 --initial-cluster-token restored-lab
start_lab_member "$restored" /lab/restored-data restored-lab
wait_for_endpoint "$restored"
ectl "$restored" endpoint status -w table
after=$(ectl "$restored" get /lab/workload --print-value-only)
[[ "$after" == config-v1 ]]
ectl "$restored" put /lab/recovery-canary write-ok
[[ "$(ectl "$restored" get /lab/recovery-canary --print-value-only)" == write-ok ]]
printf 'restored_value=%s verified_at=%s lab_restore_elapsed=%ds\n' \
  "$after" "$(timestamp)" "$((SECONDS - started))"
~~~

通过条件是源端读到 `config-v2-after-snapshot`、恢复后读到 `config-v1`，且恢复成员能写入并读回 canary。对照 snapshot status 与两次 endpoint status 的修订号。用快照和源停止的 UTC 时间估算本次演练的丢失窗口，并注明实际丢失的写操作。`lab_restore_elapsed` 从旧容器已停止开始，到新成员通过读写检查结束。生产 RTO 还要从故障开始计算探测、决策和业务恢复阶段。脚本退出时自动移除本次创建的两个容器和临时卷，按需把终端输出保存为实验记录。

### 将实验验收迁移到临时 kubeadm 环境

- 先确认 etcd 多数派、节点故障域、快照版本与备用密钥。单成员异常时评估修复成员，失去多数派且不能原地恢复时进入经验证的快照方案。启动前保留原数据目录、静态 Pod 清单、证书和加密配置。
- 若在原控制面恢复 Kubernetes，先停止全部 kube-apiserver，再用同一快照恢复各 etcd 成员，核对新成员地址和多数派后恢复 API。按所用 etcd 版本为 Kubernetes 恢复配置 revision bump 与 mark-compacted，使旧 watch 重新列举对象。恢复后按运行手册刷新相关控制器和 kubelet 状态。恢复成员与旧集群隔离。[Kubernetes etcd 恢复顺序](https://kubernetes.io/docs/tasks/administer-cluster/configure-upgrade-etcd/#restoring-an-etcd-cluster)
- 把阶段用时拆成数据库恢复、API readiness、控制器重新同步、实际工作负载恢复。使用代表性的 Namespace、Deployment、RBAC、PVC 和业务请求做验收。数据库备份并不包含远端卷、对象存储、外部模型和 DNS 配置。
- 留存快照时间、校验结果、丢失对象或变更，以及最新可恢复点。回退需保留原集群和已恢复集群的隔离边界。若恢复 API 已接受新业务写入，先评估这些写入，不能只切回地址就宣告安全回退。

## 官方参考

- [etcd 容器部署](https://etcd.io/docs/v3.6/op-guide/container/)
- [etcd 快照恢复、修订号和成员配置](https://etcd.io/docs/v3.6/op-guide/recovery/)

- [Kubernetes 组件](https://kubernetes.io/docs/concepts/overview/components/)
- [kind 快速入门](https://kind.sigs.k8s.io/docs/user/quick-start/)
- [kubeadm 创建集群](https://kubernetes.io/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm/)
- [kubeadm 安装前提](https://kubernetes.io/docs/setup/production-environment/tools/kubeadm/install-kubeadm/)
- [kubeadm 高可用架构](https://kubernetes.io/docs/setup/production-environment/tools/kubeadm/high-availability/)
- [etcd 运维](https://kubernetes.io/docs/tasks/administer-cluster/configure-upgrade-etcd/)
- [组件版本偏差与升级顺序](https://kubernetes.io/releases/version-skew-policy/)
- [节点排空与维护](https://kubernetes.io/docs/tasks/administer-cluster/safely-drain-node/)
