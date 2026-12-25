# AI Infra 平台构建与 Kubernetes 实战计划

[返回学习进度](../Learning_Progress.md) · [00 零基础学习路线](./00_Start_Here.md) · [第一课与实验代码](./starter/README.md)

[资深岗位验收与作品集](#senior-ai-infra)覆盖平台、训练、推理和规模化运维的实战交付。

**零基础从这里开始。** 今天先在 Windows 运行一个预测服务，学会发请求和读错误。前两周练 Python、HTTP、Linux 和 Git，第 3～8 周把同一个服务放进容器和本地集群。按 [00 的阶段任务](./00_Start_Here.md) 练习，下面的 01～21 用来查知识点。已有基础时可以使用第三节的 16 周集中训练表。

已有环境记录为 Windows、WSL2、GTX 1650 4 GB。零基础前八周用 CPU 完成，GPU 实验单独验证硬件和运行环境。缺少多卡时先做 CPU 流程验证，真实 GPU 性能和多卡实验保留为待办。

# 一、AI Infra 技术全景

先建立一个整体认知，知道自己学习的技术在平台中处于什么位置。

```text
┌─────────────────────────────────────────────┐
│              AI 平台应用层                   │
│  用户管理 / 任务提交 / 模型管理 / 资源管理    │
├─────────────────────────────────────────────┤
│              AI 工作负载层                   │
│  分布式训练 / 推理服务 / 模型微调 / Notebook  │
├─────────────────────────────────────────────┤
│              AI 框架层                       │
│  PyTorch / DeepSpeed / Ray / vLLM / SGLang  │
├─────────────────────────────────────────────┤
│              资源调度层                      │
│  Kubernetes / Volcano / Kueue / GPU 调度    │
├─────────────────────────────────────────────┤
│              基础设施层                      │
│  Docker / containerd / 网络 / 存储 / 监控    │
├─────────────────────────────────────────────┤
│              硬件与操作系统层                │
│  Linux / GPU / CUDA / RDMA / NVLink         │
└─────────────────────────────────────────────┘
```

# 二、详细学习清单

优先级定义

- 🔴 P0：必须掌握，能够独立实践
- 🟠 P1：重点掌握，具备项目开发能力
- 🟢 P2：进阶学习，深入底层原理

## 第一阶段：Linux 与容器基础（1～2 周）

### 1. Linux 基础 🔴

[01 Linux 基础与排障练习](./01_Linux_Basics.md)

- [ ] Linux 常用命令与 Shell 脚本
- [ ] 用户、权限与文件系统
- [ ] 进程管理与 systemd
- [ ] CPU、内存、磁盘资源管理
- [ ] Linux Namespace 隔离机制
- [ ] Cgroups 资源限制机制
- [ ] Linux 网络与路由
- [ ] DNS、TCP/IP、HTTP、负载均衡
- [ ] 系统性能分析与故障排查

### 2. Docker 与容器技术 🔴

[02 Docker 与容器技术](./02_Docker.md)

- [ ] Docker 基本操作
- [ ] Dockerfile 编写
- [ ] 镜像分层与构建优化
- [ ] Docker 网络模式
- [ ] Volume 数据持久化
- [ ] Docker Compose
- [ ] Harbor 私有镜像仓库
- [ ] OCI、containerd、runc 基本原理
- [ ] NVIDIA Container Toolkit

**实战目标**

将一个基于 FastAPI + PyTorch 的模型服务打包成 Docker 镜像，完成构建、推送、部署和 API 调用。

---

## 第二阶段：Kubernetes 核心能力（3～4 周）

这是整个学习路线中最重要的阶段。

### 3. K8s 架构与集群部署 🔴

[03 K8s 架构与集群部署](./03_K8s_Cluster.md)

- [ ] Kubernetes 整体架构
- [ ] Control Plane 与 Worker Node
- [ ] API Server
- [ ] etcd
- [ ] Scheduler
- [ ] Controller Manager
- [ ] Kubelet
- [ ] Kube-proxy
- [ ] kubectl 常用操作
- [ ] 使用 Kind 搭建本地集群
- [ ] 使用 kubeadm 搭建多节点集群
- [ ] 节点加入、移除与维护
- [ ] 集群高可用与备份恢复

### 4. K8s 工作负载 🔴

[04 K8s 工作负载](./04_K8s_Workloads.md)

- [ ] YAML 配置文件编写
- [ ] Pod 生命周期
- [ ] Deployment
- [ ] ReplicaSet
- [ ] StatefulSet
- [ ] DaemonSet
- [ ] Job / CronJob
- [ ] Init Container
- [ ] Sidecar
- [ ] ConfigMap / Secret
- [ ] 健康检查与就绪检查
- [ ] 滚动更新与版本回滚

### 5. K8s 网络 🔴

[05 K8s 网络](./05_K8s_Networking.md)

- [ ] Kubernetes 网络模型
- [ ] Service
- [ ] ClusterIP / NodePort / LoadBalancer
- [ ] Ingress / Gateway API
- [ ] CoreDNS
- [ ] CNI 网络插件
- [ ] Calico / Cilium
- [ ] NetworkPolicy
- [ ] Pod 跨节点通信原理

### 6. K8s 存储 🔴

[06 K8s 存储](./06_K8s_Storage.md)

- [ ] Volume
- [ ] PV / PVC
- [ ] StorageClass
- [ ] CSI 存储插件
- [ ] NFS 共享存储
- [ ] MinIO 对象存储
- [ ] Ceph 分布式存储
- [ ] 模型权重与训练数据挂载

### 7. K8s 资源调度 🔴

[07 K8s 资源调度](./07_K8s_Scheduling.md)

- [ ] Requests / Limits
- [ ] QoS 服务质量等级
- [ ] NodeSelector
- [ ] Node Affinity
- [ ] Pod Affinity / Anti-Affinity
- [ ] Taints / Tolerations
- [ ] PriorityClass 与抢占机制
- [ ] ResourceQuota
- [ ] LimitRange
- [ ] HPA 自动扩缩容
- [ ] Scheduler 调度流程

### 8. K8s 应用管理与权限 🟠

[08 K8s 应用管理与权限](./08_K8s_Management.md)

- [ ] Namespace 多租户隔离
- [ ] RBAC 权限管理
- [ ] ServiceAccount
- [ ] Helm Chart 编写
- [ ] Kustomize
- [ ] Argo CD
- [ ] GitOps
- [ ] CI/CD 自动部署

**实战目标**

独立搭建一个包含 1 个控制节点、2 个工作节点的 Kubernetes 集群，实现应用部署、服务访问、持久化存储、资源限制、自动扩缩容及故障排查。

---

## 第三阶段：GPU 基础设施（2 周）

这是从通用云原生工程进入 AI Infra 的关键阶段。

### 9. GPU 与 CUDA 基础 🔴

[09 GPU 与 CUDA 基础](./09_GPU_CUDA.md)

- [ ] GPU 基本架构
- [ ] GPU 显存与计算单元
- [ ] CUDA 基本概念
- [ ] NVIDIA Driver 与 CUDA 的关系
- [ ] cuDNN
- [ ] NCCL 集合通信
- [ ] PCIe / NVLink / NVSwitch
- [ ] FP32 / FP16 / BF16 / FP8
- [ ] nvidia-smi 使用与问题排查
- [ ] GPU 利用率与显存分析

### 10. Kubernetes GPU 管理 🔴

[10 Kubernetes GPU 管理](./10_K8s_GPU.md)

- [ ] GPU 容器运行环境
- [ ] NVIDIA Device Plugin
- [ ] NVIDIA GPU Operator
- [ ] K8s Device Plugin 工作原理
- [ ] GPU 资源申请与分配
- [ ] GPU 节点标签与调度
- [ ] GPU 资源配额
- [ ] GPU 共享与隔离
- [ ] MIG
- [ ] Time-Slicing
- [ ] MPS
- [ ] DCGM GPU 监控

### 11. AI 任务调度 🟠

[11 AI 任务调度](./11_AI_Scheduling.md)

- [ ] Kubernetes 默认调度器的局限
- [ ] Gang Scheduling
- [ ] Queue 队列管理
- [ ] Fair Sharing 公平调度
- [ ] 资源抢占与回收
- [ ] GPU 资源碎片问题
- [ ] 拓扑感知调度
- [ ] Volcano
- [ ] Kueue

**实战目标**

搭建 GPU Kubernetes 集群，实现多个用户提交 GPU 任务、资源配额限制、任务排队和 GPU 使用情况监控。

---

## 第四阶段：AI 训练与推理平台（3～4 周）

### 12. 深度学习与分布式训练 🟠

[12 深度学习与分布式训练](./12_Distributed_Training.md)

- [ ] PyTorch 基本使用
- [ ] 模型训练完整生命周期
- [ ] Dataset / DataLoader
- [ ] Checkpoint 保存与恢复
- [ ] 单机单卡训练
- [ ] 单机多卡训练
- [ ] 多机多卡训练
- [ ] Data Parallel
- [ ] DDP
- [ ] FSDP
- [ ] Tensor Parallel
- [ ] Pipeline Parallel
- [ ] DeepSpeed ZeRO
- [ ] NCCL 通信原理
- [ ] torchrun

### 13. AI 训练平台 🟠

[13 AI 训练平台](./13_Training_Platform.md)

- [ ] Kubeflow
- [ ] Kubeflow Trainer
- [ ] Ray / KubeRay
- [ ] JupyterHub / Notebook
- [ ] MLflow 实验管理
- [ ] Argo Workflows
- [ ] 训练任务提交与状态管理
- [ ] 数据集管理
- [ ] 模型版本管理
- [ ] 训练日志管理
- [ ] 训练失败重试与断点续训

### 14. 大模型推理服务 🔴

[14 大模型推理服务](./14_LLM_Inference.md)

- [ ] Transformer 基本原理
- [ ] LLM 推理过程
- [ ] Prefill / Decode
- [ ] KV Cache
- [ ] Continuous Batching
- [ ] PagedAttention
- [ ] 模型量化
- [ ] vLLM
- [ ] SGLang
- [ ] KServe
- [ ] OpenAI 兼容 API
- [ ] 多模型部署
- [ ] 推理服务自动扩缩容
- [ ] 推理性能压测
- [ ] TTFT、TPOT、吞吐量与延迟分析

**实战目标**

在 Kubernetes 上部署一个开源大模型，提供兼容 OpenAI 的 API，实现模型服务发布、监控、压测和扩缩容。

---

## 第五阶段：监控与可观测性（1～2 周）

### 15. 基础设施监控 🔴

[15 基础设施监控](./15_Observability.md)

- [ ] Prometheus
- [ ] Grafana
- [ ] PromQL
- [ ] Node Exporter
- [ ] kube-state-metrics
- [ ] DCGM Exporter
- [ ] Alertmanager
- [ ] Loki 日志系统
- [ ] OpenTelemetry

### 16. AI 平台专项监控 🟠

[16 AI 平台专项监控](./16_AI_Metrics.md)

- [ ] GPU 利用率
- [ ] GPU 显存使用率
- [ ] GPU 温度与功耗
- [ ] GPU 空闲率
- [ ] 任务排队时间
- [ ] 训练任务成功率
- [ ] 推理请求延迟
- [ ] Tokens/s
- [ ] GPU 小时与资源成本统计

**实战目标**

搭建一套能够展示集群资源、GPU 状态、训练任务、推理性能及异常告警的监控平台。

---

## 第六阶段：AI Infra 平台研发（3～4 周）

如果你希望从部署运维进一步走向平台研发，这部分非常重要。

### 17. Kubernetes 二次开发 🔴

[17 Kubernetes 二次开发](./17_K8s_Development.md)

- [ ] Golang 基础与并发编程
- [ ] Kubernetes API
- [ ] client-go
- [ ] Informer
- [ ] Reflector
- [ ] WorkQueue
- [ ] Controller
- [ ] CRD 自定义资源
- [ ] Operator 开发
- [ ] Kubebuilder
- [ ] controller-runtime
- [ ] Admission Webhook
- [ ] Scheduler Framework

### 18. AI 平台后端开发 🔴

[18 AI 平台后端开发](./18_Platform_Backend.md)

- [ ] 用户与组织管理
- [ ] 多租户管理
- [ ] 集群管理
- [ ] GPU 资源池管理
- [ ] 资源配额管理
- [ ] 任务提交 API
- [ ] 任务生命周期管理
- [ ] 镜像管理
- [ ] 数据集管理
- [ ] 模型管理
- [ ] 在线推理服务管理
- [ ] 日志实时查看
- [ ] Web Terminal
- [ ] 资源计量与计费
- [ ] 审计日志

**实战目标**

开发自己的 Kubernetes Operator，通过自定义资源 `TrainingJob` 实现 AI 训练任务的创建、调度、状态同步和资源回收。

---

## 第七阶段：高级 AI Infra（长期进阶）

### 19. 高性能网络 🟢

[19 高性能网络](./19_HPC_Networking.md)

- [ ] RDMA
- [ ] InfiniBand
- [ ] RoCE
- [ ] GPUDirect RDMA
- [ ] SR-IOV
- [ ] 多网卡与 Multus
- [ ] NCCL 性能分析
- [ ] 网络拓扑感知

### 20. 高性能存储 🟢

[20 高性能存储](./20_HPC_Storage.md)

- [ ] Lustre
- [ ] JuiceFS
- [ ] 数据缓存与预热
- [ ] 分布式 Checkpoint
- [ ] 高并发模型加载
- [ ] 训练数据 I/O 优化

### 21. 大规模 GPU 集群优化 🟢

[21 大规模 GPU 集群优化](./21_GPU_Cluster_Optimization.md)

- [ ] GPU Bin Packing
- [ ] GPU 碎片整理
- [ ] GPU 故障检测与隔离
- [ ] 训练任务容错与恢复
- [ ] 多集群调度
- [ ] 混合云资源管理
- [ ] GPU 成本优化
- [ ] 大规模集群性能分析

# 三、已有基础后的 16 周集中训练表

适合已经能独立运行程序、定位端口、阅读日志并使用 Git 的学习者，按每天 2～3 小时预算安排。阶段清单中的周数供估算，零基础学习按 [00 路线](./00_Start_Here.md) 先练基本功。已验收的内容直接跳过。

| 时间 | 学习内容 | 阶段产出 |
|---|---|---|
| 第 1 周 | Linux、网络、Docker | 容器化模型服务 |
| 第 2 周 | K8s 架构与部署 | 多节点 K8s 集群 |
| 第 3 周 | K8s 工作负载、网络 | 完整应用部署 |
| 第 4 周 | 存储、资源调度、Helm | 标准化应用部署 |
| 第 5 周 | GPU、CUDA、容器运行环境 | GPU 容器 |
| 第 6 周 | GPU Operator、Volcano | GPU 调度集群 |
| 第 7 周 | Prometheus、Grafana | GPU 监控平台 |
| 第 8 周 | PyTorch、分布式训练 | 分布式训练任务 |
| 第 9 周 | Kubeflow、Ray | 训练平台原型 |
| 第 10 周 | vLLM、推理服务 | 大模型 API 服务 |
| 第 11 周 | 推理压测与扩缩容 | 推理性能分析报告 |
| 第 12 周 | Golang、client-go | K8s 资源管理 API |
| 第 13 周 | CRD、Operator | 自定义训练控制器 |
| 第 14～16 周 | 综合平台研发 | AI Infra 平台 MVP |

# 四、建议贯穿整个学习过程的实战项目

建议直接做一个可以作为简历项目的 **Mini AI Infra Platform（轻量级 AI 算力与模型服务平台）**。

## 技术选型

| 模块 | 推荐技术 |
|---|---|
| 前端 | React / Vue |
| 后端 | Golang + Gin |
| 数据库 | PostgreSQL |
| 缓存 | Redis |
| 容器编排 | Kubernetes |
| 容器运行时 | containerd |
| 镜像仓库 | Harbor |
| GPU 管理 | NVIDIA GPU Operator |
| AI 任务调度 | Volcano |
| 对象存储 | MinIO |
| 共享存储 | NFS |
| 分布式训练 | PyTorch DDP |
| 大模型推理 | vLLM |
| 平台控制器 | Kubebuilder |
| 监控 | Prometheus + Grafana + DCGM |
| 日志 | Loki |
| 部署 | Helm + Argo CD |

## 最终项目架构

```text
                 AI Platform Web UI
                         │
                         ▼
                  API Server (Go)
                         │
       ┌─────────┬───────┴───────┬─────────┐
       ▼         ▼               ▼         ▼
    用户管理   资源管理        训练管理    推理管理
       │         │               │         │
       └─────────┴───────┬───────┴─────────┘
                         │
                Kubernetes API
                         │
       ┌─────────┬───────┴───────┬─────────┐
       ▼         ▼               ▼         ▼
    Operator   Volcano        GPU Operator  监控
       │         │               │         │
       └─────────┴───────┬───────┴─────────┘
                         │
              Kubernetes GPU Cluster
                         │
           ┌─────────────┼─────────────┐
           ▼             ▼             ▼
       GPU Node 1    GPU Node 2    GPU Node 3
                         │
                   NFS / MinIO
```

## 项目功能清单

- [ ] 用户登录与权限管理
- [ ] 查看集群节点信息
- [ ] 查看 GPU 资源使用情况
- [ ] 分配用户 GPU 配额
- [ ] 在线提交训练任务
- [ ] 指定镜像、GPU 数量、启动命令
- [ ] 任务排队与资源调度
- [ ] 实时查看训练日志
- [ ] 训练任务停止与删除
- [ ] 模型上传与版本管理
- [ ] 一键部署大模型推理服务
- [ ] 推理服务 API 管理
- [ ] 资源监控与告警
- [ ] GPU 使用时长统计

# 五、学习环境准备

前期完全可以使用普通电脑学习，无需立即购买 GPU。

| 阶段 | 推荐环境 |
|---|---|
| Linux / Docker | Windows + WSL2 + Ubuntu |
| K8s 入门 | Docker + Kind |
| K8s 多节点部署 | VMware / Hyper-V + 3 台 Ubuntu 虚拟机 |
| K8s 平台开发 | 本地 Kind 集群 |
| GPU 调度实践 | NVIDIA 显卡机器或云 GPU |
| 分布式训练 | 按需租用多 GPU 实例 |
| 高性能网络 | 具备 RDMA 的集群环境 |

# 六、最值得优先掌握的技术

如果时间有限，先集中精力掌握下面这 10 项。

| 排名 | 技术 | 重要程度 |
|---|---|---|
| 1 | Kubernetes | ⭐⭐⭐⭐⭐ |
| 2 | Linux + 网络 | ⭐⭐⭐⭐⭐ |
| 3 | Docker + containerd | ⭐⭐⭐⭐⭐ |
| 4 | Golang + client-go | ⭐⭐⭐⭐⭐ |
| 5 | GPU Operator + Device Plugin | ⭐⭐⭐⭐⭐ |
| 6 | CRD + Operator 开发 | ⭐⭐⭐⭐⭐ |
| 7 | Prometheus + Grafana | ⭐⭐⭐⭐⭐ |
| 8 | Volcano + GPU 调度 | ⭐⭐⭐⭐⭐ |
| 9 | vLLM | ⭐⭐⭐⭐⭐ |
| 10 | PyTorch 分布式训练 | ⭐⭐⭐⭐ |

**建议按以下依赖顺序学习。**

```text
Python 小模型、HTTP 请求与 Git
    ↓
Linux 基础
    ↓
Docker 容器化
    ↓
K8s 集群搭建
    ↓
K8s 应用部署、网络、存储
    ↓
K8s 资源调度
    ↓
GPU 集群管理
    ↓
AI 训练与推理服务
    ↓
K8s 二次开发
    ↓
独立构建 AI Infra 平台
```

部署阶段的验收目标是**独立搭建一个 Kubernetes 多节点实验集群，在上面部署可以正常访问的预测服务，并证明一个副本被删除后能够恢复。**

<a id="senior-ai-infra"></a>

# 七、资深 AI Infra 岗位的验收与作品集

以约 5 年经验岗位的能力深度为学习目标。每个主题至少要能讲清运行机制，独立复现故障，从指标、事件和日志推导原因，并根据容量、时延、成本与风险作出设计选择。案例应注明来自本地实验、真实集群实验还是设计推演。简历和面试使用有可追溯证据的结果。

### 能力验收表

| 能力 | 学习文档 | 达到可面试的证据 |
| --- | --- | --- |
| Linux 与容器排障 | 01～02 | 从端口追到 PID、容器与 cgroup，能区分 CPU 节流、设备不可见、存储权限与网络入口失败 |
| Kubernetes 部署和运维 | 03～08 | 自建集群，按事件追踪发布、网络和卷的故障，展示滚动发布、回滚和权限验证 |
| GPU 管理和批调度 | 09～11、21 | 描述设备上报、准入和调度路径，拿同一批作业评估吞吐、排队、公平性和碎片 |
| 训练稳定性 | 12～13、19～20 | 记录扩展效率、慢 rank、检查点完整性与恢复步骤，能解释故障和恢复成本 |
| 推理系统 | 14～16 | 用固定请求分布度量 TTFT、TPOT、错误率与有效吞吐，依据曲线解释并发、容量和冷启动 |
| 控制面和平台研发 | 17～18 | 用可验证的 API 契约、幂等 reconcile、权限模型、故障状态机和审计链路解释平台行为 |

### 用一个平台项目贯穿章节

#### 第一部分 · 可运维的模型服务

起点为 [00 的预测服务](./starter/README.md) 与 03 的 `kind-infra-lab`。02 的 `lab-api:v1` 用于静态健康检查，`batch-demo:v1` 用于端到端预测。先在 CPU 上跑通请求，再补监控、发布与回滚，逐步替换为从文件加载的模型。将每次镜像发布绑定到代码提交和摘要。设计中说明单副本、双副本、节点故障和模型缓存之间的影响。

- [ ] 记录基线。固定模型、数据、请求分布、压测时长和并发，保存吞吐、错误率及 P50/P95 延迟。
- [ ] 注入探针路径错误、目标端口不匹配或镜像拉取失败，分别保存事件与恢复证据。
- [ ] 做一次滚动发布和回滚，验证业务样例输出、请求错误率和可用副本。
- [ ] 到 14 的推理环境验证流式请求，定义 TTFT、TPOT、端到端延迟与有效吞吐，记录冷启动和请求长度分布。使用真实 GPU 时列出机型、显存、引擎以及版本。

#### 第二部分 · 多租户训练、排队与断点恢复

用 Go API 与 TrainingJob/Job 打通两个测试租户的提交、查询、日志和取消。CPU 环境先验证 Kubernetes 与平台状态机，另用 GPU 或云实验节点验证设备分配和通信。将状态拆成提交、排队、准入、绑定、运行、完成或失败，保存每个阶段的时间戳。

- [ ] 租户 A 和 B 分别拥有权限、配额及数据范围。用允许和拒绝用例确认边界。
- [ ] 重复提交同一请求，验证应用只产生一个逻辑作业和一次配额扣减。构造 API 超时与控制器重启观察结果。
- [ ] 模拟大任务和小任务竞争，比较简单队首与受控回填的等待、完成时间、资源占用量和不同租户的尾部等待。
- [ ] 训练达到某一步后制造中断。确认只从最后完整检查点恢复，记录损失的训练进度、恢复时间与重算 GPU 小时。

#### 第三部分 · 规模化设计与生产演练

根据 19～21 设计一个由两类 GPU 节点池、训练池与在线推理池组成的场景。明确真实测得的数据、配置假设和纸面推演结果。用相同的输入比较两种放置与扩容方案，说明失败会在哪个范围传播。

- [ ] 画 GPU、NIC、节点、机架和数据源拓扑，标注硬约束、偏好和故障域。
- [ ] 分别拟定设备故障、对象存储限流、工作集群失联三份处理流程，写出观测、缓解、恢复条件和复测方法。
- [ ] 估算训练的 GPU 小时、重算成本和恢复上界。对推理明确每百万输出 token 成本、P95 延迟和 SLO 阈值，并注明测量窗口。
- [ ] 选择一条能实测的优化，保存变更前后结果。其他方案保留设计与验证计划。

### 面试与项目材料

每个项目准备以下证据，优先保证各项能被复查。

| 材料 | 应包含的内容 |
| --- | --- |
| 项目 README | 场景、架构、依赖、从空环境复现的步骤、实际验证的环境 |
| 一页设计说明 | 业务目标、容量估算、关键数据流、比较过的方案、选择理由和回退办法 |
| 基线与对照 | 机器、版本、参数、负载、原始结果、差异和代价 |
| 故障复盘 | 影响、时间线、首个证据、根因、恢复过程和复发预防 |
| 演示与自述 | 按“约束 → 设计 → 证据 → 取舍”准备 3 分钟和 15 分钟两个版本 |

面试复盘先练三题。第一题，模型部署成功但 P95 突增，如何建立排查顺序。第二题，集群总空闲充足但单机多卡训练排队，如何验证碎片并制定方案。第三题，控制器提交训练时 API 超时，如何避免重复扣费和副作用。每题准备架构图、首批要看的信号、两个备选方案、风险和判定修复成功的指标。
