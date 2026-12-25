# 17 Kubernetes 二次开发

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./16_AI_Metrics.md) · [下一章](./18_Platform_Backend.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [面试案例与验收](#review)

<details>
<summary>展开本章 13 个知识点</summary>

- [1. Golang 基础与并发编程](#topic-1)
- [2. Kubernetes API](#topic-2)
- [3. client-go](#topic-3)
- [4. Informer](#topic-4)
- [5. Reflector](#topic-5)
- [6. WorkQueue](#topic-6)
- [7. Controller](#topic-7)
- [8. CRD 自定义资源](#topic-8)
- [9. Operator 开发](#topic-9)
- [10. Kubebuilder](#topic-10)
- [11. controller-runtime](#topic-11)
- [12. Admission Webhook](#topic-12)
- [13. Scheduler Framework](#topic-13)

</details>

**从一份训练申请读懂缩写。** CRD 定义 Kubernetes 可以保存哪一种新对象以及它的字段。用户真正提交的一份 TrainingJob 是该类型的实例。Controller 读取实例并尝试创建底层 Job，Operator 把这些控制逻辑和领域运维知识组织起来。先分清定义、实例、执行程序三者，再看 Go 代码中的类型与循环。

**学习目标** 用 Go 和 Kubernetes API 写出可重复调谐、能处理重启与冲突的控制器。能解释缓存、队列、状态、准入和调度的边界，并为训练平台给出测试与上线方案。

**读法** 第一次写代码先做 [00 中的函数、条件和测试](./00_Start_Here.md#week-one)，然后阅读这里第 1 节的小 Go 程序。已经会写普通程序时，先做第 2、3 节的只读 API 对照。能解释“用户希望什么、集群实际做了什么”后，再串起第 4～7 节的监听与调谐，最后理解第 8～13 节的声明、脚手架和扩展点。Go 练习只需本机 Go，完整控制器实验还需 [03 的实验集群](./03_K8s_Cluster.md)、Kubebuilder 和已加载的教学镜像。生产演练放在完整控制器验证之后。

## 核心知识

<a id="topic-1"></a>

### 1. Golang 基础与并发编程

Go 和第一课的 Python 一样，可以给数据起名字、写函数、设条件。Go 在运行前检查参数和返回类型。把训练单的镜像名和卡数组成一个 `struct`，理解为把多个字段装进一份有名字的数据。函数可能同时返回结果和 `error`，读代码时先找到 `if err != nil` 走的失败分支。并发程序里的 goroutine 能同时推进多个等待中的任务，channel 像传工作单的有类型通道，接收和发送可发生等待。

在已装 Go 的空目录保存为 `main.go`，用 `go run main.go`。同样的三张工作单经过一个 worker，输出 2、4、6。改循环上界，确认哪段是发送、哪段处理以及主进程为什么要等 done。如果没有关闭 jobs，worker 会继续等下一项。生产 worker 数过多时，等待 API 的调用可能堆积，先给队列和超时设置上限。遇到并发写导致不稳定，先找共享变量，尝试用单一所有者或互斥，验证取消和所有 worker 确实能退出。[A Tour of Go 并发](https://go.dev/tour/concurrency/1)

~~~go
package main

import "fmt"

func main() {
	jobs := make(chan int)
	done := make(chan struct{})
	go func() {
		defer close(done)
		for number := range jobs {
			fmt.Println(number * 2)
		}
	}()
	for number := 1; number <= 3; number++ {
		jobs <- number
	}
	close(jobs)
	<-done
}
~~~

goroutine 适合并行 I/O，channel 用于传递结果或同步，多个调用方并发写 map 需要保护。以调用方的 `context.Context` 向下传递超时和取消，保持 client 调用有截止时间。新建子 context 后调用 cancel，确保等待 channel 的 goroutine 在退出时也能观察 `ctx.Done()`。Go 值与指针赋值都按值传递，但 slice 和 map 的底层数据可被多个变量共享。

平台典型问题是同时 watch 多个集群或重试大量 job。按集群设 worker 和 QPS 上限，限制单次调谐的远端 I/O，以队列长度和最长等待监测饱和。Go race detector 用于查共享数据竞态，heap/goroutine profile 用于查泄漏。并发增加后对比 API 请求数、HTTP 429 和尾延迟。对同对象可由多个管理器写入时，仍需 API 并发控制。

<a id="topic-2"></a>

### 2. Kubernetes API

调用 Kubernetes 可以先按第一课的方式理解成请求服务，只是多了对象类型、命名空间和授权。`kubectl get pods -n example -o yaml` 获取对象的描述。控制器也通过 API 读取和写入对象。读一份 Deployment，`spec.replicas: 2` 是用户期望，`status.readyReplicas: 1` 表示实际观察仍有差距。把 name 当地址的一部分，把 UID 当该实例的唯一身份。同名对象删了又建，名称相同，UID 仍会变。

两个客户端同时读到一份对象，第一个调整配置并保存，第二个拿旧快照整份写回时，服务器可根据 resourceVersion 返回 409。正确处理先读取再计算，不能循环重发同一陈旧数据。用相同思路诊断 403、404 和网络不通，分别看身份权限、资源类型和范围、入口连通。对训练状态写入还应检查旧 attempt，避免业务上的晚到事件覆盖新结果，这比一次 API 冲突更广。第一次调用坚持只读测试集群对象，在保存日志中保留命名空间和当前上下文。[Kubernetes API Concepts](https://kubernetes.io/docs/reference/using-api/api-concepts/)

使用 GVK 确定对象种类，用 GroupVersionResource、命名空间和名称访问 REST 资源。namespace/name 可以被再次使用，UID 标记对象实例。`metadata.generation` 表示 spec 变更代次（具体资源规则可能不同），`resourceVersion` 反映 API 并发版本，在更新与 watch 中使用，保持为不透明字符串。status 常由控制器单独更新。

更新冲突返回 409 时读取最新对象、重新计算，再做有限重试。对已经成功但客户端超时的创建，用确定性名称 GET 验证归属后继续。Server-Side Apply 用 field manager 管理字段所有权，遇到冲突先明确责任边界。Status 更新选用子资源接口并控制字段写入频率，防止自己触发高频调谐。

<a id="topic-3"></a>

### 3. client-go

命令行适合人手动试验，程序要在代码里连续调用 API。client-go 是 Go 的 Kubernetes 客户端库，负责配置连接、按方法调用对象、处理响应并提供监听工具。入门先用 `kubectl get jobs -n operator-lab` 验证对实验命名空间的访问，再理解 Go 调用 `clientset.BatchV1().Jobs(ns).Get(ctx, name, metav1.GetOptions{})`。其中 Jobs(ns) 决定命名空间，name 指对象，ctx 给出截止或取消，失败从 error 得知。可在写程序前用命令读同一个对象的 UID 并保留结果，用它核对程序读的是相同集群中的同一个对象。

要读 1,000 个任务，如果每次变化都把 1,000 个对象重新列出来，处理 100 个事件就可能再次读取 100,000 个列表元素。先按作用域缩小请求，再复用监听缓存或按键 Get。客户端安装在集群内时用专用服务身份，列表成功不代表能更新 status。排障看 403 的具体资源、动作和 namespace，429 先定位 QPS、并发和重试风暴，网络超时则保留是否曾成功写入的不确定性。

typed client 对内置类型方便，动态 client 配合 unstructured 适合通用资源，controller-runtime client 可结合 Scheme 和缓存。pod 内用 in-cluster 配置和独立 ServiceAccount，本地从实验 kubeconfig 获得上下文。通过 `kubectl auth can-i` 核对 list/watch、status 更新和子资源权限。

对 N 个命名空间和多个集群，避免每个 reconcile 完整 List。用标签、索引、共享缓存或精确 GET。显式配置超时、用户代理和速率，按资源与 API verb 记录请求。碰到 403 时核查用户或服务身份；409 查并发更新；429 检查限流与控制器压力；410 一般需要恢复已不再可用的 watch 历史；网络异常做退避与重复请求检查。

<a id="topic-4"></a>

### 4. Informer

如果不同模块都想知道哪些 Job 在运行，可以让大家分别问 API，也可以让一个 informer 维护本地副本，供多个模块读取和订阅。它让许多读取不必出网，代价是刚写入集群的对象可能稍后才出现。这里“工作者”是处理队列的执行单元。控制器刚启动时应先等基础数据同步，可避免把“尚未看见”误认为“实际不存在”。

例子是控制器在 t=0 创建 Job，API 已经返回成功；t=20 ms 从缓存读不到，t=100 ms 缓存才收到更新。如果每次缓存没对象就用随机名再创建，两个任务可能同时运行。保护方式是固定子对象名，遇到已存在从 API 专门读取并检查 UID；列表和日常判断继续充分使用缓存。发现异步更新反复触发时检查事件处理器是否在写对象、缓存里指针是否被意外修改，以及自己更新 status 的频率。

SharedInformer 将一套查看资源的 List/Watch 与本地缓存复用给多个 handler。worker 启动前等待 HasSynced。handler 通常只入队对象键，避免阻塞事件传递和写回缓存本身。读取对象时按需 DeepCopy，修改缓存持有的引用会污染其他读取者。删除可能送达 tombstone，要能取出原 key。Resync 可能重新触发处理，里层按当前期望和实际状态计算。

跨命名空间或跨组件比较状态，要留意各 informer 的同步点不同。测试 Arrange → Create → Event → Cache Get。看到对象已在 API 里、worker cache 还没看到时，比较 apiserver 请求与事件时序，避免据此重复创建。

<a id="topic-5"></a>

### 5. Reflector

第一次加载对象需要一份当前清单，后续只需持续接收变动。Reflector 是实现这段“先同步、后追变更”的组件，能协助本地缓存与 API 保持接近当前。用类比看，先拿到截至某个版本的任务列表，再从服务可识别的版本接收补充信息。短暂断网后，若特定版本还可读取，就重新接上；历史已不可用则重建视图。

例如监控 600 个 Job，连接掉了 20 秒，回来收到 410，说明不能用此前版本继续读取那段历史。处理后需要确认本地视图包含仍存在的对象、删除已不存在的对象，再让调谐补齐差距。若断开重连次数骤升且 API List 时延一起升高，查网络、代理、证书、控制面负载和客户端退避，避免靠加 worker 导致更多重列举。审计要求“每次何时进入 Running”时用持久业务事件，不将观察流当完整账本。

Reflector 维持本地视图。典型路径 List 拿资源集合和版本，从合适的版本启动 Watch，应用新增、更新和删除。当连接断开时从可用版本重接，版本过旧或服务端无法提供历史时重新获得一致快照。较新的 API/客户端还可能采用支持的流式初始化，使用时以集群和客户端版本为准。

监控 Watch 重连率、reflector 列举耗时、初始化同步和 API 端负载。若 410 或长连接断开同时大量出现，核查控制面压力、网络重连、代理超时和客户端速率。对中间状态需要严格审计时，独立持久化业务事件；watch 作为控制器当前视图的通知来源。

<a id="topic-6"></a>

### 6. WorkQueue

WorkQueue 把变化和实际干活分开。事件处理器先登记需要看一看的对象，例如 `namespace-a/train-7`。worker 有空再取该键，重新读取状态决定是否需要写。三次相同对象更新可能只需一次调谐收敛。不依赖队列逐条重放每一次业务变更，可靠性来自状态、幂等和重试记录。

例如一个训练任务的 Pod 连续发 10 个状态更新。队列按键合并后，正常情况并非 10 次创建。同一键处理完时如果又有新变化，可继续从最新状态读。如果是 500 个不同任务遇到 API 限流，所有处理器毫无间隔地失败重试会加剧故障。按键退避并限制总并发，记录最老等待和重试序列。非法镜像参数可记录失败原因后等待用户修复；暂时访问失败才退避重试。进程重启后从已有对象重新入队，不能假设内存队列会一直保存。

队列元素使用 namespace/name 键。重复事件可以合并，同一个键处理时若又变脏，Done 后可能再次调谐。手写 client-go worker 应在取出后确保 Done，成功或永久错误清除速率限制记录，暂时错误指数退避；等待明确外部条件时可安排定时重查。controller-runtime 封装了主循环，Reconcile 返回 error 交由框架退避，正常等待用 RequeueAfter。

监控 workqueue depth、queue duration、work duration、unfinished work 与 retries。永久非法 spec 不应一直报错重试，可以写明确失败条件，等待用户改配置。过载时先看入队源（特别是自身 status patch 和全量变更）、是否存在线程阻塞，再加并发。

<a id="topic-7"></a>

### 7. Controller

在第一课改掉服务的错误参数要人手动做。控制器把某些“每次都一样的检查和修正”编码为循环。比如用户提交 TrainingJob，期望运行一个训练。控制器查有没有归属正确的 Kubernetes Job。没有且父任务仍有效就创建；有时读它的进度；已经结束则写终态。调谐这个词表示反复比较并使状态收敛。事件只提醒“去看看”，同一动作可能被调多次。

例子是第一次创建请求已经生效，但网络响应没有回来。下一轮用原来的固定名字找到子 Job，核对 UID 后接着管理，不再建第二个。模块中断后也可通过相同逻辑恢复。排查状态不动时先看控制器是否收到父键、读到哪个版本，再看子对象、授权和条件。对新部署应解释 observedGeneration 与当前 generation 是否相同。如果终态已经写入、子 Job 按保留策略消失，简单地看到缺子对象就重建会让训练重复执行。

Controller 维护期望状态与当前状态的关系。Reconcile 把事件当提示，重新读取对象、实际子资源与依赖并做差量更新。关键状态保存在 API 或持久存储中，重启后从实际状态恢复。建议用 status.conditions 保存有效性、已调度、完成等条件，记录 Reason 和 ObservedGeneration，让读者分辨旧状态。

| 情形 | 安全行为 |
| --- | --- |
| 父对象已删 | 忽略历史事件，按需通过 finalizer 收尾 |
| API 创建成功，调用方未收响应 | 用固定名称重新读取，检查 owner UID |
| 同名子对象属于其他控制器 | 拒绝接管并记录冲突状态 |
| 已完成子对象被自动清理 | 根据任务终态保留结果，避免无意重跑 |
| 状态仍为旧代次 | 重新调谐当前 spec，条件反映已观察代次 |

<a id="topic-8"></a>

### 8. CRD 自定义资源

Kubernetes 自带 Pod、Job、Deployment。若业务想让用户直接填模型数据版本和训练参数，可用 CRD 定义一种新资源，例如 TrainingJob；某个填写后的 YAML 是该类型的一份对象，也叫 CR。声明的 schema 像输入表单说明，规定数据类型及哪些字段必填。API 可以接受、验证和存储它，实际训练仍由已有控制器或你自己写的调谐逻辑完成。

例如用户写 `gpuCount: "two"`，而 schema 需要大于零的整数，则在入队前就得到校验错误；填 `gpuCount: 2` 也只表示对象合法，是否有空闲卡要再看调度状态。首次设计要区分用户能配置的 spec、平台写的 status 和稳定识别对象的 metadata。升级后新增字段时，验证旧对象能否读写、默认值是否兼容、旧 manager 回退时会保留哪些字段。避免将长期用户数据随便放到临时训练对象里。实验可以先用服务端 dry-run 验证非法对象，再提交正确对象查看状态。

先定义 schema 与失败语义，再实现控制器。`spec` 保存用户意图，`status` 保存实际观察和子对象 UID。结构化 schema 校验类型与范围。使用 CEL 表达 immutable 或简单跨字段条件，复杂外部查验才评估 webhook。区分 served 与 storage version，增加新版本时规划 conversion、存储迁移和客户端升级，保留回退窗口。

业务设计常见字段有资源规格、训练镜像摘要、数据版本、重试策略与任务编号。请求参数发生改变时，定义是否支持原地变更、创建新 attempt 或保持不可变。Condition 的 observedGeneration 反映处理过的代次，status.phase 适合快速列表显示。

<a id="topic-9"></a>

### 9. Operator 开发

Controller 负责状态收敛，Operator 常将特定系统的运维步骤做成一套控制逻辑，例如训练初始化、失败恢复、清理、监控状态。有一个训练对象与所属 Job 时，可以靠 ownerReference 描述父子关系。对象存储里的外部目录不由 Kubernetes 自动理解，需要 Operator 自己处理。finalizer 是删除期间留下的处理约定，给控制器机会确认外部清理完成，然后允许对象真正移走。

假设删除任务时先尝试关闭持有 GPU 的外部运行，再移除 finalizer。如果关闭成功但更新 finalizer 超时，下一次仍要能重复检查而不产生错误副作用。若对象长时间带 deletionTimestamp，检查控制器权限、日志、外部依赖、归属校验和超时。手工移除前，应明确剩余外部资源由谁对账回收。只需要 Kubernetes 原有 Job 重试和 Pod 健康检查时，先用现成能力。Operator 适合管理原机制表达不了的生命周期，意味着团队也要维护该控制循环。

Operator 将部署、扩缩容、恢复、升级和清理写成可重放控制逻辑。ownerReference 适合由 API 垃圾回收的子对象。若需要清理外部对象存储、云任务或配额，在外部动作之前持久化 finalizer，并用父 UID 建立外部幂等键。删除触发后执行可重入清理，确认成功才移除 finalizer。人工移除之前需记录已验证的外部状态。

考虑滚动升级后新旧控制器能否读取同一 CR。把最低版本、兼容处理和指标写清楚。用可观测的 Condition 分类永久失败、等待条件与可重试错误。给用户提供状态诊断而避免把原始秘密或无限日志放入 CR。

<a id="topic-10"></a>

### 10. Kubebuilder

Kubebuilder 像一套 Go 项目模板，先帮你把 API 类型、控制器函数、构建与配置的文件放好。教学项目中，用户自己写的部分是业务字段和比较当前与期望的规则。生成器根据注释标记生成 API 清单、拷贝对象的代码和权限内容。第一次打开 scaffold 先找 API 类型、Reconcile 和入口注册，分别回答“允许填什么”“什么时候行动”“谁把它接进程序”。

例如新增 `gpuCount` 但只改 Go struct，没有生成和安装新的 schema，用户可能无法提交该字段，或读取时发现 API 没公布它。先查源结构体，再比较生成清单与测试集群实际 CRD，再测试合法值与非法值。生成代码能减少机械劳动，权限字段仍需审阅。测试时用普通 Go 单测校验无需集群的逻辑，再用 envtest 或实验集群迭代，由 API 和真实 Job 控制器分别提供不同层次的证据。保留生成前后的配置差异，以便审核与回退。[Kubebuilder Book](https://book.kubebuilder.io/)

Kubebuilder scaffold 生成 API、控制器、运行入口、测试和配置；controller-gen 根据 marker 生成 CRD、RBAC 与 DeepCopy。字段、marker 或权限变更后执行生成和核对 diff。开发时 Makefile 的 install/uninstall 作用于当前 kubeconfig，先确定隔离上下文。集群内部署时检查生成的 Role、ClusterRole、ServiceAccount 与监听范围。

开发回路推荐 `make generate manifests` → 审查生成清单 → `go test ./...` → isolated kind 集成 → artifact 发布。unit 测试纯逻辑，envtest 覆盖 API、schema 与 status 行为，真实 kind 验证 kubelet、Job 控制器和垃圾回收。envtest 通常不会运行所有 Kubernetes 控制器，测试中需显式模拟子资源状态变化。

<a id="topic-11"></a>

### 11. controller-runtime

controller-runtime 是常用的工具包。它帮忙启动管理进程、连 API、共享缓存、建队列和调用 Reconcile。用 `For(&TrainingJob{})` 表示这类父资源发生变化时需要处理；用 `Owns(&Job{})` 表示其控制的子 Job 变化时也要找到父训练任务。框架没有替你定义业务中“取消”“已完成”“是否错误归属”的意义，仍由你的代码处理。

例子是 Job 从 Running 变 Complete，父对象自己的 spec 没变。若只监听父对象就没有新的提醒，父 status 可能一直显示 Running。监听有规范 ownerReference 的子对象后，控制器会收到新的父键；若错误过滤掉所有 status 更新，仍可能漏掉。遇到状态不同步，从监听规则、对象 UID、队列、缓存到 API 写入逐层验证。多实例使用 Leader Election 仍需外部幂等键，旧实例已发出的请求不会因为新 leader 上线而自动消失。压测时只增加子对象状态更新频率，检查队列增速与完成情况。

Manager 启动共享缓存、客户端、控制器、日志和健康检查。构建控制器根资源用 `For`，常见子资源监控用 `Owns`，其他相关资源由映射函数映射到父对象。默认缓存读与直接写之间存在传播延迟；需要判定刚提交的对象归属时可用 APIReader 精确读取，避免无依据查询整个集群。

检查 mapper 是否会因某个 Deployment 更新触发全量父任务，必要时建索引。开启 Leader Election 后一般只由 leader 写入，之后仍须考虑旧进程的外部调用、重放和租约交接。混合使用 predicate 时核对状态变更、删除和子资源事件是否被误过滤。

<a id="topic-12"></a>

### 12. Admission Webhook

用户提交对象后，API 在持久化之前还可以做规则检查。可以将这一关理解成收件窗口确认资料是否符合规定，有些规则还会填上默认内容。Admission webhook 是 API 对外部服务的一次调用，把请求对象交给它评估。简单类型、范围或字段关系通常可在 schema/CEL 上完成，外部策略或多对象检查才适合引入额外调用。

例如 policy 要求生产训练镜像引用不可变摘要。Webhook 在线时拒绝只填写新 tag 的提交，返回原因。若 webhook 自身网络或证书坏，Fail 条件会影响对象创建，即使底层调度器可用。Ignore 可减少这类中断，但可能放行本应拒绝的对象。测试要对明确匹配范围分别制造合法、拒绝、超时和 dry-run，记录错误从授权还是准入产生。把该服务部署高可用并有超时，不能在这里同步等待训练、扣费或调用慢外部系统。[Kubernetes 动态准入控制](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)

API 认证和授权后进入准入。变更型 webhook 可注入默认字段，验证型拒绝不满足策略的配置。优先考虑 CRD schema、CEL 或内置准入能力。需要 webhook 时限定匹配资源、命名空间和操作，设置 timeout、failurePolicy 和副作用声明，使用隔离环境演练证书更新、服务不可达和 dry-run。

Fail-closed 可防不合规对象进入，也会在服务异常时阻塞匹配操作；Fail-open 提高创建可用性，需要事后审计和止损。内部 webhook 可用性需要与 API 变更链路匹配。对相同请求重复调用应产生一致决策，避免在准入里执行外部资源创建或耗时任务。

<a id="topic-13"></a>

### 13. Scheduler Framework

Scheduler 的任务是给等待中的 Pod 选一个能落地的节点。先筛掉不满足要求的，再给可用方案打分。Framework 是调度器给这些步骤提供的扩展位置，允许按特定规则参与过滤、评分、预留或绑定。在做一个自定义插件之前，先问你要的是不能违背的条件，还是倾向更便宜、更近或更稳定的节点。已有的标签、亲和性、污点和队列功能可覆盖许多场景。

例如一个任务必须有 4 张同节点 GPU。A 有 3 张，B 与 C 各有 4 张。Filter 排除 A，Score 可偏向离数据缓存更近的 C。用高分把 A 硬选回来不会补出第四张卡。调度失败时先查事件给的理由和 plugin 状态，再检查当时节点可用资源；如果有队首任务尚没获队列准入，选节点插件还没有机会处理。线上改策略前先用历史分布与小池复测，检查碎片、尾等待和回滚后任务仍能正常落地。[Scheduler Framework](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/)

调度周期中 Filter 逐节点筛选硬约束，Score 排名可行节点，部分扩展可在 Reserve / Permit 等阶段协调。绑定周期将选定节点写回。根据实际 Kubernetes 版本启用配置和插件行为。对训练平台长期排队，先用 NodeAffinity、taints、拓扑约束和资源队列解决可表达的规则；只有当验证需求无法表达，才评估维护自定义调度器或插件。

验证新策略时保留历史工作负载的离线仿真、影子指标与小范围运行。对比大小任务等待、失败率、碎片、吞吐、调度延迟和插件超时。同一 Pod 的调度器由 schedulerName 指定，在专用节点和命名空间演练失败回退。

<a id="practice"></a>

## 实践 · 一个幂等 TrainingJob 控制器

环境需要当前兼容版 Go、Kubebuilder、kubectl，以及 03 的 disposable kind 集群。先按 02/03 在节点加载 `lab-api:v1`。Go、Kubebuilder 版本组合以 scaffold 的 `go.mod` 与官方支持说明为准。

~~~bash
mkdir infra-operator-lab
cd infra-operator-lab
export LAB_CONTEXT=kind-infra-lab
(umask 077; kind get kubeconfig --name infra-lab > .kube-lab.yaml)
export KUBECONFIG="$PWD/.kube-lab.yaml"
test "$(kubectl config current-context)" = "$LAB_CONTEXT"
kubebuilder init --domain example.com --repo example.com/infra-lab
kubebuilder create api --group training --version v1alpha1 --kind TrainingJob --resource --controller
~~~

上下文检查应成功。按 scaffold 修改 `api/v1alpha1/trainingjob_types.go`。保留生成的 TrainingJob、TrainingJobList 和 Scheme 注册。补充 status marker，并用以下字段替换 Spec 与 Status。

~~~go
type TrainingJobSpec struct {
	// +kubebuilder:validation:MinLength=1
	Image string `json:"image"`

	// +listType=atomic
	Args []string `json:"args,omitempty"`
}

type TrainingJobStatus struct {
	ChildUID string `json:"childUID,omitempty"`
	Phase    string `json:"phase,omitempty"`
	// +listType=map
	// +listMapKey=type
	Conditions []metav1.Condition `json:"conditions,omitempty"`
}
~~~

在 `TrainingJob` 声明正上方、已有根对象 marker 一侧增加 `// +kubebuilder:subresource:status`。若当前 scaffold 已有同一 marker，只保留一处。示例把整个 spec 设为不可变，用户需要改参数时创建新任务。生产可进一步引入独立 attempt 版本。将规则设在整个 Spec 类型上，可统一覆盖 optional 字段从未设置到设置的变更。

为验证 Optional args 与其他 spec 字段一并不可变，在 `TrainingJobSpec` 类型定义前增加：

~~~go
// +kubebuilder:validation:XValidation:rule="self == oldSelf",message="training spec is immutable"
~~~

将示例控制器保存到 scaffold 的 `internal/controller/trainingjob_controller.go`。Scheme 的内置 Job 类型一般已由 scaffold 的 client-go scheme 注册，运行前核对入口。注释描述了本章验证点。

~~~go
package controller

import (
	"context"
	"crypto/sha256"
	"fmt"
	"reflect"

	batchv1 "k8s.io/api/batch/v1"
	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	apimeta "k8s.io/apimachinery/pkg/api/meta"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/types"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/controller/controllerutil"

	trainingv1 "example.com/infra-lab/api/v1alpha1"
)

type TrainingJobReconciler struct {
	client.Client
	Scheme *runtime.Scheme
	reader client.Reader
}

// +kubebuilder:rbac:groups=training.example.com,resources=trainingjobs,verbs=get;list;watch
// +kubebuilder:rbac:groups=training.example.com,resources=trainingjobs/status,verbs=get;update;patch
// +kubebuilder:rbac:groups=training.example.com,resources=trainingjobs/finalizers,verbs=update
// +kubebuilder:rbac:groups=batch,resources=jobs,verbs=get;list;watch;create

func (r *TrainingJobReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var training trainingv1.TrainingJob
	if err := r.Get(ctx, req.NamespacedName, &training); err != nil {
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}
	if !training.DeletionTimestamp.IsZero() ||
		training.Status.Phase == "Succeeded" || training.Status.Phase == "Failed" {
		return ctrl.Result{}, nil
	}

	digest := sha256.Sum256([]byte(training.UID))
	childKey := types.NamespacedName{
		Namespace: training.Namespace,
		Name:      fmt.Sprintf("train-%x", digest[:10]),
	}

	var job batchv1.Job
	// 已有子对象的归属与存在性用精确直读确认。
	reader := r.reader
	if reader == nil {
		// 直连测试客户端可直接注入 Client，无需启动 Manager。
		reader = r.Client
	}
	err := reader.Get(ctx, childKey, &job)
	if apierrors.IsNotFound(err) {
		if training.Status.ChildUID != "" {
			return ctrl.Result{}, r.writeStatus(ctx, &training, nil, "Failed", "ChildMissing")
		}
		backoff := int32(0)
		job = batchv1.Job{
			ObjectMeta: metav1.ObjectMeta{
				Name: childKey.Name, Namespace: childKey.Namespace,
			},
			Spec: batchv1.JobSpec{
				BackoffLimit: &backoff,
				Template: corev1.PodTemplateSpec{
					Spec: corev1.PodSpec{
						RestartPolicy: corev1.RestartPolicyNever,
						Containers: []corev1.Container{{
							Name: "worker", Image: training.Spec.Image,
							Command: []string{"python"},
							Args:    training.Spec.Args,
						}},
					},
				},
			},
		}
		if err := controllerutil.SetControllerReference(&training, &job, r.Scheme); err != nil {
			return ctrl.Result{}, err
		}
		if err := r.Create(ctx, &job); err != nil {
			if !apierrors.IsAlreadyExists(err) {
				return ctrl.Result{}, err
			}
			if err := reader.Get(ctx, childKey, &job); err != nil {
				return ctrl.Result{}, err
			}
		}
	} else if err != nil {
		return ctrl.Result{}, err
	}

	if !metav1.IsControlledBy(&job, &training) ||
		(training.Status.ChildUID != "" && training.Status.ChildUID != string(job.UID)) {
		return ctrl.Result{}, r.writeStatus(ctx, &training, nil, "Failed", "ChildOwnershipConflict")
	}

	phase, reason := "Submitted", "ChildCreated"
	if job.Status.Active > 0 {
		phase, reason = "Running", "ChildActive"
	}
	for _, condition := range job.Status.Conditions {
		if condition.Status != corev1.ConditionTrue {
			continue
		}
		switch condition.Type {
		case batchv1.JobComplete:
			phase, reason = "Succeeded", "ChildComplete"
		case batchv1.JobFailed:
			phase, reason = "Failed", "ChildFailed"
		}
	}
	return ctrl.Result{}, r.writeStatus(ctx, &training, &job, phase, reason)
}

func (r *TrainingJobReconciler) writeStatus(ctx context.Context, training *trainingv1.TrainingJob,
	job *batchv1.Job, phase, reason string) error {
	base := training.DeepCopy()
	if job != nil {
		training.Status.ChildUID = string(job.UID)
	}
	training.Status.Phase = phase
	typeStatus := metav1.ConditionFalse
	if phase == "Succeeded" || phase == "Failed" {
		typeStatus = metav1.ConditionTrue
	}
	apimeta.SetStatusCondition(&training.Status.Conditions, metav1.Condition{
		Type: "Finished", Status: typeStatus, Reason: reason,
		Message: reason, ObservedGeneration: training.Generation,
	})

	if reflect.DeepEqual(base.Status, training.Status) {
		return nil
	}
	return r.Status().Patch(ctx, training,
		client.MergeFromWithOptions(base, client.MergeFromWithOptimisticLock{}))
}

func (r *TrainingJobReconciler) SetupWithManager(mgr ctrl.Manager) error {
	r.reader = mgr.GetAPIReader()
	return ctrl.NewControllerManagedBy(mgr).
		For(&trainingv1.TrainingJob{}).
		Owns(&batchv1.Job{}).
		Complete(r)
}
~~~

实验限制：单个父对象只处理一个 attempt，没有自动重试，子 Job 未启用 TTL。在创建成功但尚未写入 UID 时，若外部主动删了子 Job，这个最小版本仍可能重新创建。强保证可采用持久 attempt 记录、外部执行幂等键和受控清理。分页、跨租户资源池、外部 finalizer 与 Controller 多实例在下阶段再做。

在项目目录生成清单并本地启动控制器，另开终端执行实验对象。若无 envtest 二进制或 CRD 权限，先做生成和编译，再用正确的支持版本与隔离环境继续。

~~~bash
make generate manifests
make install
make run
~~~

在同一项目目录的另一个终端设置实验 KUBECONFIG，创建独立命名空间。保存下面清单为 `tiny.yaml`。

~~~yaml
apiVersion: training.example.com/v1alpha1
kind: TrainingJob
metadata:
  name: tiny
  namespace: operator-lab
spec:
  image: lab-api:v1
  args: ["-c", "print('trainer ok')"]
~~~

~~~bash
export KUBECONFIG="$PWD/.kube-lab.yaml"
kubectl create namespace operator-lab
kubectl apply -f tiny.yaml
kubectl wait -n operator-lab --for=condition=Finished trainingjob/tiny --timeout=90s
kubectl get trainingjob/tiny -n operator-lab -o yaml
kubectl get job,pod -n operator-lab -o wide
~~~

预期一个 Job 完成，父对象 phase=Succeeded，日志为 `trainer ok`。将另一个资源 name 改为 failing，args 改为 `["-c", "raise SystemExit(2)"]`；预期子 Job 失败、父 phase=Failed。再次 apply 原 tiny.yaml 和重启 manager，应保持原子 Job 数和 UID。继续测试时将终态 Job 在实验命名空间删除，确认不会重跑。为了检查子 Job 意外丢失，改用一条 sleep 30 的新任务，等待 status.childUID 存在后再删除它。

结束时停止 `make run`。只在专用实验 cluster 执行 `kubectl delete namespace operator-lab`。确认同集群没有其他该 CRD 的消费者后再 `make uninstall`。保留代码和日志，撤掉含凭据的临时 kubeconfig。

## 生产演练 · 验证对象归属与陈旧状态冲突

一个控制器上线前至少证明两件事。发生同名冲突时不能接管别人的 Job；不同组件写入同一 CR 时，陈旧写入不能覆盖新状态。沿用上文 disposable kind、已安装的 TrainingJob CRD 和构建过的 manager，另建专用命名空间。同步器只保留一个本地实例。为使碰撞可复现，创建测试对象前先停止 manager，不卸载 CRD。

~~~bash
test "$(kubectl config current-context)" = kind-infra-lab
kubectl --context kind-infra-lab create namespace operator-chaos-lab
k() { kubectl --context kind-infra-lab -n operator-chaos-lab "$@"; }

cat <<'YAML' | k apply -f -
apiVersion: training.example.com/v1alpha1
kind: TrainingJob
metadata:
  name: collision
spec:
  image: lab-api:v1
  args: ["-c", "print('legitimate task')"]
YAML

PARENT_UID=$(k get trainingjob collision -o jsonpath='{.metadata.uid}')
CHILD_NAME=$(python -c 'import hashlib,sys; print("train-"+hashlib.sha256(sys.argv[1].encode()).hexdigest()[:20])' "$PARENT_UID")

k create job "$CHILD_NAME" --image=lab-api:v1 --dry-run=client -o json \
  -- python -c 'print("foreign job")' |
  python -c 'import json, sys; doc=json.load(sys.stdin); doc["spec"]["suspend"]=True; json.dump(doc,sys.stdout)' |
  k apply -f -

FOREIGN_UID=$(k get job "$CHILD_NAME" -o jsonpath='{.metadata.uid}')
printf '%s\n' "$FOREIGN_UID"
~~~

重新在第一个终端启动 `make run`，在第二个终端执行以下检查，仍使用同一个 kubeconfig 和函数。Job 故意暂停，没有控制器引用。

~~~bash
k wait --for=condition=Finished trainingjob/collision --timeout=60s
k get trainingjob collision -o jsonpath='{.status.phase}{" "}{.status.conditions[?(@.type=="Finished")].reason}{"\n"}'
test "$FOREIGN_UID" = "$(k get job "$CHILD_NAME" -o jsonpath='{.metadata.uid}')"
k get job "$CHILD_NAME" -o jsonpath='{.spec.suspend}{" "}{.metadata.ownerReferences}{"\n"}'
~~~

预期 `Failed ChildOwnershipConflict`，foreign Job UID 未改变，仍为 suspend 且无 ownerReference。对相同父对象再次调谐不应反复创建 Job。生产应给冲突提供关联 ID 和完整诊断，同时保持不自动删除未知归属对象。审核时说明释放和人工处理的责任人。

### 保持旧版本并观察 status 写入冲突

在 manager 已报告终态时，从同一个终端运行以下 Python 片段。它先保存包含 `resourceVersion` 的对象，在 API 中更改一条测试标签，再以旧版本对 status 子资源执行 PUT。该测试展示 API 的乐观锁行为；上文控制器自身使用 optimistic-lock patch。

~~~python
import json
import subprocess

base = ["kubectl", "--context", "kind-infra-lab", "-n", "operator-chaos-lab"]
get = base + ["get", "trainingjob", "collision", "-o", "json"]

stale = json.loads(subprocess.check_output(get, text=True))
assert stale["status"]["phase"] == "Failed"
old_version = stale["metadata"]["resourceVersion"]
label = "chaos.example.com/stale-test"
labels = stale["metadata"].get("labels", {})
new_label = "b" if labels.get(label) == "a" else "a"
subprocess.check_call(base + ["label", "trainingjob", "collision",
                              f"{label}={new_label}", "--overwrite"])

current = json.loads(subprocess.check_output(get, text=True))
assert current["metadata"]["resourceVersion"] != old_version
stale["status"]["phase"] = "Running"
uri = ("/apis/training.example.com/v1alpha1/namespaces/operator-chaos-lab"
       "/trainingjobs/collision/status")
response = subprocess.run(base + ["replace", "--raw", uri, "-f", "-"],
                          input=json.dumps(stale), capture_output=True, text=True)
assert response.returncode != 0 and "conflict" in response.stderr.lower(), response.stderr
confirmed = json.loads(subprocess.check_output(get, text=True))
assert confirmed["status"]["phase"] == "Failed"
print("stale status rejected, terminal state unchanged")
~~~

预期 API 返回 Conflict，并保留真实终态。资源版本变化只比较相等性，不对字符串排序。若真实控制器频繁冲突，记录多写入者、缓存延迟与重试频率，再决定收敛写入者、精简状态字段或限制速率。测试不能替代对两个并发控制器写入不同 condition 的集成测试，可以在 envtest 中继续验证。

### 上线门槛与恢复路径

新 manager 先使用独立实验资源或限制 watch 范围，验证重复事件、创建成功但响应丢失、外部同名对象、409 和 terminal 状态持久。在候选组观察错误、每秒调谐量、最长队列等待以及唯一活动子 Job 数。若出现意外接管、重复作业或终态覆盖，停止放量并恢复已知兼容的 manager 镜像与配置。保持 CRD 存储版本能被回退版本读取，对受影响对象按 UID 对账后再恢复调度。

停止本次启动的 manager，仅清理专用命名空间 `kubectl --context kind-infra-lab delete namespace operator-chaos-lab`。若还在使用上文实验环境，保留共享 CRD。实践结束后保留 conflict 证据，不保存包含 kubeconfig 凭据的输出。[Kubernetes API 资源版本与冲突](https://kubernetes.io/docs/reference/using-api/api-concepts/)

## 分层自测 · 从可读的 Go 到防止重复训练

- **入门** 在第 1 节把 worker 改为输出整数的三倍，先预测 3、6、9 再运行。指出谁关闭 jobs、谁关闭 done。答案思路是生产者结束输入，worker 处理完才结束，若拿掉最后等待，主进程可能提前退出。
- **进阶** 创建 TrainingJob 后暂时停掉控制器。问“提交是否成功”和“是否开始训练”。答案思路用资源对象存在证明 API 接单，用子 Job、Pod 或状态条件证明调谐与执行。重新启动后验证只建立一个同名子对象。
- **生产** 按冲突演练解释旧 status PATCH 与同名子 Job 两个风险。答案思路分别核对资源版本与 owner UID，出现 409 需重读当前状态，归属冲突要停下报告而不接管。拿这两类日志与测试断言一起作为发布证据。

<a id="review"></a>

## 面试案例与验收

- **Controller 日志显示 Create 失败超时，集群却已有训练 Job。** 先找请求 ID、父 UID、预期子名。下一次调谐精确读取已有 Job 并核对归属。讨论为什么使用 GenerateName 容易重复创建，以及确定性名字对同名父重建和重放的价值。
- **队列长度在 API 恢复后快速上升，怎样定位？** 比较入队速率、调谐耗时、重试和 API 错误，核对 status 是否每次触发写回、watch 是否大范围重列。针对确定原因去重、限流或加索引，然后用每秒完成数与延迟复验。
- **升级 CRD 后旧控制器不能部署，怎么回滚？** 解释 served/storage、转换和旧 schema。验证对象可逆与字段兼容，先部署支持双版本的控制器与转换，再逐步切换存储版本。说明观察哪个状态能确认迁移完成。
- [ ] 展示至少一次正常训练、一次失败和一次重启后的幂等行为。
- [ ] 能指出状态写入与控制循环的边界、APIReader 使用点与一次有意识的取舍。
- [ ] 写出依赖的 RBAC、指标和回滚路径，并区分 envtest 与 kind 能覆盖的行为。

## 官方参考

- [Kubernetes API Concepts](https://kubernetes.io/docs/reference/using-api/api-concepts/)
- [client-go cache](https://pkg.go.dev/k8s.io/client-go/tools/cache)
- [Controller Runtime 文档](https://pkg.go.dev/sigs.k8s.io/controller-runtime)
- [Kubebuilder Book](https://book.kubebuilder.io/)
- [Kubernetes CRD 与校验](https://kubernetes.io/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions/)
- [Scheduler Framework](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/)
