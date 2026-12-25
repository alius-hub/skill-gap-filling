# 04 K8s 工作负载

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./03_K8s_Cluster.md) · [下一章](./05_K8s_Networking.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 12 个知识点</summary>

- [1. YAML 配置文件编写](#topic-1)
- [2. Pod 生命周期](#topic-2)
- [3. Deployment](#topic-3)
- [4. ReplicaSet](#topic-4)
- [5. StatefulSet](#topic-5)
- [6. DaemonSet](#topic-6)
- [7. Job / CronJob](#topic-7)
- [8. Init Container](#topic-8)
- [9. Sidecar](#topic-9)
- [10. ConfigMap / Secret](#topic-10)
- [11. 健康检查与就绪检查](#topic-11)
- [12. 滚动更新与版本回滚](#topic-12)

</details>

**读懂“副本”再选控制器。** 一个预测进程可以独立回答请求，部署两份就有两个可供选择的实例。若把一个每晚结算费用的脚本也同时启动两份，可能重复记账。先区分“应该一直运行”“每台机器运行一份”和“完成一次就结束”，再选择下方的控制器。控制器是持续观察目标并采取修正动作的程序。

**学习目标** 从应用生命周期选择控制器，能定位发布停滞、探针失败、环境配置和批任务重试。

## 核心知识

**第 6 周的起点。** 打开 [第一课部署清单](./starter/k8s.yaml)，找出服务名 `batch-demo`、镜像版本 `v1` 和进程端口 `8000`。工作负载就是你要交给集群执行的程序及其运行要求。先问程序应何时结束，再决定谁来管理它。

| 你希望集群保证什么 | 优先看哪几节 | 交付证据 |
| --- | --- | --- |
| 一直有两个可用的预测实例 | 1～4、11～12 | 从声明找到两个 Pod，删掉一个后证明替代者能接单 |
| 节点代理、固定身份、定时训练 | 5～7 | 解释增加一台机器时哪些程序会自动增加副本 |
| 预取权重、上传日志、轮换配置 | 8～10 | 画出进程启动和退出顺序，标出失败时谁重试 |

先阅读示例，无需提前创建资源。后面的实验使用 Ubuntu Bash 和 03 的 `kind-infra-lab`。正文中的 `POD`、`NAME` 等大写占位词要换成实际名称。先在当前终端执行 `k() { kubectl --context kind-infra-lab "$@"; }`，之后 `k` 就会调用这个实验集群。第一课资源在 `batch-study`，静态服务 `lab-api` 在 `default`，两者的接口不同。

<a id="topic-1"></a>

### 1. YAML 配置文件编写

在终端输入一条启动命令，只执行一次。把目标写在 YAML 里，就能和同事审查差异、重复部署、查出上次改动。先学会读三种结构。`key: value` 是键值对，下一行多缩进的内容属于上一级，`-` 表示列表中的一项。用空格缩进。下图是字段关系，完整清单见 [k8s.yaml](./starter/k8s.yaml)。

~~~text
apiVersion: apps/v1                       使用哪个 API 组和版本
kind: Deployment                          创建什么对象
metadata.name: batch-demo                 在这个命名空间里叫什么
spec.replicas: 2                          希望有几个副本
spec.selector.matchLabels.app: batch-demo 哪些 Pod 归这套控制器选择
spec.template.metadata.labels.app         从模板创建的新 Pod 带什么标签
spec.template.spec.containers[0].image    第一个容器运行哪个镜像
~~~

两个 `spec` 分别规定 Deployment 如何管理副本、每个 Pod 内如何运行容器。写进顶层 `metadata.labels` 的标签不会自动复制到 Pod。`annotations` 保存工具配置等附加信息，不能替代选择器需要的标签。`---` 分隔多个对象，各自可能成功或失败。`replicas: 2` 是整数，环境变量 `value: "2"` 是字符串，长得像数字的值也要按字段类型写。

在 starter 目录执行 `kubectl kustomize .` 看最终清单。已有实验集群时用 `k explain deployment.spec.template.spec.containers` 查字段。在已建好的 `batch-study` 中用 `k -n batch-study apply --dry-run=server -k .` 检查准入与字段。若把模板标签改成 `app: other` 却保留旧选择器，服务端应拒绝；若只改 Service 选择器则可能通过，应用后却找不到后端。发布验收要再看端点与实际请求。

<a id="topic-2"></a>

### 2. Pod 生命周期

Pod 把一个或多个需要共同调度的容器放在同一台机器上。启动时它先获得名字和唯一编号 UID，随后等待绑定节点、挂载卷、准备网络、拉取镜像和启动进程。`status.phase` 是整个 Pod 的概况，`kubectl get pods` 的 STATUS 列还会显示更细的原因。读故障时分开看这几层。

| 看到的状态 | 先推断什么 | 下一条证据 |
| --- | --- | --- |
| Pending，NODE 为空 | 尚未绑定 | `k describe pod POD` 最下方的调度事件 |
| Pending，已有节点 | 已选好机器，容器尚未全部建好 | 挂载、网络、拉镜像事件和 init 状态 |
| Running，READY 为 0/1 | 进程已启动或正在重启，还不能确认可用 | Ready 条件、探针结果与端口 |
| Succeeded 或 Failed | Pod 已到终态，分别表示所有容器成功退出或有失败终止 | 退出码及上层 Job 是否会重试 |
| Unknown | 控制面无法可靠获取状态 | 节点心跳与连通性，核实旧进程是否仍在写数据 |

`CrashLoopBackOff` 表示容器在反复退出后等待下一次重试。先用 `k logs POD --previous` 看上一次容器日志，再看 `status.containerStatuses[].lastState.terminated` 的原因和退出码。UID 没变、重启计数增加，说明同一个 Pod 里容器重启。换了 UID 就要追踪谁创建了新 Pod。节点失联时，删掉 API 对象并不能证明原进程已经停写。

<a id="topic-3"></a>

### 3. Deployment

如果任意一份副本都能回答 `batch=5`，丢掉一份后重新创建即可，适合 Deployment。它保存要运行的 Pod 模板和期望数量，控制器不断比较新旧副本，决定创建或缩减哪个版本。每份推理实例都应能取得同一模型和配置。若会话只保存在进程内，客户端还要有恢复策略，否则副本数补齐后用户仍可能丢上下文。

试着预判三次修改。把 `replicas` 从 2 改成 3，现有版本增加一份。只改 Deployment 顶层备注，不改变新 Pod。改 `spec.template.spec.containers[0].image` 或模板内注解，则触发一次新发布。模板选择器要保持稳定，避免两个控制器争用同一批 Pod。

看 `k get deployment lab-api`，假定输出为 READY 2/2、UP-TO-DATE 1、AVAILABLE 2。旧实例仍可能贡献两个可用副本，新镜像只创建了一份且尚未就绪。再查 ReplicaSet 和各 Pod 的镜像。`minReadySeconds` 规定持续就绪多久才计入可用，`progressDeadlineSeconds` 规定多久无进展后报告失败，报告超时不会自动替你恢复旧版本。[Deployment 控制器行为](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)

<a id="topic-4"></a>

### 4. ReplicaSet

ReplicaSet 负责维持某一份模板所需的副本数。假设 A 版本有两个 Pod，B 版本正在发布。Deployment 可以让 A 的副本集先保留两份，让 B 的副本集先创建一份。每个副本集只维护自己的数量。系统通常用 `pod-template-hash` 标签区分不同模板。一个 Service 则可以按共同的 `app` 标签同时选择健康的新旧实例。

在下方 lab-api 实验中，分别执行以下只读命令。对着输出从右往左画出 Pod → ReplicaSet → Deployment 的管理关系。

~~~bash
k -n default get pods -l app=lab-api -o custom-columns='POD:.metadata.name,OWNER:.metadata.ownerReferences[0].name,UID:.metadata.uid'
k -n default get rs -l app=lab-api -o custom-columns='RS:.metadata.name,OWNER:.metadata.ownerReferences[0].name,DESIRED:.spec.replicas,IMAGE:.spec.template.spec.containers[0].image'
~~~

删除一份受管 Pod 后，对比旧 UID 和新 UID。副本数自动恢复，但调度节点与 IP 可能变化。直接手改副本集数量可能被上层控制器改回。旧副本集缩到零仍可保留模板历史。若 `revisionHistoryLimit` 已让旧记录被清理，回滚要从版本库取回确定的模板和镜像摘要，不能依赖任意久远的历史。

<a id="topic-5"></a>

### 5. StatefulSet

有些应用需要记住“我是第几个成员、上次写的是哪块盘”。假设一个分片服务有 `shard-0` 和 `shard-1` 两个成员，各自负责一半数据。StatefulSet 提供稳定序号。配套的无头 Service 使用 `clusterIP: None`，让客户端按成员名解析地址。假定服务名为 `shards`，同一命名空间可通过 `shard-1.shards` 寻找第二个就绪成员。重建后成员名相同，Pod UID 和 IP 可以改变。

在卷模板 `volumeClaimTemplates` 中把申请命名为 `data`，通常可看到 `data-shard-0`、`data-shard-1` 两份独立的持久卷申请（PVC）。先用 `k get pods,pvc` 对序号，再查每个 PVC 绑定的卷。若第二个成员一直没出现，先看第一个的就绪条件。默认 OrderedReady 依序创建，前一个未就绪会阻塞后续创建。并行启动前要确认应用能自行处理乱序加入。

稳定身份只保证能找回成员和已有卷。分片复制、选主、数据一致性和备份仍由应用或存储方案保障。缩容前先迁移数据，再核对 StatefulSet 的 PVC 保留策略与底层 PV 回收策略。不要为修复一个挂载问题随意删卷。[StatefulSet 顺序与身份](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/)

<a id="topic-6"></a>

### 6. DaemonSet

假设日志采集器只会读本机文件，三个采集副本全被调度到第一台机器上，另外两台的日志就没人收。DaemonSet 把目标定义为“每个符合条件的节点一份”。节点加入、移除或标签改变时，控制器会重新确定应该覆盖的节点。典型用途还有网络代理、节点监控和向 kubelet 报告 GPU 的设备插件。

在 kind 中执行 `k -n kube-system get daemonsets -o wide`，找一个实际存在的名称，再用 `k -n kube-system describe daemonset NAME` 看选择条件和事件。将 DESIRED 与符合条件的节点数对照。若期望 3、当前 3、就绪 2，查哪台机器上的代理起不来。若新增机器后期望仍是 3，优先查节点标签、亲和性和未容忍的污点。UPDATED 只反映模板更新情况。

给 GPU 节点加专用污点时，先确认设备、网络、监控代理都能进入。否则新节点可能一张卡也不上报。节点代理可能读取主机路径，限制挂载目录、写权限与部署范围。升级时先留一个小节点池验证每台机器的采集与上报，再扩大发布，单看集群总日志量容易漏掉局部空白。

<a id="topic-7"></a>

### 7. Job / CronJob

服务进程退出后通常要重新拉起。训练脚本顺利写完权重后退出，工作就结束了。Job 追踪成功完成次数。`completions: 6`、`parallelism: 2` 表示目标是 6 次成功，通常最多并行安排 2 份。无失败且每份耗时一分钟时，理想情况下约三分钟完成，实际还要加排队、启动与重试。若六份分别对应六个分片，用 Indexed Job 的索引或可靠任务队列分工，普通成功计数不会自动切分数据。

`restartPolicy: Never` 表示失败容器不在原 Pod 内重启，Job 仍可能创建新 Pod。`backoffLimit` 约束重试，`activeDeadlineSeconds` 限制整体运行时长。即使只要一次成功，同一程序也可能运行两次。用逻辑任务 ID 与尝试 ID 分目录写入，校验后只允许一次提交成功版本，避免重复发布。[Job 的重试语义](https://kubernetes.io/docs/concepts/workloads/controllers/job/)

CronJob 按计划创建 Job。`"*/10 * * * *"` 表示每十分钟一次，若一轮用时 15 分钟，Allow 允许重叠，Forbid 遇到前一轮仍在运行时跳过该次调度，Replace 则替换旧任务。该策略只约束同一 CronJob。明确 `timeZone` 与迟到多久仍可补跑的 `startingDeadlineSeconds`，按计划时间去重。对账任务尤其要检测漏跑。[定时任务规则](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)

<a id="topic-8"></a>

### 8. Init Container

假设预测程序一启动就读取 `/models/v3/weights`，而权重在远程仓库。普通初始化容器可以先准备好文件。它们按清单顺序运行，每个都成功退出后才执行下一个，最后才启动业务容器。这让下载逻辑和推理程序可以使用不同镜像与权限。

画出一次启动顺序。创建一个 Pod 内共享的 `emptyDir` 卷，下载容器挂成可写目录，把数据先写进临时路径。校验容器比对文件大小、版本和摘要，通过后在同一文件系统内切换到最终路径。推理容器只读挂载同一卷。两个容器内部都叫 `/models` 并不能保证共享数据，还要确认 `volumeMounts[].name` 引用了同一个卷。

看到 `Init:0/2`，先用 `k describe pod POD` 看第一个初始化容器的状态，`k logs POD -c fetch` 只适用于该容器名为 fetch。没有下载日志时先查拉镜像和卷挂载。初始化会重试，脚本应能识别半成品并安全重跑。若 8 个副本同时下载 10 GiB，共需读取约 80 GiB，预留并发限制与版本缓存。后续用 [06 存储](./06_K8s_Storage.md) 选择持久化方式。

<a id="topic-9"></a>

### 9. Sidecar

当辅助工作贯穿业务整个生命周期，例如持续把训练日志上传到远端，可以让辅助容器与训练容器住在同一个 Pod。两者能通过 `127.0.0.1` 通信，也可挂载同一个目录。它们各自拥有镜像、进程和容器文件层。注意两个进程不能在同一地址上独占同一端口。

先比较两种写法。普通辅助容器与主程序一起列在 `containers` 下。如果训练已经退出，日志上传器却永远循环，Job 可能一直无法完成。支持原生 Sidecar 的集群可把上传器写进 `initContainers`，并在该容器上设置 `restartPolicy: Always`。它达到已启动状态后，后续初始化或主进程就能继续，正常情况下不会阻碍 Job 完成。使用前通过 `k explain pod.spec.initContainers.restartPolicy` 和服务端校验确认支持。[原生 Sidecar 生命周期](https://kubernetes.io/docs/concepts/workloads/pods/sidecar-containers/)

故障练习中同时对照每个容器的退出时间和最后上传的记录编号。正常终止时原生辅助容器在主进程结束后按声明逆序停止，剩余宽限时间可能不足。重要产物应由业务明确确认写入。算资源时把持续运行的辅助进程也算进去，尤其要实测日志压缩高峰对推理延迟的影响。

<a id="topic-10"></a>

### 10. ConfigMap / Secret

把日志级别或模型版本写进 ConfigMap，可让同一镜像在测试与生产读取不同参数。访问模型仓库的凭据放在受控 Secret 中。Secret 的 `data` 常用 Base64 表示二进制内容，任何有读取权限的人都能还原。要限制 API 读取、创建可挂载这些凭据的 Pod 的权限，并按组织要求启用存储加密和审计。

在纸上把配置 `MODEL_VERSION=v1` 改成 v2，预测几种结果。

| 读取方式 | 运行中的程序会看到什么 | 如何确认 |
| --- | --- | --- |
| 环境变量 | 原进程继续使用启动时的值 | 受控重建后查看程序报告的非敏感版本 |
| 普通配置卷 | 文件通常在同步后改变，程序可能仍缓存旧值 | 对比文件版本与应用重载日志 |
| `subPath` 单文件挂载 | 不会自动收到此类配置卷更新 | 重建 Pod 或改用完整目录挂载 |

[ConfigMap 更新规则](https://kubernetes.io/docs/concepts/configuration/configmap/)解释了为何只改配置不一定触发业务变化。可创建 `model-config-v2` 并修改 Pod 模板引用，保留 v1 到回退期结束。轮换密码要先验证新凭据可建立连接，再撤销旧凭据。排查只保存密钥名称、版本和成功状态，不导出实际值。

<a id="topic-11"></a>

### 11. 健康检查与就绪检查

探针是 kubelet 定期对容器执行的小检查。第一课的 `/health` 只返回固定状态，适合教学。真实部署先把模型加载、预热、对外接单三个时刻分开，再为它们定义检查。

| 探针 | 回答的问题 | 达到连续失败阈值后 |
| --- | --- | --- |
| startupProbe | 这次启动是否完成？ | 终止该容器，按重启策略处理。首次成功前暂不运行另外两种探针 |
| readinessProbe | 此刻能承担新请求吗？ | Pod 变为未就绪，常规 Service 流量随端点更新移出，进程继续运行 |
| livenessProbe | 进程是否已卡死且值得重启？ | 终止该容器，按重启策略处理 |

假设模型正常冷启动最慢约 85 秒，startup 每 5 秒检查一次，连续 24 次失败才处理，近似预算 120 秒。实际还要验证单次超时、首次检查时间和调度延迟。模型未就绪时可返回 503，准备好后返回 200。健康接口应足够轻量，避免每次检查都启动一次昂贵推理。

将下方探针路径改成 `/missing`。若仅 readiness 错误，应看到 HTTP 404、就绪为假、重启次数不涨。若是 startup 错误，持续失败会观察到重启。外部仓库短暂不可达时，已加载模型仍能工作的副本应继续服务，避免把依赖抖动变成全体重启。

<a id="topic-12"></a>

### 12. 滚动更新与版本回滚

滚动更新让新旧副本交替接替。`maxSurge` 规定目标数量之外允许额外创建多少副本，`maxUnavailable` 限制发布时允许损失的可用数。假设目标 4，二者均为 25%，通常可以扩至 5、至少维持 3 份可用。改成目标 3，额外数量向上取整为 1，不可用数向下取整为 0。终止中的实例仍可能占卡，峰值资源消耗会超过单按目标加额外数的估计。

若资源池正好只够 4 个单卡实例，策略 1、0 会让新 Pod 等待第五张卡。要么增加临时余量，要么验证现有流量可由 3 份承接后改为 0、1。需要按流量比例观察新版本时评估金丝雀发布。需要保留一整套旧环境快速切回时评估蓝绿发布，并核算双份资源、模型缓存与数据兼容成本。

先用 `k rollout history deployment/lab-api` 找到已知健康的版本，`k rollout status deployment/lab-api --timeout=90s` 观察进展。在独立实验环境确认上一个版本可用后再执行 `rollout undo`。回滚恢复 Pod 模板，外部模型、数据库变更和可变配置需单独处理。复测已知输入的输出、错误率和在途流式连接，使用 Git 管理部署时同步撤销错误提交。

## 读完先合上正文做三题

1. **入门。** 同时运行两个预测实例、每晚做一次评估、每台机器采集日志分别选什么？依次选择 Deployment、CronJob 和 DaemonSet。关键是持续副本数、完成次数和节点覆盖这三个不同目标。
2. **排障。** 两个旧副本正常，新副本 Running 却一直 0/1，重启为零。先比较新旧探针路径与端口，再看模型是否完成加载。若是 404，查路由。若是连接拒绝，核对监听地址和启动时序。
3. **设计。** 如果健康接口返回 200，但预测一直输出旧值怎么办？追踪镜像摘要、配置引用、实际权重版本和流量命中的 Pod。用固定样例对每个副本各测一次，再通过 Service 复测。模板发布、模型加载和真实业务正确性需要分别证明。

<a id="practice"></a>

## 实践与自测

沿用 03 已加载的镜像，在新的练习目录执行。前两段只操作实验集群的 default 空间，后续补充实战会重新定义函数并切换到专用空间。先确认 default 里没有同名业务对象。

```bash
k() { kubectl --context kind-infra-lab -n default "$@"; }
k create deployment lab-api --image=lab-api:v1 --replicas=2 --dry-run=client -o yaml > api.yaml
k apply -f api.yaml
k rollout status deployment/lab-api --timeout=90s
k get deploy,rs,pod -o wide
k describe deployment lab-api
```

检查 READY 是否为 2/2。在 api.yaml 的 containers 第一项下加入 readinessProbe，httpGet 路径设为 /missing、端口 8000。重新 apply 后观察新副本无法就绪，再改为 /health。比较 rollout history 与各版本副本数。

### 观察探针与批任务

将下列片段加入 04 原实验 YAML 的首个容器字段下，先使用 /missing，再改成 /health。

~~~yaml
readinessProbe:
  httpGet:
    path: /health
    port: 8000
  periodSeconds: 3
~~~

应用后看 `kubectl describe pod POD` 中的 Unhealthy 事件，并对照就绪和重启次数。错误的 readiness 通常只改变就绪，容器仍可持续运行。

~~~bash
k() { kubectl --context kind-infra-lab -n default "$@"; }
k create job count-demo --image=lab-api:v1 -- python -c 'print(sum(range(5)))'
k wait --for=condition=complete job/count-demo --timeout=60s
k logs job/count-demo
~~~

输出预期为 10。另建任务将名称改为 `count-fail`，Python 改为 `raise SystemExit(2)`，检查退出码、重试与失败条件。记录后用 `k delete job count-demo count-fail --ignore-not-found` 清理练习任务。确认 lab-api 的探针已恢复为 `/health`，保留 Deployment 给 05 使用。后续操作前恢复 `k() { kubectl --context kind-infra-lab "$@"; }`。

| 症状 | 证据 |
| --- | --- |
| 更新一直不完成 | Deployment 条件、ReplicaSet 事件、readiness |
| 反复重启 | lastState、上次日志、liveness 事件 |
| 配置未生效 | 变量或卷实际值、容器创建时间、应用重载日志 |

- [ ] 能用同一个镜像演示 Deployment 和 Job。
- [ ] 能解释只取消就绪和触发重启的区别，并保留修复后的证据。

## 补充实战 · 发布停在不就绪实例

沿用 03 加载的 lab-api:v1。把下面清单保存为 `rollout-lab.yaml`。使用专用命名空间，与 05 需要的 default/lab-api 独立。

~~~yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: rollout-lab
  labels:
    app: rollout-lab
spec:
  replicas: 2
  minReadySeconds: 3
  progressDeadlineSeconds: 45
  strategy:
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      app: rollout-lab
  template:
    metadata:
      labels:
        app: rollout-lab
    spec:
      automountServiceAccountToken: false
      containers:
        - name: api
          image: lab-api:v1
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: 8000
          startupProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 2
            failureThreshold: 15
          readinessProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 3
          resources:
            requests:
              cpu: 50m
              memory: 32Mi
            limits:
              memory: 128Mi
~~~

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-s04
k -n infra-s04 apply --dry-run=server -f rollout-lab.yaml
k -n infra-s04 apply -f rollout-lab.yaml
k -n infra-s04 rollout status deployment/rollout-lab --timeout=90s
k -n infra-s04 patch deployment rollout-lab --type=json \
  -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/missing"}]'
k -n infra-s04 get deploy,rs,pod -l app=rollout-lab
k -n infra-s04 rollout status deployment/rollout-lab --timeout=60s
k -n infra-s04 get events --sort-by=.metadata.creationTimestamp
~~~

预期新 Pod 运行但不就绪，事件包含 HTTP 404，旧 Pod 继续就绪，rollout 状态超时或报告超过进展期限。分别读 `readyReplicas`、`updatedReplicas`、各 Pod 的 `restartCount`。同一练习可把故障路径放在 startupProbe，再对照重启与事件。只测试一个改动，切换试验前先恢复。

~~~bash
k -n infra-s04 rollout undo deployment/rollout-lab
k -n infra-s04 rollout status deployment/rollout-lab --timeout=90s
k -n infra-s04 rollout history deployment/rollout-lab
k -n infra-s04 delete deployment rollout-lab
k delete namespace infra-s04
~~~

回滚将 Pod 模板恢复，上面的独立清单仍为正常版。GitOps 发布中还需更新 Git 的期望版本。使用 Service 加千次请求的可用率与错误率来验收实际发布，单看部署条件无法测到连接断开或取消中的请求。

## 生产取舍与面试

| 场景 | 资深工程师应给出的回答 |
| --- | --- |
| Pod 全 Ready，首次模型请求仍慢 | 校验 readiness 语义，记录权重加载、初始化、GPU 编译和首请求分段。按推理路径预热，增加新的 Ready 门槛，同时设置启动时间预算 |
| 支持流式生成的 Pod 在滚动时出现一批中断 | 验证终止信号、协调退出前摘流、协议长连接与终止宽限。核对 LB 数据面传播时间，记录取消率、持续连接数和剩余请求 |
| 训练任务一次失败产生两个候选模型 | 区分逻辑 run 和 attempt，以版本化路径加清单提交，只有验证后的版本可进入部署。测试重复执行与恢复顺序 |
| 新版资源申请更高导致滚动卡住 | 计算允许同时存在的最大副本数和各池资源，先查 FailedScheduling，再按 SLA 比较降低并发、扩池、金丝雀或允许减少副本 |

- [ ] 交付一份可直接应用的 Deployment、一次错误探针事件、一次回滚和实际健康检查证据。
- [ ] 给新入职工程师解释 Pod、Deployment、StatefulSet、DaemonSet、Job 的适用边界。
- [ ] 能把服务连接中断问题追到流量、信号、宽限期和底层进程。

<a id="review"></a>

## 资深实战 · 流量摘除期间保留在途推理请求

用 02 的 `lab-pid1:v1`，观察两个独立阶段。EndpointSlice 与服务数据面变化影响新连接，SIGTERM 与宽限时间影响已接收请求。前提是 03 的 kind 实验集群可用，并用 `kind load docker-image lab-pid1:v1 --name infra-lab` 把 02 镜像导入节点。使用专用命名空间和会在约 5 秒后返回的 /work 模拟请求。

保存为 `drain-rollout.yaml`。

~~~yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: drain-api
spec:
  replicas: 2
  strategy:
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      app: drain-api
  template:
    metadata:
      labels:
        app: drain-api
    spec:
      automountServiceAccountToken: false
      terminationGracePeriodSeconds: 20
      containers:
        - name: app
          image: lab-pid1:v1
          imagePullPolicy: Never
          ports:
            - name: http
              containerPort: 8000
          readinessProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 1
            failureThreshold: 1
          lifecycle:
            preStop:
              exec:
                command:
                  - python
                  - -c
                  - "from pathlib import Path; import time; Path('/tmp/infra-draining').touch(); time.sleep(2)"
          resources:
            requests:
              cpu: 50m
              memory: 32Mi
            limits:
              memory: 128Mi
---
apiVersion: v1
kind: Service
metadata:
  name: drain-api
spec:
  selector:
    app: drain-api
  ports:
    - port: 80
      targetPort: http
~~~

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-drain04
kn() { k -n infra-drain04 "$@"; }
kn apply -f drain-rollout.yaml
kn rollout status deployment/drain-api --timeout=90s
kn run drain-client --image=lab-pid1:v1 --image-pull-policy=Never \
  --restart=Never --command -- python -c 'import time; time.sleep(900)'
kn wait --for=condition=Ready pod/drain-client --timeout=60s
kn exec drain-client -- python -c "import urllib.request as u; print(u.urlopen('http://drain-api/health', timeout=3).read())"
~~~

在独立终端观察 `kubectl --context kind-infra-lab -n infra-drain04 get endpointslice -l kubernetes.io/service-name=drain-api -w -o yaml`。主终端选择当前一个实验后端，发起直连已知 Pod 的请求，等日志出现 work-start 后马上删除该 Pod。直连用于确认请求归属，后续对业务流量的验证走 Service。

~~~bash
pod=$(kn get pod -l app=drain-api -o jsonpath='{.items[0].metadata.name}')
pod_ip=$(kn get pod "$pod" -o jsonpath='{.status.podIP}')
kn exec drain-client -- python -c "import urllib.request as u; print(u.urlopen('http://$pod_ip:8000/work', timeout=12).read())" &
request=$!
# 在同一终端迅速确认出现 work-start，再执行删除
kn logs "$pod" --tail=5
kn delete pod "$pod" --wait=false
wait "$request"
kn rollout status deployment/drain-api --timeout=90s
kn exec drain-client -- python -c "import urllib.request as u; print(u.urlopen('http://drain-api/health', timeout=3).read())"
~~~

第一次读日志可能早于请求到达。用第二个终端快速确认后再删除。若请求已完成或未到达就删除，结果只说明换副本路径，需重做才能归因排空。可先启动 `kn logs -f POD` 捕获终止日志，即使容器随 Pod 闭环后移除，也能保留 work-finished 和 server-closed 记录。

| 判定对象 | 预期证据 |
| --- | --- |
| 摘流 | 旧端点在保留期间可见 terminating=true、ready=false，随后删除。记录新连接是否被剩余健康副本接收 |
| 应用退出 | 已接收 /work 返回 done，日志包含 TERM 与 work-finished。容器在 20 秒宽限内结束 |
| 容量恢复 | 另一个副本保持可用，新副本 Ready。检查错误率与端点数量的变化时间，而非只看最终两副本 |

另建一次故障对照，可在实验 Pod 的删除命令上缩短 grace period，在请求结束前终止。短宽限不能稳定复现中断时先查 hook、请求到达和实际终止时间，不把偶然成功当成生产保证。Kubelet 的终止计时从执行 preStop 之前开始，宽限还要覆盖停收、剩余请求、连接、sidecar 等退出步骤。示例 preStop 的 2 秒用于取证，对生产数据面收敛需实测。回退时还要验证前一版本的退出策略和客户端重试幂等性。

完成后删除命名空间 `k delete namespace infra-drain04`。本章应留存端点变化、客户端结果、日志与一个含滚动容量、最长流式请求和恢复触发条件的发布方案。

## 官方参考

- [Pod 终止流程与端点状态](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination-flow)

- [Kubernetes 工作负载](https://kubernetes.io/docs/concepts/workloads/)
- [探针配置](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)
