# 15 基础设施监控

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./14_LLM_Inference.md) · [下一章](./16_AI_Metrics.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [面试案例与验收](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. Prometheus](#topic-1)
- [2. Grafana](#topic-2)
- [3. PromQL](#topic-3)
- [4. Node Exporter](#topic-4)
- [5. kube-state-metrics](#topic-5)
- [6. DCGM Exporter](#topic-6)
- [7. Alertmanager](#topic-7)
- [8. Loki 日志系统](#topic-8)
- [9. OpenTelemetry](#topic-9)

</details>

**先区分四类信号。** “10:05 的请求返回 503”是一条日志。“过去五分钟的失败率为 2%”是一项指标。“这次请求在网关花 5 毫秒，在模型队列花 300 毫秒”可以从追踪记录分析。告警根据规则判断何时通知人。下文的 exporter 是把被监控对象的状态转换成可供采集的指标的程序。

**学习目标** 从集群对象、主机、GPU、应用到入口建立可关联的信号，用指标与日志解释一次故障。实验只需 WSL2、Docker 和 curl，在单机复现队列积压、采集失败和恢复，无需真实 GPU 或集群。

**读法** 先回想 [第一课](./starter/README.md) 里一条请求的状态码和屏幕日志。只看一条请求适合学习，运行半天后需要找趋势、定位某次失败，再组织跨服务的证据。第一次读 1～3 节，先能从数字解释一条曲线；接着读 4～6 节区分观测层级，再做目录下的模拟 exporter 实验。读 7～9 节和规则测试时，沿着“看到异常 → 确认告警 → 找到具体请求”复习。已有 14 的流式实验时可把首内容与断流作为指标案例。

## 核心知识

<a id="topic-1"></a>

### 1. Prometheus

在第一课里，肉眼看服务窗口就知道某次计算成功。Prometheus 用定时读取接口把很多时刻的数字存下来。某个服务进程有一个 `/metrics`，读取时能看到例如 `requests_total{result="ok"} 154`。同样的名字和同样的标签，30 秒后值变成 184，就是同一列数据又加了一行。两次样本之间的观测增量是 30 次，平均约每秒 1 次；计数器在进程重启后可能回到零，需要用能够处理重置的算法计算。

浏览 Targets 时先区分“配置里就无该项”“发现了目标但 HTTP/TLS 失败”“抓取正常却没有某个业务指标”。即使 `up=1`，也可能是业务埋点被撤掉，或过滤后标签不匹配。调低抓取间隔能更快看见峰值，也增加时间序列样本、带宽、存储和规则成本。慢变量用较长间隔，快变化和关键用户路径先实验；重要目标缺失还应由独立的期望列表或探测器发现。

Prometheus 周期性从 HTTP 目标抓取样本。时间序列的身份是指标名和全套标签。Targets 显示目标是否被发现和能否抓取，规则按独立周期计算。`up` 由 Prometheus 为每个已发现的抓取目标生成，目标彻底从发现中消失后，`up == 0` 不会继续显示它。若需发现预期实例缺失，要比较期望清单，或用有针对性的 `absent_over_time`。

| 类型 | 示例 | 读法 |
| --- | --- | --- |
| Counter | HTTP 请求总计、生成 token 累计数 | 正常递增，进程重启重置，用 rate / increase |
| Gauge | 当前活跃请求、显存字节、队列深度 | 直接看原值或在窗口内做 avg/max |
| Histogram | 请求时延、队列等待时长 | 聚合 bucket 后算分位，精度受边界和样本量影响 |
| Summary | 进程内计算的分位 | 保留每实例语义，跨实例不能直接平均为全局分位 |

设计指标时给变量设置有界标签。例：服务请求按 route 模板、status_class、地区分组，40 路由 × 5 状态 × 3 地区 × 20 副本，可产生 12,000 个标签组。若经典直方图包含 10 个有限边界，加上 +Inf、count、sum，一项信号可有约 156,000 条序列。请求 ID、完整 URL、用户和临时错误消息放到日志或 trace 属性。对不同任务设置抓取与保留策略，远端存储时观察队列堆积、发送失败和接收端容量。

<a id="topic-2"></a>

### 2. Grafana

如果 Prometheus 像记录每个时刻数字的账本，Grafana 就负责把数字画成表和曲线。它从数据源发查询，数据本身可能仍存 Prometheus、Loki 或其他系统。新手先把一个面板画对，选择测试服务、时间范围和目标单位。例子是队列深度从 0 到 12，又降回 0，用同屏的请求率和延迟看积压到底何时出现。

排障时用时间范围放大一次发布，标注旧版本停止和新版本 Ready 的时间。若面板显示数值 0.5，核对 Prometheus 原值的单位。0.5 秒应显示 500 ms，误设为毫秒会看轻一千倍。遇到 No data 先清空仪表板变量并在数据源执行原查询，比较组名、时区、指标保留时间与抓取情况。不要全局把空值补零。大盘评审可让另一位值班者只用面板定位一次故障，检查图例、聚合层和下钻链接够不够明确。面板链接应能继承相同服务和时间范围。

从服务总览进入单实例排查。总览放请求量、成功率、TTFT/E2E、队列深度和可用副本；节点页放 CPU、内存、磁盘与网络；GPU 页放功耗、显存、分配信息与活动指标。图表标题包括指标口径，写清秒或毫秒、每秒或每窗总量。相同时间范围内对照部署注释、Pod 轮替和采集异常。

配置变量时控制默认范围，避免默认对所有租户、服务和节点发高代价查询。Grafana 空值表示无样本，零值表示受监控的分母或计数实际为零。可加数据源联通性面板，防止采集失效时零错误率误导值班。仪表板配置进 Git，经评审后发布。演练时让另一位同学只看面板，在规定时间内定位故障属于入口、应用还是节点。

<a id="topic-3"></a>

### 3. PromQL

PromQL 是从时间序列中筛选、计算的语言。先问这条曲线回答“当前多少”还是“单位时间增加多少”。裸读累计请求数适合看值是否重置，读吞吐率要计算窗口内的增长。写复杂查询时先把指标名查通，逐次加标签、计算函数、聚合和比值。用表格查看输出标签，再切到图模式确认趋势。

假设 A 在一段时间内完成 20 请求并出错 2 次，B 完成 80 请求并出错 2 次。服务总错误率是 `(2+2)/(20+80)=4%`。平均两实例的 10% 与 2.5% 得 6.25%，代表另一种口径。分母无值时先查实际请求数和数据可用性；分子丢失时核对进程是否在首次出错前初始化结果。尾延迟用各副本共同的桶边界，避免将各实例 P95 做普通平均。固定告警目标时可直接使用该门槛对应的累计桶，并说明桶值包含所有不超过该上界的观测。[Prometheus 直方图实践](https://prometheus.io/docs/practices/histograms/)

先看表达式输入的标签。Counter 先对单序列做 `rate` 再聚合，便于处理各 Pod 自己的重置。若实例样本每 15 秒抓一次，5 分钟窗通常有足够采样；对低频流量适当扩大窗口，同时留意发现时延。比较标签不同的指标时先规范聚合维度，必要时加 `on(...)` 指定匹配，明确一对多匹配的含义和唯一键。

~~~promql
sum by (service) (rate(http_requests_total{status_class="5xx"}[5m]))
/
sum by (service) (rate(http_requests_total[5m]))

histogram_quantile(
  0.95,
  sum by (service, le) (rate(http_request_duration_seconds_bucket[5m]))
)
~~~

第一条分别聚合分子分母。低流量下应同时显示样本数。未初始化的错误计数可能返回空，需要在采集端初始化或利用明确的服务清单补零。第二条针对经典直方图，跨 Pod 聚合前量纲和桶边界应一致。若 95% 目标是 500 ms，可先计算 `le="0.5"` 的良好事件比例。这个阈值比例和插值估算的 P95 用途不同，前者适合精确计量固定目标。

<a id="topic-4"></a>

### 4. Node Exporter

Node Exporter 从 Linux 主机读取 CPU、内存、磁盘、网卡等基础数据，以供 Prometheus 抓取。它的观察范围是一台机器。某个机器里跑十个 Pod 时，主机读数能指出磁盘忙或网卡有丢包，但不能直接指出哪个容器发起了最多 I/O。先把 node 和 instance 对应，再加 Pod、进程或设备观测去归因。

例如八核机器总体 CPU 只到 25%，其中两个核长期 100%。服务中一个单线程阶段或某种 CPU 绑定已经饱和，增加总核数未必有效。若 I/O wait 同时出现，可读卷挂载、块设备延迟和上游请求。看磁盘时既看剩余字节，还看可创建文件的 inode；容量有 100 GiB 却因 inode 用完无法写小文件，也会让训练失败。容器方式安装 exporter 时先确认挂载、命名空间和路径指向目标主机，尤其不要把 kind、Docker VM、WSL 和 Windows 宿主指标混在一起。对照实验可挑单台节点，用操作系统命令确认该节点的内核、网卡和挂载。

常用检查对象包括宿主 CPU 时间、可用内存、块设备 I/O 和网络丢包。CPU 活动估计可用 `1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))`。用单核热点、iowait、负载和容器节流进一步定位。存储同时看容量、inode、读写带宽和延迟，注意设备层、卷层和文件系统层的标签含义。

若 DaemonSet 方式部署，核对对宿主 `/proc`、`/sys`、文件系统和网络视角的配置。Docker Desktop 节点指标和 Windows 宿主指标可能来自不同机器层。按设备或 mountpoint 过滤临时挂载，核对集群、一致的 node 标签和实例数。

<a id="topic-5"></a>

### 5. kube-state-metrics

Kubernetes 记录的期望状态和实际工作中的用量由不同来源提供。kube-state-metrics 把对象里能读到的信息搬到 Prometheus。Deployment 声明希望有 3 副本且状态里只有 2 个可用，它能提供这两个数；机器上 GPU 真实用了多少、应用完整回复了几次，另由设备和应用采集。对象状态与使用量可以用集群、命名空间、名称和适当的 UID/时间边界对齐。

例子是发布时 3→4，15 秒内可用副本仍为 3。这可能是正常滚动。若十分钟后仍为 3，再读 Pod 事件和探针，辨认是不是镜像错误、模型还在下载、配额不足或接口不 Ready。若 Kubernetes 明明有 4 个可用副本而图上只有 3，先确认抓取时间、同名服务的 namespace、聚合标签和重复采集。Job 的退场或资源删除会使序列消失，长期统计成功次数应从独立事件或业务系统累积。可手工比对一次对象事件与图上的时间差。

kube-state-metrics 读取 Kubernetes API，将 Deployment、Job、Pod 等对象的状态转成指标。它描述控制面观察到的对象。容器 CPU 和内存实际使用可由 kubelet/cAdvisor 等来源提供，当前集群分配与实际占用需要各取数据并对齐对象。

~~~promql
max by (namespace, deployment) (kube_deployment_spec_replicas)
-
max by (namespace, deployment) (kube_deployment_status_replicas_available)
~~~

确认两条序列的 namespace、deployment 和集群标签一致。单集群上示例用 max 去除同指标的多采集副本；跨集群须保留 cluster 维度。副本缺口可以是正常发布，也可能是拉镜像或 readiness 失败。结合变更事件、Pod conditions 和探针日志，设恰当等待时间并分辨单次异常和持续故障。

<a id="topic-6"></a>

### 6. DCGM Exporter

如果 Node Exporter 帮你听懂机器这个层次，DCGM Exporter 则把 NVIDIA GPU 的工作量、显存和硬件状态变成数字。确认宿主设备可见、DCGM 或驱动能采，再查 exporter 的 `/metrics`。GPU 的活动百分比、帧缓冲区使用和功能字段可能由于设备型号或粒度支持而不同。配置文件里写了指标名，也需要现场看它是否成功返回并核对单位。

例子是母卡显存 40 GiB，某个切片只分到 10 GiB。一条样本报告切片已使用 8 GiB，用母卡 40 GiB 做分母会显示 20%，该切片其实约 80% 满。若一次把母卡和所有实例求和还会重复统计。面板应明确聚合单位和设备 UUID，记录无法采集的卡，避免将不支持、权限错误或无样本画成零。若 GPU 空闲且请求队列很长，同时检查设备到 Pod 的分配映射、初始化和输入准备。核对设备在重启前后的身份标签，避免将换卡误认为同一卡指标重置。

DCGM Exporter 输出设备、显存、温度、功耗和某些 profiling 指标。不同 GPU、驱动、MIG 配置与采集字段清单会改变可用指标。先检查目标 `/metrics` 是否包含预期字段，读 `# HELP`、`# TYPE` 确认单位和类型，再让仪表板查询。统一设备 UUID、节点和实例标识，短小 GPU 序号可能随环境改变。

实例级与物理卡级不能直接相加。MIG 下区分母卡 UUID、实例标识与设备粒度。在共享情况下，设备级 GPU 利用率通常不能直接按 Pod 标签还原各租户占比。分配量来自调度和设备映射，设备使用率来自采样，两者一起才能判断已分配空闲。

<a id="topic-7"></a>

### 7. Alertmanager

阈值超过并不等于值班者已收到消息。Prometheus 评估规则，连续满足 `for` 后发出告警；Alertmanager 根据标签将它送到接收方。用一个两分钟的例子理解。规则每 30 秒评价一次，12:00:30 首次超过，12:01:30 若恢复则不应触发，之后再超从新的时刻开始算。如果一直超过，到约 12:02:30 才进入 firing，接收端还可能等待一会儿聚合。采集、评估、转发每层都带时间。

遇到人没收到消息时先确认规则当前是 pending、firing 还是消失，再看接收组里的匹配、静默、抑制和 HTTP 反馈。告警风暴中应按共同根因归组，比如同一 GPU 节点不可用，不必给每个训练 Pod 同时发独立页面。设一个恢复例子，验证持续故障会触发、计划静默会自动到期、恢复后能送 resolved。低流量和“指标消失”需单独做回放样本。定期给每个值班渠道发送已标记的测试通知，确认最终有人收到。

Prometheus 负责表达式和 `for` 稳定窗口，Alertmanager 负责路由、分组、抑制、静默和发送。告警标签应确定接收人和故障归属，例如集群、服务、严重级别；注解放现象阈值、面板和排障链接。避免把变化的数值放在标识标签中，以免产生每次评估不同的告警指纹。

| 功能 | 用法 | 复测 |
| --- | --- | --- |
| 分组 | 按集群与服务聚合多实例故障 | 一次服务故障形成一组合并通知 |
| 抑制 | 节点不可用时抑制同一节点子告警 | 核对 equal 标签与恢复路径 |
| 静默 | 有时间范围地屏蔽计划维护 | 检查范围、到期和记录 |
| 路由 | 由 team/severity 匹配值班组 | 用测试接收器验证正例、反例与 fallback |

策略从用户影响开始，再用资源告警定位。低流量服务要考虑分母与触发样本量。部署告警时演练 pending → firing → resolved，核对通知直到实际收件渠道。

<a id="topic-8"></a>

### 8. Loki 日志系统

日志是某个事件发生时留下的句子或 JSON，内容比指标丰富，体量也更大。Loki 先用标签定位若干段来源相同的日志，再按文本或结构化字段筛。把 cluster、namespace、service 作为较稳定的分类。一次用户请求的 ID 则适合留在日志内容里，查询时先限定服务和时间再过滤这条请求，方便保留大量请求而不创建大量新流。

例如连续 100 万个请求有各自的 ID。如果把 ID 做流标签，理论上可能接近 100 万条独立流，检索与存储都承压。若日志查不到，先找一个确定出现过的简单文本，再确认时间戳、服务标签、JSON 解析、采集端积压和保留策略。排查流中断可记录已送出的 token 数、取消来源与错误短码。对 prompt 或鉴权值不能照搬原文到日志；在应用和采集路径两处考虑脱敏，并保留适合追溯的关联字段。

Loki 以流标签定位日志，再在目标流内筛选或解析字段。服务、环境、集群和命名空间适合按实际基数选标签。追踪用 trace ID、请求 ID 或 Job UID 放结构化日志字段或受支持的 structured metadata；流标签使用高基数值会增加索引和小块开销。

~~~logql
{environment="prod", service="inference-api"} | json | trace_id="demo-trace"
~~~

先在同一时间范围缩小到服务，再定位某条请求。检查日志完整性时关注采集器缓冲区、退避、丢弃和多行堆栈解析。采集端在入库前移除鉴权头、用户 prompt 和模型输出敏感字段。故障时记录带上下文的结构化摘要，例如阶段、可重试原因和 trace ID。

<a id="topic-9"></a>

### 9. OpenTelemetry

一次请求经过两个以上进程时，多个节点日志的行号和时间很难直接拼接。OpenTelemetry 提供跨服务观测的数据和接口规范。Trace 表示一条请求的整体旅程，span 表示旅程的一段。每个进程在请求头或消息里传递同一个 trace 标识以及父段上下文，下游再记录自己的 span。Collector 可以批量接收并将指标、日志、追踪转给后端。可以先手画一条调用链，再练习从某个点开整条 trace。

示例是客户端看见总耗时 360 ms。trace 显示等待 220 ms、模型计算 90 ms、其余在入口和网络，优先查队列。若网关 span 有、模型 span 没有，检查上下文有没有跨 HTTP/队列传递、采样决策与 Collector 有没有丢弃。不要直接把缺 span 当成某个服务从未运行。采样率上调能看见更多细节，也会增加开销。对异常慢的请求保留更多样本时，同时监控采样和导出健康，防止故障期间刚好丢掉证据。

用 trace 贯穿 gateway → tokenizer → queue → inference → stream。上下文通常通过 W3C Trace Context 头传播。跨队列将上下文显式携带并恢复，多上游聚合或异步后台工作可考虑 span link。规范 service.name、deployment environment 和地域等资源属性，避免实例重建后失去查询维度。

Collector 接收、处理和转发 OTLP。启用 batching、内存限制与有界队列，监控 rejected、dropped 和 export errors 等信号。头部采样入口低成本，可能遗漏后续慢请求。尾部采样能依据完整结果保留错误和慢请求，要求相关 span 汇集，并留出等待与存储资源。分布式推理通常选择低比例正常请求加高比例异常慢请求，结合指标日志独立核对漏采与积压。

<a id="practice"></a>

## 实践 · 用一个错误实例验证诊断路径

先用 `docker version` 确认客户端和服务端可用。创建一个空目录，在 WSL2 Bash 中保存以下三个文件。镜像标签用于实验，正式报告记录实际镜像摘要。

`exporter.py`

~~~python
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

counter = 0

class DemoHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/notify":
            self.send_error(404)
            return
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 64 * 1024:
            self.send_error(413)
            return
        document = json.loads(self.rfile.read(size))
        self.log_message("notification status=%s alerts=%s",
                         document.get("status"), len(document.get("alerts", [])))
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        global counter
        if self.path != "/metrics":
            self.send_error(404)
            return

        counter += 10
        mode = Path("/lab/mode").read_text(encoding="utf-8-sig").strip()
        if mode == "broken":
            self.send_error(503, "simulated scrape failure")
            return

        data = "\n".join([
            "# TYPE lab_work_total counter",
            f'lab_work_total{{service="lab"}} {counter}',
            "# TYPE lab_queue_depth gauge",
            f'lab_queue_depth{{service="lab"}} {12 if mode == "busy" else 0}',
            "",
        ]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

ThreadingHTTPServer(("0.0.0.0", 8000), DemoHandler).serve_forever()
~~~

`prometheus.yml`

~~~yaml
global:
  scrape_interval: 5s
  evaluation_interval: 5s

rule_files:
  - /lab/alerts.yml

scrape_configs:
  - job_name: lab
    static_configs:
      - targets: ['obs-exporter:8000']
~~~

`alerts.yml`

~~~yaml
groups:
  - name: lab
    rules:
      - alert: LabScrapeDown
        expr: up{job="lab"} == 0
        for: 15s
        labels:
          severity: warning
        annotations:
          summary: "The lab target is failing scrapes"
      - alert: LabQueueHigh
        expr: lab_queue_depth{job="lab"} > 5
        for: 10s
        labels:
          severity: warning
        annotations:
          summary: "Lab queue depth above five"
~~~

启动隔离网络和两个容器，Prometheus 页面只向本机回环地址发布。

~~~bash
printf 'ready\n' > mode
docker network create ai-infra-obs-lab
docker run --rm -d --name obs-exporter --network ai-infra-obs-lab \
  --mount "type=bind,src=$PWD,dst=/lab,readonly" \
  python:3.12-slim python /lab/exporter.py

docker run --rm -d --name obs-prom --network ai-infra-obs-lab \
  --mount "type=bind,src=$PWD,dst=/lab,readonly" \
  -p 127.0.0.1:18915:9090 \
  prom/prometheus:v3.5.0 --config.file=/lab/prometheus.yml

docker exec obs-prom /bin/promtool check config /lab/prometheus.yml
curl -sS http://127.0.0.1:18915/-/ready
curl -GsS http://127.0.0.1:18915/api/v1/query \
  --data-urlencode 'query=up{job="lab"}'
~~~

运行至少三个抓取周期后，打开 `http://127.0.0.1:18915/targets` 和 `/alerts`，也可调用 `/api/v1/alerts`。此处实验验证规则状态，接收器可随后用自行管理的 Alertmanager 测试环境配置。每步保存快照。

| 操作 | 等待并观察 | 解释 |
| --- | --- | --- |
| `printf 'ready\n' > mode` | 若干抓取后 up=1，队列深度 0，rate 约为 2/s | 样本采集正常；估算会随采样时间略波动 |
| `printf 'busy\n' > mode` | up=1，队列深度 12，更新两个以上规则周期后 QueueHigh firing | 采集成功，应用指标超过阈值 |
| `printf 'broken\n' > mode` | up=0，Targets 记 HTTP 503，ScrapeDown pending 后 firing | 已发现目标仍在，Exporter 返回抓取错误 |
| 恢复为 ready | 观察 up=1，两条告警清除 | 核对应用指标与抓取指标一起恢复 |

失败抓取时，原始业务值可能变为无样本，已触发的 QueueHigh 也可能随表达式返回空而清除。记录这是采集异常造成的可见性变化。另试 `docker stop obs-exporter`，对比 DNS 或连接错误与 HTTP 503；静态目标仍配置在 Prometheus 内。首次执行若端口冲突，改映射左侧并同步更新 curl。

### 扩展实验 · 验证通知路由与恢复消息

先确保 exporter 正在运行。保存以下文件为 `alertmanager.yml`，练习通知只进入同一实验网络中的本地接收器。

~~~yaml
route:
  receiver: lab-receiver
  group_by: [alertname]
  group_wait: 2s
  group_interval: 10s
  repeat_interval: 1m

receivers:
  - name: lab-receiver
    webhook_configs:
      - url: http://obs-exporter:8000/notify
        send_resolved: true
~~~

在 `prometheus.yml` 顶层添加 Alertmanager 目标。

~~~yaml
alerting:
  alertmanagers:
    - static_configs:
        - targets: ['obs-alertmanager:9093']
~~~

~~~bash
docker run --rm -d --name obs-alertmanager --network ai-infra-obs-lab +  --mount "type=bind,src=$PWD,dst=/lab,readonly" +  prom/alertmanager:v0.28.1 --config.file=/lab/alertmanager.yml +  --storage.path=/alertmanager
docker stop obs-prom
docker run --rm -d --name obs-prom --network ai-infra-obs-lab +  --mount "type=bind,src=$PWD,dst=/lab,readonly" +  -p 127.0.0.1:18915:9090 +  prom/prometheus:v3.5.0 --config.file=/lab/prometheus.yml
curl -sS http://127.0.0.1:18915/api/v1/alertmanagers
printf 'busy\n' > mode
~~~

先确认 API 返回活动 Alertmanager，再等告警进入 firing 和发送窗口。使用 `docker logs --tail 40 obs-exporter`，应看到 `notification status=firing`。将 mode 恢复为 ready，等待同分组通知更新，预期出现 `status=resolved`。如果规则已 firing 但接收端没消息，核对 Alertmanager 活动目标、group wait、网络、路由匹配和接收端的 HTTP 返回。实验用同一出口模拟指标和通知，生产中应让通知链可独立于故障目标工作。

~~~bash
docker stop obs-prom
# 运行了通知扩展时，先停 Alertmanager
docker stop obs-alertmanager
# 若 exporter 尚在运行，执行下一条
docker stop obs-exporter
docker network rm ai-infra-obs-lab
~~~

## 生产演练 · 先测试规则，再切换值班通知

采集失败可能让故障告警消失。给请求延迟规则编写一个稳定的回放样本，再用独立的服务清单覆盖“目标从发现中消失”。服务清单由发布平台或独立探针提供，生命周期和拉取目标分开。实验用与环境匹配的 `promtool`，无需运行 Prometheus 服务器。

在空目录保存 `rules.yml`。500 ms 快速请求占比的 recording rule 按服务做桶速率与总速率之比。当前示例由持续 2 分钟且有有效低比例时通知。生产的低流量抑制可叠加最小事件数，分母为零时保持无有效比例。

~~~yaml
groups:
  - name: inference_sli
    interval: 1m
    rules:
      - record: lab_service:fast_request_ratio
        expr: |
          sum by (service) (rate(lab_request_duration_seconds_bucket{le="0.5"}[2m]))
          /
          sum by (service) (rate(lab_request_duration_seconds_count[2m]))
      - alert: LabLatencyBudget
        expr: lab_service:fast_request_ratio < 0.95
        for: 2m
        labels:
          severity: warning
      - alert: LabTargetBlind
        expr: |
          (lab_service_expected == 1)
          unless on (service)
          (max by (service) (up{job="stream"}) > 0)
        for: 2m
        labels:
          severity: warning
~~~

保存 `rules.test.yml`。第一组每分钟完成 40 请求，其中 20 个在 0.5 秒内完成。第二组从正常到不可抓取，再将抓取序列标记 stale，模拟服务发现丢失。第三组给一个健康副本，验证“至少有一个指标来源”的定义。它不覆盖局部采集缺口；副本覆盖率需另按实例做期望计数。

~~~yaml
rule_files:
  - rules.yml

evaluation_interval: 1m

tests:
  - name: crossed-latency-threshold
    interval: 1m
    input_series:
      - series: 'lab_request_duration_seconds_bucket{service="lab",instance="a",le="0.5"}'
        values: '0+20x5'
      - series: 'lab_request_duration_seconds_count{service="lab",instance="a"}'
        values: '0+40x5'
    promql_expr_test:
      - expr: lab_service:fast_request_ratio
        eval_time: 4m
        exp_samples:
          - labels: 'lab_service:fast_request_ratio{service="lab"}'
            value: 0.5
    alert_rule_test:
      - eval_time: 4m
        alertname: LabLatencyBudget
        exp_alerts:
          - exp_labels:
              service: lab
              severity: warning

  - name: missing-target-still-pages
    interval: 1m
    input_series:
      - series: 'lab_service_expected{service="lab"}'
        values: '1+0x6'
      - series: 'up{job="stream",service="lab",instance="a"}'
        values: '1 0 stale _ _ _ _'
    alert_rule_test:
      - eval_time: 2m
        alertname: LabTargetBlind
        exp_alerts: []
      - eval_time: 4m
        alertname: LabTargetBlind
        exp_alerts:
          - exp_labels:
              service: lab
              severity: warning

  - name: another-target-stays-up
    interval: 1m
    input_series:
      - series: 'lab_service_expected{service="lab"}'
        values: '1+0x6'
      - series: 'up{job="stream",service="lab",instance="a"}'
        values: '1 0 stale _ _ _ _'
      - series: 'up{job="stream",service="lab",instance="b"}'
        values: '1+0x6'
    alert_rule_test:
      - eval_time: 4m
        alertname: LabTargetBlind
        exp_alerts: []
~~~

~~~bash
promtool check rules rules.yml
promtool test rules rules.test.yml
~~~

预期全部通过。可故意把 `unless` 检查换成 `up == 0`，目标已 stale 后测试应无法产生预期告警，恢复正确表达式再通过。若报警时刻与推断不同，核对规则组评估刻度、首批样本能否算出 rate、`for` 从哪次有效评估开始。若生产使用经典直方图，确认所有实例都有同一标签维度与 `le="0.5"` 的桶。

| 发布门槛 | 证据与回退 |
| --- | --- |
| 告警与实际用户影响一致 | 将新规则送到测试接收器，覆盖延迟、指标缺失、恢复，保存一组预期时间线 |
| 服务标识与通知路由一致 | 对比独立服务清单、scrape 标签和路由接收人；服务上线与下线时确认清单增删 |
| 副本更换未产生大规模误报 | 保持旧通知配置，同时观测新规则一个最长比较窗。持续漏报或通知暴增时撤回路由规则与录制规则改动 |

单元测试不会发实际通知，运行完保留两个 YAML 与输出即可。若已在隔离环境接收过通知，移除测试路由和运行实例，再确认真实值班路由仍工作。[Prometheus 规则单元测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)

## 分层自测 · 让一个故障进入值班流程

- **入门** 实验里 `mode=busy` 后队列为 12、`up=1`。解释为什么这次是业务异常。答案思路是目标能被正常抓取，应用报出的队列超过阈值；切到 broken 后看 HTTP 503，现象换成抓取通路失败。
- **进阶** 用测试样本模拟第 1 次评估发现异常，第 2 次正常，第 3 次异常，说明连续窗口如何重算。继续让目标消失，比较 `up == 0` 与独立期望列表。答案思路是 false 或缺失会影响持续评估，旧目标不再被发现时要用外部预期补足视野。
- **生产** 两个区共用一个服务名称，值班收到高延迟却看不出哪个区。设计面板、告警分组和 trace 追索。答案思路先保留区域维度和样本量，通知归到实际负责团队，再用服务、区和时间关联日志与追踪。用一轮模拟故障证明路由正确。

<a id="review"></a>

## 面试案例与验收

- **P95 从 300 ms 到 1.8 s，但监控看不到 5xx。** 先从客户端 SLI 和请求量看真实影响，排除采集丢失与超时未计入。按路由和长度聚合直方图，分别看存量与新版本。跟踪一条慢请求拆队列、执行和输出，检查是否是负载增加、长请求或基础设施抖动。
- **平台新增租户和模型，Prometheus 内存失控。** 用时间序列状态接口定位大指标与标签维度，按标签笛卡尔积估算，先在采集端去掉请求 ID 等非聚合维度，检查重标签和 scrape 配置，再处理历史留存与 remote write。保留按 trace 定位的出口并量化资源回收。
- **升级后整个服务没指标，规则却显示无告警。** 先看 targets 和预期目标清单，再检查 service discovery、TLS、抓取响应和样本。发布期检查 absent 或期望/观测差异，为监控系统本身设置外部探测。
- [ ] 保存 1 个采集告警与 1 个业务告警从触发到恢复的证据。
- [ ] 写一个按服务聚合的分位表达式，并说明桶边界与低流量对读数的影响。
- [ ] 给一次事故画出指标、结构化日志和 trace 三者的关联路径，写明观察时钟和部署版本。

## 官方参考

- [Prometheus 指标类型](https://prometheus.io/docs/concepts/metric_types/)
- [PromQL 函数](https://prometheus.io/docs/prometheus/latest/querying/functions/)
- [Prometheus 直方图实践](https://prometheus.io/docs/practices/histograms/)
- [Alertmanager 配置](https://prometheus.io/docs/alerting/latest/configuration/)
- [kube-state-metrics 指标文档](https://github.com/kubernetes/kube-state-metrics/tree/main/docs)
- [NVIDIA DCGM Exporter](https://docs.nvidia.com/datacenter/dcgm/latest/gpu-telemetry/dcgm-exporter.html)
- [Loki 标签基数](https://grafana.com/docs/loki/latest/get-started/labels/cardinality/)
- [OpenTelemetry 采样](https://opentelemetry.io/docs/concepts/sampling/)
