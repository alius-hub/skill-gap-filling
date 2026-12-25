# 07 K8s 资源调度

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./06_K8s_Storage.md) · [下一章](./08_K8s_Management.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 11 个知识点</summary>

- [1. Requests / Limits](#topic-1)
- [2. QoS 服务质量等级](#topic-2)
- [3. NodeSelector](#topic-3)
- [4. Node Affinity](#topic-4)
- [5. Pod Affinity / Anti-Affinity](#topic-5)
- [6. Taints / Tolerations](#topic-6)
- [7. PriorityClass 与抢占机制](#topic-7)
- [8. ResourceQuota](#topic-8)
- [9. LimitRange](#topic-9)
- [10. HPA 自动扩缩容](#topic-10)
- [11. Scheduler 调度流程](#topic-11)

</details>

**先算一个单位换算。** Kubernetes 常把一份 CPU 写作 `1` 或 `1000m`，1000m 表示一个 CPU 的计算份额。`Mi` 为二进制计量单位，1 MiB 是 1,048,576 字节。两个副本各申请 25m 和 32Mi，共申请 50m 和 64Mi。后面出现的 HPA 负责根据观测指标调整副本数，新副本还需要找到能容纳这些申请的节点。

**学习目标** 能计算一个 Pod 的可行节点，解释准入拒绝、调度失败、节流和 HPA 扩容之间的区别。

## 核心知识

**从第一课的两个副本开始。** 打开 [starter 清单](./starter/k8s.yaml)。每个容器写了 `25m`、`32Mi`、`250m`、`96Mi` 四个数。先学会计算两份副本要申请多少资源，再看谁决定能否提交、派到哪里、要不要继续增加副本。

~~~text
用户提交 Pod 或控制器创建 Pod
  → 准入检查默认值和租户预算（8、9）
  → 调度器选择一台满足条件的机器（3～7、11）
  → 节点执行容器并约束资源（1、2）
  → 指标变化后 HPA 改变期望副本数（10）→ 新 Pod 再走一遍
~~~

先学 1、3、6、8、11，做下方配额与调度失败对照。再回头学其余小节，最后做 HPA 实验。所有容量计算均为教学示例。Ubuntu Bash 中用 `k() { kubectl --context kind-infra-lab "$@"; }` 指定实验集群。

<a id="topic-1"></a>

### 1. Requests / Limits

`requests` 表示调度时要计入账的需求。`limits` 表示运行时限制。CPU 以核为单位，1000m 为一个 CPU，25m 等于 0.025 个 CPU 的计算时间。内存 1 GiB 等于 1024 MiB，清单写成 `1Gi`、`1024Mi`。不要把表示千分之一的 m 用在内存容量上。第一课两份副本合计请求 50m CPU、64Mi 内存，每份都有自己的 250m 和 96Mi 上限。

假设一个节点的可分配 CPU（Allocatable）为 4 核，已绑定的 Pod 共请求 3500m，还能按请求容纳 500m。即使实时只用了 300m，新申请 600m 的 Pod 也放不下。用 `k describe node NAME` 对照 Allocatable 和 Allocated resources 下的 Requests，`k top node NAME` 则展示采样用量，需已安装指标服务。

在常规逐容器配置下，长期并行的业务容器请求相加。若有按序退出的普通 init 容器，每种资源取长期合计与各普通 init 最大值中较大者，再考虑 Pod 额外开销。业务需要 500m、普通 init 需要 800m 时，按 800m 计算。持续运行的原生 Sidecar 需要算入它与其他容器重叠运行的阶段。

Linux 中 CPU 达上限通常表现为节流，可比较 `cpu.stat` 中节流次数与延迟变化。内存触及上限且无法回收时可能触发 OOM，结合 OOMKilled、节点压力和 cgroup 记录判断。推理服务要测稳定用量和模型加载峰值，防止平时正常、每次更新却都因峰值重启。

<a id="topic-2"></a>

### 2. QoS 服务质量等级

QoS 描述 Pod 的 CPU 和内存声明方式。先按每个容器各自设置资源、没有 Pod 级资源声明的常见配置理解。检查时要包括辅助和初始化容器，并以准入后的对象为准。

| 类别 | 判断条件 | 示例 |
| --- | --- | --- |
| Guaranteed | 所有容器的 CPU、内存都有正数请求和上限，各自两值相等 | 单容器 CPU 均 200m，内存均 128Mi |
| BestEffort | 所有容器都没有 CPU 和内存请求或上限 | 省略资源字段且无默认值注入 |
| Burstable | 其余情况 | 第一课的 CPU 请求 25m，上限 250m |

执行 `k get pod NAME -o jsonpath='{.status.qosClass}'` 核对。若和预期不同，查看完整 Pod YAML 中的实际资源、辅助容器与命名空间默认配置。仅看自己写的主容器可能漏掉自动注入的代理。

节点内存紧张时，kubelet 会考虑使用量是否超过请求、Pod 优先级以及超过请求的程度。QoS 只能辅助估计，不能直接推导确定的驱逐顺序。磁盘压力还要看临时存储等信号。区分三种情况，容器被内存限制杀死、节点主动驱逐整个 Pod、调度器为了新 Pod 发起抢占。分别看容器终止状态、Pod 原因和调度事件。[节点压力驱逐](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/)

<a id="topic-3"></a>

### 3. NodeSelector

把“这个程序必须运行在装有特定硬件的机器”写成节点条件。标签是附着在节点对象上的键值对。写在 Pod 的 `spec.nodeSelector`，如果对象是 Deployment，则在 `spec.template.spec.nodeSelector`。与 Service 选择 Pod 的 `spec.selector` 区分开。

假设节点 A 带 `pool=train`、`disk=ssd`，节点 B 只有 `pool=train`，节点 C 只有 `disk=ssd`。要求同时满足两个键时只有 A 符合。先执行 `k get nodes -L pool,disk` 看标签列，再用 `k get nodes -l 'pool=train,disk=ssd'` 直接筛选。你自己的节点没有这些示例标签时显示空集合是正常的。

标签只说明节点宣称具备某种属性。即使筛出一台 GPU 机器，也要在容器资源里申请对应设备，并检查剩余数量。若事件提示节点选择不匹配，对照大小写、拼写和实际取值，尤其要核对自动标注工具是否运行。生产的机型标签应由可信的资源池配置或硬件发现组件维护并及时刷新。标签漂移会让新增副本选错机器或一直等待。

<a id="topic-4"></a>

### 4. Node Affinity

节点亲和性可以表达“满足任一机型，优先选择本区域”。`requiredDuringSchedulingIgnoredDuringExecution` 是调度时必须达到的条件，`preferredDuringSchedulingIgnoredDuringExecution` 是加分偏好。后缀表示仅因节点标签在运行中变化，一般不会主动赶走已运行的 Pod。需要迁移时应设计独立维护流程。

读一个假设条件。第一组要求 `model In [A,B]` 且 `memory-gib Gt ["79"]`，第二组允许 `model In [C]`。数值比较的标签要能解析成整数。一个 `nodeSelectorTerm` 内表达式全部满足，多个 term 满足任一组即可。于是 A、64 不行，B、80 可以，C 不检查显存。如果 C 也必须达到 80，应在第二组重复显存要求，或将三个型号合成同一个 In 条件。若同时声明 nodeSelector，还要满足它。

偏好项的权重只影响相对评分，调度器还会综合其他打分插件。模型无法装入设备时，显存下限必须作为硬约束。仅希望就近读取缓存时，可设偏好并保留其他节点。评审时列一张机型、显存、区域和空闲卡数表，先算合格机器有几台，再比较偏好对成本和容灾的影响。

<a id="topic-5"></a>

### 5. Pod Affinity / Anti-Affinity

节点亲和看机器标签，Pod 亲和看其他 Pod 在哪里。假设每台机器读取远端权重很慢，希望推理副本靠近 `app=model-cache`。Pod 亲和用标签选缓存进程，再用 `topologyKey: kubernetes.io/hostname` 判断是否同一主机。若改为 `topology.kubernetes.io/zone`，同一可用区内不同机器也可匹配。核对选择的命名空间和每个节点是否真的有对应拓扑标签。

反亲和用于分散副本。两台节点、两个服务副本，要求同一主机不能有第二个匹配 Pod。稳定时一台一个。更新时若要求先创建第三份且旧副本不能减少，第三份没有合格节点。硬约束保护了故障隔离，却让发布停住。可评估增加可行节点、受控减少旧副本，或按业务风险采用软偏好。

若目标是整体尽量均衡，考虑 `topologySpreadConstraints`。两个可用区现有 2、1 份，`maxSkew: 1`、`whenUnsatisfiable: DoNotSchedule`，假定两区都合格，新增一份应去第二个区形成 2、2。放到第一区会形成 3、1，偏差达 2。设置 `minDomains` 后，合格域数量不足会改变最小值的计算，应重验单区故障下的恢复能力。[拓扑分布约束](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/)

<a id="topic-6"></a>

### 6. Taints / Tolerations

节点可以用污点表达“这里有特殊限制”。Pod 的容忍表示接受对应限制。假设一台机器有 `dedicated=gpu:NoSchedule`，另一台普通机器没有污点。普通任务无法通过前一台的污点检查。带对应容忍的任务可以通过，两台机器仍可能都是候选。要让推理任务只进 GPU 池，还要加节点选择条件和具体 GPU 资源请求。

| 污点效果 | 新任务没有匹配容忍时 | 已运行任务 |
| --- | --- | --- |
| NoSchedule | 常规调度不放入 | 不会仅因该效果被赶走 |
| PreferNoSchedule | 尽量避开 | 通常继续运行 |
| NoExecute | 不放入 | 可能被驱逐，匹配容忍可设置容忍秒数 |

`Equal` 比较键和值，`Exists` 可匹配指定键的不同值。存在多条污点时，逐条去掉已被容忍的项，再看剩余限制。用 `k describe node NAME` 的 Taints 对照 `k describe pod NAME` 的 Tolerations 和调度事件。节点失联或压力也可能带来系统管理的污点，应先查 Node Conditions。给专用池加污点前，逐项核对网络代理、GPU 设备插件、监控与存储组件还能否运行。

<a id="topic-7"></a>

### 7. PriorityClass 与抢占机制

PriorityClass 是集群级的优先级定义。Pod 填 `priorityClassName` 引用对应名称。优先级较高的待调度任务通常更早被尝试。当没有可用节点时，允许抢占的高优任务可能通过移除较低优先级 Pod 获得位置。设置 `preemptionPolicy: Never` 可以保留排队优先权，同时避免该任务主动抢占其他 Pod。

假设单个任务需要同机两张 GPU。节点 A 有一张空卡和一张低优训练占用的卡，节点 B 只有一张物理卡。即便清空 B 也放不下，A 才值得评估抢占。若 A 所在区域不能挂载所需卷，移除旧任务也无法满足。核对 `status.nominatedNodeName`，它表示提名候选节点，实际绑定仍以 `spec.nodeName` 为准。

上线前先算损失。低优任务上次保存进度已过去 20 分钟，若同时丢失 4 张卡上的计算，相当于约 1.33 GPU 小时重算，另有退出、恢复与重新下载开销。PodDisruptionBudget 在调度器抢占时只得到尽力保护。为多机训练还要评估是否全组能同时开始，见 [11 调度](./11_AI_Scheduling.md)。[抢占与 PDB 的边界](https://kubernetes.io/docs/concepts/scheduling-eviction/pod-priority-preemption/)

<a id="topic-8"></a>

### 8. ResourceQuota

ResourceQuota 管一个命名空间的累计预算。可以规定 CPU 请求总和、内存上限总和、对象数量或 `requests.nvidia.com/gpu` 等扩展资源。准入时检查这次新增请求是否超过允许总量。节点再空闲也无法替一个已经用光预算的空间多批一份请求。反过来，有配额也不保证集群里有足够硬件。

例如 `requests.cpu` 上限为 400m，已使用 250m。新容器明确请求 200m，总计 450m，预期创建失败。改成 100m，总计 350m，可以通过这项检查，但若无法匹配节点仍会 Pending，并可能持续占用这部分配额。执行 `k -n infra-s07 describe quota cpu-budget` 查看 Used 与 Hard。配额跟踪的是对象声明，不能直接当作 CPU 实际用量。

如果直接提交 Pod，通常会在 API 响应中看到 exceeded quota。提交 Deployment 时，Deployment 对象可能创建成功，后续 ReplicaSet 创建 Pod 才失败。执行 `k -n NS get rs`、`k -n NS describe rs NAME` 找 FailedCreate。发布容量要把新旧副本共存、辅助容器和注入的默认值都算进去。若一个租户可自己新建多个空间，还须控制空间创建权限和更上层总预算。

<a id="topic-9"></a>

### 9. LimitRange

如果新手忘填容器资源，平台可以用 LimitRange 给出命名空间内的默认值和单项范围。以 `type: Container` 为例，`defaultRequest` 补缺失的请求，`default` 补缺失的上限，`min`、`max` 限制允许范围，还可以限制上限与请求的最大比值。与上一节合起来，先理解一个容器到底申领了多少，再看整个团队是否超额。

假设默认 CPU 请求为 100m、上限为 500m。一个 Pod 有业务容器和一个持续运行的日志容器，二者都省略资源。若没有其他修改，两个容器合计请求 200m，三个副本合计 600m。命名空间只有 400m 预算时，不能同时放下三份。即使应用代码没改，调整默认值也可能让下次滚动发布卡住。

用 `k -n NS get limitrange -o yaml` 对照原始清单和 `k -n NS get pod NAME -o yaml`。直接对 Pod 做服务端试运行可以观察默认值，只对 Deployment 试运行看不到后续创建 Pod 时所有准入变化。已有 Pod 不会因默认值变化自动重写。避免在同一空间让多个对象提供互相冲突的默认值。[LimitRange 准入规则](https://kubernetes.io/docs/concepts/policy/limit-range/)

<a id="topic-10"></a>

### 10. HPA 自动扩缩容

HPA 是根据指标自动调整工作负载副本数的控制器。以 CPU 利用率为例，它读取目标 Pod 的 CPU 用量以及声明的 CPU 请求。单容器请求 100m，实际使用 90m，对应利用率 90%，即使上限是 300m 也不按上限计算。缺少相关请求或采样数据时，计算会受影响。

~~~text
基础建议 = 向上取整（当前副本数 × 当前指标值 ÷ 目标值）
4 个副本、当前 90%、目标 60% → 向上取整（4 × 90 ÷ 60）= 6
~~~

实际决策还会处理容忍区间、未就绪副本、缺失样本、最小最大副本数、扩缩速率和缩容稳定窗口。配置多项指标时通常取最大建议。若有指标获取失败而其余只建议缩容，控制器会保守跳过这次缩容。[HPA 计算过程](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)

先看 `k top pods` 是否有样本，再读 `k describe hpa NAME` 的 Conditions。ScalingActive 指标计算是否正常，ScalingLimited 是否受到边界限制。最后比较期望、已创建、已调度、已就绪四个数。HPA 可以要求 6 份，但不负责购买节点或准备模型。GPU 推理的 CPU 用量可能很低，评估每副本排队数、等待时间和生成吞吐，并给自定义指标定义采样窗口与缺失处理。冷启动用时 90 秒的服务不能只靠流量到达后再扩容。

<a id="topic-11"></a>

### 11. Scheduler 调度流程

调度器为尚未绑定的 Pod 寻找一个满足要求的节点。先用纸笔筛选。假设一个任务申请 1 CPU、2 GiB 内存和 1 张卡，要求池 train，没有专用污点容忍。所有数值都是扣除已承诺资源后的剩余量。

| 节点 | 池 | CPU / 内存 / 卡 | 额外限制 | 结果 |
| --- | --- | --- | --- | --- |
| A | train | 800m / 6Gi / 2 | 无 | CPU 不够 |
| B | train | 2 / 4Gi / 1 | dedicated=gpu:NoSchedule | 缺容忍 |
| C | serve | 4 / 8Gi / 1 | 无 | 池不符 |
| D | train | 2 / 3Gi / 1 | 无 | 在已列约束下可行 |

用这个例子理解调度框架。PreFilter 准备本轮需要的信息，Filter 排除不满足硬约束的节点，Score 对候选项打分。Reserve 允许插件记录暂时预留，Permit 可放行、等待或拒绝，之后进入绑定流程。若预留后失败，插件通过 Unreserve 撤销临时状态。没有合适候选时，可能尝试抢占或等待条件变化后重试。[调度框架扩展点](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/)

排查先确认 Pod 存在，再看 `spec.nodeName`。为空就查 FailedScheduling、调度器名称和门控条件。已绑定则转看 kubelet、卷、镜像和设备。记录提交到创建、创建到绑定、绑定到 Ready 三段耗时，避免把下载权重花的两分钟都归在调度器头上。

## 分层自测

1. **入门。** 上表去掉 D 后，给任务添加匹配 B 的容忍，其他条件不变，哪台能用？只有 B。A 仍缺 CPU，C 池不匹配。
2. **排障。** Deployment 已存在，却一个 Pod 也没有。查看 ReplicaSet 是否创建和 FailedCreate 事件，确认准入、默认值和累计预算。有 Pod 后再查节点匹配。
3. **设计。** 每个容器请求由 100m 改为 200m，实际用量保持 90m。相对利用率从 90% 降至 45%，HPA 建议可能下降，单节点能放的副本数也减少。调请求值时需要同时复核容量、扩容目标和尾延迟。

<a id="practice"></a>

## 实践与自测

两台节点分别剩余 600m CPU 和 700m CPU，内存均足够。一个请求 1 CPU 的 Pod 无法跨节点拼接容量。拆成两个独立的 500m 副本才可能放下，前提是业务允许拆分。

```bash
k() { kubectl --context kind-infra-lab "$@"; }
k describe nodes
k get events --field-selector reason=FailedScheduling
k get hpa
```

对照 Allocatable 和 Allocated resources 中的 Requests，解释为何实时 CPU 使用率低仍可能排队。

### 复现不可满足的节点选择

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k run schedule-check --image=lab-api:v1 --dry-run=client -o yaml > schedule-check.yaml
~~~

在生成清单的 spec 下添加缩进两格的 `nodeSelector: {training.example/pool: absent}`。执行第一条确认实验节点没有该标签，若有则另选一个不存在的值。后面创建两个 Pod 做对照，来自同一镜像。

~~~bash
k get nodes -l training.example/pool=absent
k create namespace infra-placement07
k -n infra-placement07 apply -f schedule-check.yaml
k -n infra-placement07 describe pod schedule-check
k -n infra-placement07 get pod schedule-check -o wide
k -n infra-placement07 run schedule-ok --image=lab-api:v1
k -n infra-placement07 wait --for=condition=Ready pod/schedule-ok --timeout=90s
k -n infra-placement07 get pods -o wide
k delete namespace infra-placement07
~~~

预期第一个 Pod 没有 nodeName 并报告匹配失败。第二个没有额外选择器，可以绑定。若没有事件，稍等一次调度尝试后重新查。删除空间前保存两份结果。

| 现象 | 区分方式 |
| --- | --- |
| 配额超额 | API 拒绝或控制器创建失败 |
| 资源不够 | Pod 存在但 FailedScheduling |
| CPU 被限流 | Pod 已运行，节流计数增加 |
| HPA 不扩 | 目标指标不可用，或者副本已到上界 |

- [ ] 用纸面节点表同时计算资源、标签与污点约束。
- [ ] 用事件定位一次主动制造的 Pending，说明修复改变了哪条约束。

## 实战 · 三种容量限制的分层取证

在 03 的临时集群执行。实验设置配额硬上限 400m，然后提交 500m 的 Pod，确认被拒绝。再提交低于配额但标签不匹配的 Pod，确认 API 接受、调度失败。

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-s07
k -n infra-s07 create quota cpu-budget --hard=requests.cpu=400m
k -n infra-s07 get resourcequota
~~~

将以下清单保存为 `quota-check.yaml`。

~~~yaml
apiVersion: v1
kind: Pod
metadata:
  name: quota-check
spec:
  containers:
    - name: api
      image: lab-api:v1
      imagePullPolicy: IfNotPresent
      resources:
        requests:
          cpu: 500m
          memory: 32Mi
        limits:
          cpu: 500m
          memory: 128Mi
~~~

~~~bash
k -n infra-s07 apply --dry-run=server -f quota-check.yaml
k -n infra-s07 get pods
~~~

预期拒绝并报告 exceeded quota。注意服务端 dry-run 无论通过还是拒绝都不会持久化对象，必须看响应里的拒绝原因。等配额的 Used 和 Hard 统计就绪后再测。把 Pod 名改为 placement-check、CPU request 改为 100m，在 spec 下加入前节的不存在标签选择器，保存为 `placement-check.yaml` 后再 apply。

~~~bash
k -n infra-s07 apply -f placement-check.yaml
k -n infra-s07 describe pod placement-check
k -n infra-s07 get pod placement-check -o jsonpath='{.spec.nodeName}'
k -n infra-s07 describe quota cpu-budget
~~~

预期 Pod 存在但无 nodeName。先比较事件，按实验名字清理此 Pod。创建一个相同资源但去掉选择器的新 Pod，验证能绑定并 Ready。若想看到运行时 CPU 节流，使用 02 的同类限额实验，并在能访问 cgroup v2 计数时比较一段 CPU 忙循环前后的 nr_throttled。完成后删除临时命名空间。

### 预算练习 · HPA 与 GPU 池的容量上限

- 在线模型 4 个副本，目标排队长度 8、当前平均每副本 16。比例建议为 8 个副本。
- 集群节点共可提供 6 张符合标签和机型的 GPU，每个副本申请一张。若节点池无法再长，2 个副本可能 Pending。
- 服务冷启动 90 秒，扩容期间比较排队时间与拒绝率。业务若要求 P95 队列等待 5 秒，需要提前扩容、接纳控制或减小初始化延迟。

实际 HPA 建议还受容忍、缺失指标、最小/最大副本数、多指标和行为策略限制。将平台估算输出分成数据面建议、已创建副本、已调度副本、已 Ready 副本，并用监控定位差值。

### 配置 HPA 并读扩容条件

需要能提供 CPU 指标的测试集群。用 `kubectl top pods` 验证指标 API；没有它时，本实验可以对比 HPA 状态变化，但无法验证基于 CPU 利用率的扩容。目标是 04 部署的 default 命名空间 lab-api，为其容器设置实际的 CPU request，然后保存以下配置。

~~~yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: lab-api
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: lab-api
  minReplicas: 2
  maxReplicas: 6
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 60
  behavior:
    scaleDown:
      stabilizationWindowSeconds: 180
~~~

实验前保存实际副本数和 requests。将 YAML 应用到测试命名空间，用 `kubectl get hpa -w`、`kubectl describe hpa lab-api`、`kubectl top pods` 分别观察期望副本、条件和采样。保持稳定测试请求一段时间，观察平均利用率超过阈值时如何更新期望。静态示例 API 负载很轻，可使用受控的合成 CPU 应用替换目标以验证扩容。测试后移除本节创建的 HPA，按实验前副本数恢复。若由 GitOps 管理 Deployment，确认 replicas 字段控制权，防止同步与 HPA 争用。

## 面试与生产评审

| 问题 | 证据链 |
| --- | --- |
| 资源监控显示 CPU 只使用 30%，为什么仍 Pending | 列出各节点 Allocatable、Requests 与硬约束，解释可承诺量和实时使用量，随后评估调整 requests、拆副本或扩池 |
| 配额调大了仍然不能创建 GPU 任务 | 查应用提交响应、设备资源名和租户配额，再看节点资源、标签、卷和队列。确认扩的是正确层级 |
| 扩容产生 50 个 Pending，应用 P95 反而升高 | 从输入负载、HPA、调度、设备容量、镜像/权重并发下载和冷启动逐段查证，量化每一段耗时 |
| 如何证明调度方案能应对节点故障 | 建立优先级和故障域，验证抢占成本，统计排队分位、碎片率、成功率、GPU 小时和热备费用 |

- [ ] 必须独立解释 API 配额拒绝、未绑定 Pending、已绑定未就绪和运行时节流。
- [ ] 能根据节点、卷、设备与策略构造可行节点集合，并用实验或调度事件验证。

<a id="review"></a>

## 资深实战 · 测出 HPA 建议、副本容量和就绪时间

本实验用合成 CPU 服务演练 15 与 16 章之前的容量分析。使用 03 的 kind 及已导入节点的 `lab-api:v1`。测试前确认 metrics API 可用。若集群没有指标 API，可完成到 Pod 调度阶段并用下方算例验证容量决策。CPU 合成负载适合验证 HPA 控制链路，GPU 推理容量需在 14、16 的负载下复测。实验最多申请六个副本，每副本 CPU 限额 300m。

将以下内容另存为 `hpa-workload.yaml`。

~~~yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: cpu-lab
spec:
  replicas: 2
  selector:
    matchLabels:
      app: cpu-lab
  template:
    metadata:
      labels:
        app: cpu-lab
    spec:
      automountServiceAccountToken: false
      containers:
        - name: cpu-api
          image: lab-api:v1
          imagePullPolicy: Never
          command:
            - python
            - -u
            - -c
            - |
              from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
              from time import thread_time

              class Api(BaseHTTPRequestHandler):
                  def do_GET(self):
                      if self.path == "/work":
                          until = thread_time() + 0.06
                          while thread_time() < until:
                              pass
                      self.send_response(200)
                      self.end_headers()
                      self.wfile.write(b"ok\n")

              ThreadingHTTPServer(("0.0.0.0", 8000), Api).serve_forever()
          readinessProbe:
            httpGet:
              path: /health
              port: 8000
          resources:
            requests:
              cpu: 100m
              memory: 32Mi
            limits:
              cpu: 300m
              memory: 128Mi
---
apiVersion: v1
kind: Service
metadata:
  name: cpu-lab
spec:
  selector:
    app: cpu-lab
  ports:
    - port: 80
      targetPort: 8000
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: cpu-lab
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: cpu-lab
  minReplicas: 2
  maxReplicas: 6
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 60
  behavior:
    scaleDown:
      stabilizationWindowSeconds: 60
~~~

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k get apiservice v1beta1.metrics.k8s.io
k create namespace infra-load07
kn() { k -n infra-load07 "$@"; }
kn apply -f hpa-workload.yaml
kn rollout status deployment/cpu-lab --timeout=90s
kn top pods
kn get hpa cpu-lab
kn run load-client --image=lab-api:v1 --image-pull-policy=Never --restart=Never \
  --command -- python -c 'import time; time.sleep(900)'
kn wait --for=condition=Ready pod/load-client --timeout=60s
~~~

在其他终端先定义 `kn() { kubectl --context kind-infra-lab -n infra-load07 "$@"; }`，再分别记录 `kn get hpa cpu-lab -w` 与 `kn get pods -l app=cpu-lab -w -o wide`。将以下内容保存为 `load_cpu.py`。四个客户端持续发出新请求约两分钟，每次请求的网络操作超时设为 3 秒。

~~~python
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen


end = monotonic() + 120


def send_requests():
    ok = failed = 0
    while monotonic() < end:
        try:
            with urlopen("http://cpu-lab/work", timeout=3) as response:
                response.read()
            ok += 1
        except (URLError, OSError):
            failed += 1
            sleep(0.2)
    return ok, failed


with ThreadPoolExecutor(max_workers=4) as workers:
    results = list(workers.map(lambda index: send_requests(), range(4)))
print(f"success={sum(ok for ok, failed in results)} errors={sum(failed for ok, failed in results)}")
~~~

用 `kn exec -i load-client -- python - < load_cpu.py` 开始。若 CPU 样本持续超出目标，常见现象为期望副本增加。若副本无变化，从 HPA Conditions、metrics API、Pod requests、采样窗口、请求是否持续，以及 FailedScheduling 事件分别排查。压测停止后观察稳定窗口，再用 `kn describe hpa cpu-lab` 保存最后条件。清理使用 `k delete namespace infra-load07`。

### 记录四段时间并评审策略

| 时间点 | 主要证据 | 代表的问题 |
| --- | --- | --- |
| 负载增加 | 吞吐、近端错误，开始时间 | 当前实例是否已达到瓶颈 |
| 期望副本上升 | HPA current/desired 与 Conditions | 观测与策略何时生效 |
| 副本绑定 | Pod nodeName，调度和事件 | 节点剩余容量、标签、配额与卷是否允许 |
| 副本接流量 | Ready，端点，分实例请求 | 还需要多少启动时间，流量是否真正分担 |

例如两个副本各请求 100m，当前平均用量 150m，目标 60%，粗略建议 `ceil(2 × 150% / 60%) = 5` 个。实际建议还受缺失样本、稳定窗口和行为限制。若放进一个只有四张适配卡的 GPU 池，即使建议 5 副本也只能先启动四个。将生产变更与回退绑定到两类证据：高负载时恢复排队和业务错误率，回落时不因过快缩容导致新一轮冷启动。比较请求率、P95 排队与 Ready 副本数，避免单独拿 HPA desiredReplicas 当成容量达标。

## 官方参考

- [HPA 端到端演练](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/)
- [资源指标管道](https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/)

- [资源管理](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/)
- [Pod 分配到节点](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/)
- [HPA 算法](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
