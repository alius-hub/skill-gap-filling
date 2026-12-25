# 14 大模型推理服务

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./13_Training_Platform.md) · [下一章](./15_Observability.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [面试案例与验收](#review)

<details>
<summary>展开本章 15 个知识点</summary>

- [1. Transformer 基本原理](#topic-1)
- [2. LLM 推理过程](#topic-2)
- [3. Prefill / Decode](#topic-3)
- [4. KV Cache](#topic-4)
- [5. Continuous Batching](#topic-5)
- [6. PagedAttention](#topic-6)
- [7. 模型量化](#topic-7)
- [8. vLLM](#topic-8)
- [9. SGLang](#topic-9)
- [10. KServe](#topic-10)
- [11. OpenAI 兼容 API](#topic-11)
- [12. 多模型部署](#topic-12)
- [13. 推理服务自动扩缩容](#topic-13)
- [14. 推理性能压测](#topic-14)
- [15. TTFT、TPOT、吞吐量与延迟分析](#topic-15)

</details>

**做一个手算例子再看模型。** token 是分词器切出的文本单位，可能是一段词、一个字或更小的片段。若输入被切成 20 个 token，模型又生成 5 个，就有 20 个输入单位和 5 个输出单位。用户可能在第 1 个生成单位时就看见内容，在第 5 个之后才收到完整回答。因此要同时记录首个内容的等待时间和请求总时长。

**学习目标** 从一个请求的生命周期推导算力、显存和排队瓶颈，为给定服务目标做容量与发布决策，并用压测证实改动。实验 A 使用 Python 标准库在 CPU 上复现流式时序和失败。实验 B 需要一台已有受支持运行环境的推理服务器。

**读法** 先对照 [第一课](./starter/README.md) 的 `/predict?batch=5`。那次是一趟计算、一个 JSON 结果。本章的文本服务通常要连续做许多轮计算，再把结果分段发回。第一次读 1～3、11、15 节，接着做实践 A，亲眼分辨首个内容、完整结束和断流。能解释这三件事后，再读 4～10 节，画出显存和调度图。最后把实践 C 的负载回放和实践 B 的真实引擎记录放到同一张评审表。只有实践 B 对模型质量和真实 GPU 性能给出证据。

## 核心知识

<a id="topic-1"></a>

### 1. Transformer 基本原理

把第一课中的直线函数换成一个接收单词序列的函数。例如给“他把书放回书架，因为它”，模型要推断下一个片段。分词器可能把中文词拆为一个或多个 token，即模型词表中的编号。编号 405 和 406 的大小关系与文本含义无关。向量是一串允许计算和学习的数，embedding 将每个编号变成向量。注意力让当前位置按相似度从先前位置取部分信息，前馈层再加工该位置的表示。所有层反复做这件事，最后得到每个候选编号的分数。

例如只保留两个候选“很”和“在”，简化得分为 3、1，做 softmax 后前者约为 88%。生产模型还会有其余词表项参与归一化。这些分数来自模型参数和上下文。排查重复、乱码或指令格式失灵时，先记录真正进模型的 token IDs、角色分隔符和结束符；同一权重配错分词器仍可完成计算，但输出含义可能完全变样。只有确认输入一致后，才比较内核精度与权重量化。

以 decoder-only 模型为例。分词器将文本变成 token ID，embedding 查出向量。每个 block 通常包含 attention 和 MLP，加上残差与归一化。attention 中 Q 表示当前位置查询，K/V 表示用于匹配和聚合的上下文。因果掩码只让 token 读取当前及之前的位置。模型最后投影到词表 logits。

MHA 的 query 头与 KV 头数量一致。GQA 从多个 query 头共享一组 KV 头，MQA 进一步共享到单个 KV 头。用模型配置的 KV 头数估算常规 KV cache。位置编码会影响模型对长度和顺序的理解，修改上下文上限前核对模型配置和评测结果；引擎允许分配更多 token 后，仍需验证长文本质量。

复习时画出 `[序列, 隐藏维] → Q/K/V → attention 输出 → MLP → logits`。能从结构解释为什么预填充可并行处理不同位置，以及为什么自回归生成存在跨 token 的顺序依赖。对模型变体先确认是否采用滑动窗口或其他注意力实现，再套用显存与复杂度公式。

<a id="topic-2"></a>

### 2. LLM 推理过程

把用户输入“用两个词评价天气”提交给服务。入口先准备隐藏的角色标记和模型模板，计数可能从用户文本的 7 个 token 变成模型输入的 24 个。模型选出第一个输出“晴朗”后，这个输出参与下一轮预测。最后可能因遇到终止符而正常结束，也可能抵达用户设置的 8 token 上限。接口应让调用者区分两种结束。流式模式可以先看前半句，模型仍在后面计算；用户取消后，服务应停止无益计算并回收该请求的状态。

用数字分解一次调用。网关和分词耗时 30 ms，排队 150 ms，首轮模型耗时 70 ms，第一段传输 20 ms，则客户端首内容约 270 ms。只有第二项增长时，改模型架构代价大又可能无效。若响应句子与预想不同，先固定模型、输入模板和生成设置，用短输入对照；若只是响应慢，就保留同一提示，以请求 ID 合并等待、执行、发送三段证据，确认问题发生在内容路径还是时序路径。

服务路径通常为鉴权和限额 → 构造对话模板 → tokenize → 引擎队列 → Prefill → 多轮 Decode → detokenize → 流式输出或组装响应。先在入口校验输入和请求的最大生成长度，把两者相加与模型上下文预算比较。模板会添加角色和控制 token，单看原始文字长度会低估成品输入。

调试输出时记录模型修订、分词器版本、chat template、temperature、top-p、最大输出 token 和终止条件。用固定输入比较流式与非流式结果，检查 finish reason。CPU 分词饱和、代理缓冲、网络慢读以及引擎排队都可能让 GPU 闲着而客户端很慢。超时和取消应传入引擎，配合活跃请求数和 KV 使用率验证资源已释放。

<a id="topic-3"></a>

### 3. Prefill / Decode

先想象用键盘输入 500 个已有字，再让系统逐字写出 20 个新字。读取已有文本时，位置及前后关系已经给定，一次可以处理许多位置；生成时，第 2 个新位置要等第 1 个选出来。两阶段共同占一张 GPU 时，进入一条大输入可能占用执行轮次，于是短请求也隔很久才收到新字。原有请求的输出抖动和新请求的首字变慢可能同时发生。

把实验拆成两组，保持一组 16 个活跃请求、每条输出 64 token。A 用 256 token 输入，B 用 4,096 token 输入。然后固定输入，单独比较输出 64 与 256。再混合长输入和短请求，看短请求是否退化。首 token 变慢且 GPU 工作量与预填充一起增长，可试分块或把超长输入分池；输出变慢且显存访存量上升，应先检查历史长度和活跃序列。分离两阶段会引入 KV 传输和两个资源池，只有流量、拓扑与整体 goodput 都支持时才上线。

Prefill 为整个输入计算各层状态，首 token 还取决于入口、排队与输出传输。长输入通常让预填充成本增加更快，对于全注意力，注意力部分的工作量随输入长度呈二次增长。实际瓶颈还取决于模型层、内核、批量和窗口实现。Decode 每轮为活跃序列推进位置，需读取模型权重及历史 KV。较小批量下常受内存带宽影响，随 batch 和上下文变化要重新测量。

| 观察 | 验证方法 | 假设成立后的调整 |
| --- | --- | --- |
| 长输入多时 TTFT 和 decode 延迟同时抬高 | 以长度分桶并比较排队时长、每轮 batch 和 token 间隙 | 调小 prefill 分块或给长输入独立服务池，重新测吞吐与 TTFT |
| TTFT 正常，输出速率随历史长度下降 | 固定并发和输出长度，正交改变输入长度 | 检查 KV 读取与并发预算 |
| 引擎 TTFT 正常，客户端首个内容块慢 | 对比网关与直连时间、首个 SSE 内容的时间 | 检查代理缓冲、压缩和客户端读取 |

提高 batch 通常可让每轮权重读取服务更多请求，也可能增加单次计算和队列等待。按延迟目标找合适的负载点。只有规模和硬件合适、跨节点 KV 传输开销可控时，才评估 Prefill/Decode 分离。

<a id="topic-4"></a>

### 4. KV Cache

如果每次多生成一个字都重新处理整段旧文本，会反复计算旧位置的键和值。推理服务将这些中间值暂存在高速设备内存，后续只补新位置。这个状态属于一次会话中的一个请求，在请求完成或取消后可回收。模型文件大小通常不会随同时在线人数变化，活跃请求持有的缓存却会增加。判断哪类内存占满，对应的修复不同。

用下方的 96 KiB/token 例子手算。A 的 1,000 token 输入和 100 token 输出共约 103 MiB；B 的 4,000 token 输入和 100 token 输出共约 384 MiB。相同并发里多几条 B 就可能用完显存。将每卡可用缓存除以原型的每 token 成本，是初算；实际还会有对齐、排队、分片、复用和引擎工作区。看到设备 90% 显存长期占用但请求很少时，先查 KV 池是否预分配；看到随请求增长的抢占与等待，才按活跃 token 压力调低预算或增加副本。

无分片、常规 GQA、完整注意力下，单 token 逻辑用量约为 `2 × 层数 × KV 头数 × 头维 × 每元素字节`。24 层、8 KV 头、头维 128、BF16 得到 `98,304 B = 96 KiB/token`。单序列 4096 token 约 384 MiB，16 条各 4096 token 约 6 GiB。还要计入 block 取整、引擎工作区、CUDA 图、激活和运行时预留。TP 下用引擎实际本地 KV 头数计算，有的布局会复制部分 KV 头。

工程上分开算权重、缓存、峰值工作区。一个 7B BF16 模型仅权重就约 14 GB，即约 13.04 GiB。把该模型与前述 6 GiB cache 放到 24 GiB 卡上，并发上限取决于测得的剩余内存和请求分布。若应用只允许 3 GiB 可用 KV，则逻辑预算约 32,768 token，可容纳约 8 条满 4096 token 序列，实际还要留出碎片和峰值裕度。用请求长度 P50/P95 与最大值分别估算，不从均值推最坏情形。

缓存使用率高时观察 waiting、preemption 和 OOM 是否同步增加。在固定权重与请求分布下，分别减小上下文上限、最大并发数和每轮 token 数，每次只改一个变量。显存空闲值还可能包含被引擎预留但未填充的池，设备读数与缓存占用率分开看。

<a id="topic-5"></a>

### 5. Continuous Batching

在第一课中同时给三次独立计算，可以等整组完成再启动下一组。在生成服务中，短请求可能写完 2 个 token 就结束，另一条还有 100 个。将 CPU 客户端一次发十个请求的并发数与 GPU 每一步实际整理的 batch 区分开。继续留着已完成请求的槽位会浪费容量，连续批处理允许每一轮重新选择哪些请求可以一起推进。这个判断还受当轮总 token 数和剩余显存限制。

假设短请求已有四条在生成。队列又来一条 2,000 token 长输入。如果允许它一轮全部预填充，短请求的下一次生成可能推迟；将长输入分成多个较小块，能让短请求继续流出，却可能拉长长输入的 TTFT。比较候选设置时画每轮的 decode 序列数和 prefill token 数，同时检查短输入 P95、长输入 P95 和拒绝率。吞吐变好但指定客户群尾延迟超限时，需要按长度设策略或资源池，再做同到达率复测。

静态 batch 往往要等整批完成才换入下一批。连续批处理每个调度迭代可移除终止请求、纳入新请求，根据已激活序列数和每轮 token 额度选择工作。运行一轮不再要求所有请求长度相同。

设并发槽位为 3。A、B、C 分别还需 2、5、7 步，第 2 步结束后腾出的槽可以分给 D，D 无需等到第 7 步。实际引擎还会考虑 KV block 和输入处理成本。长 prefill 挤占每轮 token 额度时，短 decode 仍可能表现出 token 抖动。将输入长度、输出长度和实时入场速率加入压测，观察 P99 token 间隔、请求拒绝与整批吞吐。

<a id="topic-6"></a>

### 6. PagedAttention

一条请求可能先占 16 个位置，生成到第 17 个时再多占一块。分页将请求眼里的连续位置与设备实际地址分开，让一个请求使用第 3 块、第 11 块等任意空闲块；读取时通过块表按逻辑顺序找数据。释放请求时回收归它使用、且已无共享引用的块。这样并发请求增长方向不同也可以继续管理，无需每条事先留出最大上下文的连续空间。

用 16 token 一块估算。10 条各有 17 个 token 的请求需要 20 块，一共预留 320 个位置，内容只有 170 个，尾块还空 150 个。若都为 32 token，请求数和块数不变，占用比例却不同。压测中请求分布越短，尾块占比越值得量化。若共享长系统提示得到命中，可能减少重复预填充，仍需检查活跃序列怎样引用共享块。分页解决分配布局，前缀缓存解决重复计算，两者的配置与收益分别测量。[vLLM 前缀缓存设计](https://docs.vllm.ai/en/stable/design/prefix_caching/)

引擎用块表把逻辑 KV 顺序映射到物理块。请求增长时增量分配，结束后回收；支持前缀复用的实现会额外维护共享和引用计数。若块含 16 token，17 token 需要两个块，尾部占用余量为 15 token。对大量短请求，尾部余量影响有效容量。

注意区分 paged 存储与 prefix cache。前者处理布局与碎片，后者利用相同前缀的已有计算。共享前缀按模型版本与相关配置建立缓存边界。多租户服务评估缓存跨租户共享和可观察时序差异，优先使用引擎支持的隔离策略。验收时同时测缓存命中、实际 KV 占用与每个租户的尾延迟。

<a id="topic-7"></a>

### 7. 模型量化

把 32 位浮点缩成 8 位或 4 位，直观上类似用较少数字描述原来的细节，存储和读取的字节会少一些。量化通常按张量、通道或组存比例信息，把若干低精度值按规则还原或用专用内核计算。若上下文内有数值特别大的通道，简单用一个比例可能牺牲小值精度。权重、激活和缓存使用的位宽应分开写。只改权重位宽，也不会让所有运行时内存同等下降。

例如原模型权重 14 GB，纯位宽计算的 INT4 约 3.5 GB，实际制品大于这个估计并可能含不同精度层。若候选在同设备上可让吞吐从 100 到 130 token/s，但长文问答通过率从 92% 降到 84%，先按发布要求决定能否接受该质量损失。排错从同一模型、同一 tokenizer、相同请求与输出长度开始。未加速时核对硬件是否使用预期内核、解量化开销是否抵消收益，以及瓶颈是否实际在较大的 KV。

权重量化减少参数读取和容量开销，激活量化与 KV cache 量化影响不同路径。以 INT4 原始位宽估算，7B 参数约 3.5 GB，实际还有 scale、分组元数据，以及较高精度的部分层。即便权重变小，KV 使用原精度时长上下文容量仍由 cache 决定。

| 方案 | 首先核对 | 验证指标 |
| --- | --- | --- |
| FP16 / BF16 | GPU、模型与内核支持 | 显存峰值、稳定吞吐、基线质量 |
| GPTQ / AWQ 等权重量化 | 模型产物格式、group size、加载器和 kernel | 相同 token 分布下改了多少 TTFT、输出速率和准确率 |
| FP8 或 KV 低精度 | 硬件支持、scale 策略、长上下文精度 | 峰值并发、长文问答、结构化输出成功率 |

先测等质量约束下的 SLO goodput，然后比较价格。记录模型、数据集、生成参数和内核版本，避免把输出内容变短带来的吞吐变化归因于量化。

<a id="topic-8"></a>

### 8. vLLM

一个本地函数能直接接收数据。vLLM 把收请求、分词、调度多个请求、运行模型和返回流包成可持续运行的引擎服务。初次使用只需完成一条短请求，用 `/v1/models` 确认客户端所填名称与服务公布名称。设置上下文限制时记清输入和预期输出共用的 token 预算。比如上限 1,024，模板处理后有 900 个输入 token，加 200 个输出 token 已超 76 个，应先选择截断、拒绝或缩短输出策略，不能依赖重试把同一请求变得可运行。

若健康页正常而生成请求不返回，从前到后查收到的模型名、分词长度、等待和运行请求数、完成或取消原因。单模型多副本能提高独立请求容量，张量并行是在多 GPU 上一起处理同一模型，两种方式都可增加总卡数但作用不同。模型单卡已可容纳时，比较多副本与张量并行各自的速度、故障影响和跨卡通信，再记录精确版本与参数。[vLLM 优化和调优](https://docs.vllm.ai/en/stable/configuration/optimization/)

把 vLLM 看成协议层、引擎调度层、GPU worker 与观测接口。启动前锁定包或镜像摘要、模型与分词器版本、驱动、CUDA 和硬件兼容。配置模型最大长度和显存预算后，先以一个短请求验证输出，再跑混合负载测量。

观察 `/health`、`/v1/models` 和 `/metrics`。记录引擎真实暴露的指标名、标签、单位和采样窗口，各版本可能不同。结合 waiting、running、缓存利用与 TTFT 判断饱和点。多卡 TP 优先比较同节点互联、每卡显存和一次 decode 的通信成本。GTX 1650 与生产常见的 A/H 系列在显存、精度和内核支持上差别很大，先按兼容矩阵核对，再决定是否用 CPU 或远端 GPU 验证。

<a id="topic-9"></a>

### 9. SGLang

SGLang 也把文本生成变成在线服务，并可以复用前面算过的 token 前缀。常见例子是所有请求都带同一份较长的系统提示，然后分别接问题 A、B、C。树状查找可按共同开头找到已有状态。文本看着相同的两个请求，也可能因客户 SDK 加了日期、角色模板不同或 tokenizer 变了，生成不同的前几个 token。复用命中基于引擎可识别的 token 前缀和当前缓存范围。

设计一个对照。A 组 100 次使用相同的 800-token 系统提示，B 组保留几乎相同的长度但开头就不同，其余长度和到达率固定。先记录冷运行，再重复，观察第二轮等待、首 token 与相关缓存统计。若横向扩容后性能下降，按副本对比命中率和冷启动比例。用前缀亲和路由可提高局部性，却可能令热门前缀压到单个副本；对照故障切换与负载偏斜后再应用。[SGLang 原始论文](https://arxiv.org/abs/2312.07104)

理解其请求调度、KV 前缀复用与服务接口。RadixAttention 类前缀管理利用共享 token 前缀提高命中，动态消息、分词器变化、请求顺序和缓存淘汰都可能降低命中。部署前按版本验证模型、精度和并行参数。

构造两组相同长度的请求。组 A 的长系统提示一致，组 B 在开头取不同文本，且确保分词长度等价。先用同样数据预热引擎，再对比组内第二次后的 TTFT、命中和吞吐。跨副本路由会切分缓存，比较随机路由与前缀亲和时加入负载偏斜和故障转移的数据。

<a id="topic-10"></a>

### 10. KServe

对照第一课把 Deployment 和 Service 写进 YAML。模型团队通常更想声明“发布模型 v3 到一个推理地址”，然后由平台控制器和运行时处理底层工作。KServe 提供这类声明接口，控制器把期望的模型配置转成可用服务所需的资源。要分清模型容器里真正执行推理的服务、平台调谐对象和网关路由，它们各自可能成功或失败。

假设对象创建成功，但 90 秒后用户仍收到 503。先读对象的 conditions 与 events，再看存储初始化是否完成、引擎是否能加载权重、后端是否 Ready、路由目标是否可达。若直连已就绪容器成功，网关失败，优先查路由或探针；若容器本身尚未加载完，改路由没有效果。平台升级前另起测试环境检查实际 CRD、运行模式、路由依赖和 GPU/SLO 要求，避免把某个安装模式的做法直接套到另一种。

KServe 提供声明式推理服务与运行时配置。经典部署通常围绕 `InferenceService`、ServingRuntime 或 ClusterServingRuntime 组织。某些版本的生成式部署还提供独立 `LLMInferenceService` 工作流。先核对集群实际安装的 CRD 和运行模式，再按对应文档选择接口。

~~~bash
kubectl api-resources --api-group=serving.kserve.io
kubectl get inferenceservices.serving.kserve.io -n <namespace>
kubectl describe inferenceservice <name> -n <namespace>
~~~

将模型下载、镜像拉起、引擎初始化、readiness、Gateway 路由和用户请求分别验收。Pod Ready 后还应检查路由已 Accepted、EndpointSlice 有就绪目标、代理没有缓冲响应。模型冷启动长时给 startupProbe 足够窗口，用 readiness 表示可接入新请求，为终止保留流式排空时间。

<a id="topic-11"></a>

### 11. OpenAI 兼容 API

可以把 API 当成客户端和服务商共同遵守的一张表，约定路径、字段和出错时怎么回复。第一课通过 query 参数填数字，这里通常在 JSON 的 `messages` 中提交角色和内容，再填一个对外模型名称。API 兼容意味着约定中已支持的交集可复用，工具调用、结构化输出、结束原因和计费字段仍需做表逐项验证。模型名不一致时先查服务实际公布的名称，减少把 404 或模型缺失误判成网络故障。

手工查看一次流时，可能先出现声明角色的帧，再出现三段内容，最后出现结束标记。收到角色帧时，用户尚未看到模型答案。HTTP 200 后断开的流也未必是成功，实践 A 有对应例子。客户端要在特定协议下确认结尾，区分空行、文本片段与 usage。代理做缓冲时可能把几段本来间隔 80 ms 的输出一起交还；分别从本机直连与经网关请求，记录首内容和相邻帧变化来验证。

从模型列表读取实际 served model 名称。对 `/v1/chat/completions` 分别验证非流式 JSON 与 SSE。流式解析要区分 SSE 帧、HTTP 传输块和 token。首个 role-only delta、注释、usage 和结束事件不属于首个内容 token。协议兼容性要明确到 streaming、tool calling、structured output、usage、错误类型及取消行为。

~~~bash
curl -sS http://127.0.0.1:8000/v1/models
curl -NsS --max-time 30 http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"demo","messages":[{"role":"user","content":"hello"}],"stream":true}'
~~~

第二条可直接请求实验 A。实际引擎需代入第一条返回的名称和已授权凭据。生产代理设置连接、首字节和读空闲三类超时，测试慢读、客户端断连、429 和部分响应。

<a id="topic-12"></a>

### 12. 多模型部署

平台可在地址 `/chat` 后面记录具体工件，例如 `model-A@rev17` 与镜像摘要。用户仍用同一地址，发布方能准确指出请求实际被哪个模型、哪个运行时接手。两个模型各用专属副本时，资源与受影响用户范围比较清楚。若大量冷门模型共用服务器，加载和卸载权重可减少空闲常驻；冷调用次数多时，存储带宽与显存周转会伤害尾延迟。

举一个估算。A 权重约 12 GiB，B 约 10 GiB，同卡总 24 GiB，看似还剩 2 GiB，实际仍要放两边的缓存、工作区，以及运行时预留，不能保证两者都能服务。灰度上线时统计每个模型候选各自的就绪、命中和用户错误。从 5% 流量开始转，若发现新版本的流完成比例低于阈值，切回仍保留的旧实例，停止给候选新流。记录排空时间以及旧版本当时有无可用容量。

先明确发布粒度。专属副本池有隔离和清晰 SLO，牺牲共享率。共享 GPU 或动态加载提高使用率，带来显存竞争、冷启动与故障影响范围扩大。多适配器可以复用基础权重，但应验证适配器加载、调度、隔离和回退。

模型路由绑定不可变模型修订、镜像摘要和配置，将请求的对外别名解析到具体版本。对每个版本保留功能集、资源预算和 SLO 指标。金丝雀先以短样例、长文和流式断连验证，分阶段增加流量；按模型版本比较拒绝率、质量、尾延迟及成本。回滚还需保留可用副本与热缓存窗口。

<a id="topic-13"></a>

### 13. 推理服务自动扩缩容

扩容是把本来处理 10 个请求的服务复制成更多可独立工作的实例，同时流量要能找到已经就绪的副本。自动扩容控制器按指标调整目标副本数，但 GPU 调度、下载权重和缓存预热都要时间。一个 Pending Pod 不能帮助消化队列。缩容也有代价，模型可能还在给用户流式输出，直接结束会制造失败。

例如当前四副本各能稳定处理 12 请求/s，保守容量 48 请求/s。15 秒内从 25 突发到 60 请求/s，而新副本加载需 90 秒，等阈值触发再启动已无法保护最早一批请求。可设计预留、入口排队上限、分租户限额和长流 drain。排障时把“期望数、已调度数、就绪数、正在收新连接数”放在同一时间轴。若期待扩容却只有目标数上升，查 GPU 配额、可用卡拓扑、镜像与权重下载。不要把未取得显卡的副本计入保护裕度。

容量按目标混合负载下每副本可持续 goodput 估算。若目标峰值 80 请求/秒，每副本在 10 请求/秒仍满足目标，基础需 8 副本。按故障时仍需承载满载和度量误差增加裕度。若一 GPU 节点承载两个副本且要求任意节点失效后仍承载峰值，至少安排 10 个副本并具备正确拓扑与剩余配额。

扩容依据可以组合等待时间、队列深度、每副本吞吐和缓存压力。GPU 利用率容易受不同长度与引擎行为影响，适合诊断。冷启动 6 分钟且流量 1 分钟内突增时，先保留预热容量或在入口削峰。缩容之前停止接收新请求，为已接入的 SSE 留出 drain 时间。确保申请 GPU 后排队未绑定的副本能被区分，避免扩容控制器反复堆 Pending。

<a id="topic-14"></a>

### 14. 推理性能压测

压测像给荷载逐步加码。先运行一次真实短输入验证功能，再固定模型和请求组合。想评估用户到达 8 请求/s 会发生什么，就按每秒 8 条尝试提交，之后的到达不依赖之前请求何时结束。只规定同时进行 8 条则会出现另一场实验，响应越慢，发压机下一次发出得越慢。因此两场实验要分别报清楚目标、实际提交和结束窗。

例如计划 30 秒每秒 20 条，共 600 条。客户端并发水位已满，只真正发出 400 条，发出的里面 360 条达标。若业务面对的是 600 个预定到达，不能用 360/400 说明整体有 90% 达标，先说明另外 200 条的去向并找发压瓶颈。测新版本时固定长度分布、重试、超时、负载模型和统计范围。若新模型恰好输出更短，看完成请求/s 和 token/s 时要一起给出实际输出长度与质量。

实验需记录模型版本、精度、GPU 型号、并行方式、上下文限制、引擎选项、流量模型和请求数据。闭环固定并发适合找饱和点，会因请求变慢自动降低发包速率。开环按指定到达率发包，可用于观察过载积压。压测客户机自身 CPU、连接数和网关位置也会影响结果。

| 步骤 | 建议记录 |
| --- | --- |
| 烟测 | 短和长输入都能完成，流式首块和结束正确 |
| 预热 | 模型编译或图捕获完成，冷启动数据单独保存 |
| 逐级负载 | 并发 1、4、8，或采用同一到达率序列，每档固定时间 |
| 过载与恢复 | 限流、超时、取消传播，等待队列恢复时间 |
| 长尾复测 | 长短输入混合、固定顺序或随机种子、至少多轮取样 |

各档同时记录发出量、完成量、成功量、错误率、P50/P95/P99 TTFT 和端到端、输出 token/s 与 goodput。长请求大量超时时，单独看成功样本的 P95 会出现选择性偏差。

<a id="topic-15"></a>

### 15. TTFT、TPOT、吞吐量与延迟分析

把一次流请求画成五个时间点。发送 t=0，首 token 200 ms，第 2 个 240 ms，第 3 个 320 ms，结束标记 350 ms。TTFT 是 200 ms，两个真实 token 间隔是 40 和 80 ms，按首末计算 TPOT 是 60 ms，E2E 是 350 ms。若客户端每帧刚好收到一个 token，才可以先用帧间隔代替本例中的 token 间隔。实际 SSE 帧可能包含 0 个或多个 token，分词器或引擎能给更可信的数量。

将指标放到一场 10 秒压测。100 个请求中完成 90 个，75 个满足 TTFT、TPOT 和 E2E 目标，分别得到 9 完成请求/s、7.5 达标请求/s，达标比例 75%。只统计 90 个成功样本得到的 P95 可能掩盖最慢的失败。样本数很少时，分位可能由一两次请求决定，应一起报告请求数和超时数。买卡之前先确认要提升的是首内容、流稳定、总量还是达标产出。换参数只改善均值时，检查长请求和拒绝样本，按用户目标判断是否值得上线。

| 指标 | 常用口径与陷阱 |
| --- | --- |
| TTFT | 从发出请求到首个有效输出 token。代理首字节和 role-only 帧通常早于该时点 |
| TPOT | 每个请求可按 `(末 token 时间 - 首 token 时间) / (输出数 - 1)`，单 token 单列。部分引擎暴露的口径不同，先核对 |
| ITL | 相邻输出 token 间隔的分布，可看单流抖动。帧可能包含多个 token |
| E2E | 从发出请求到业务完成，建议定义结束帧或正常 EOF，以同口径比较 |
| token 吞吐 | 指定观测窗中输出 token 总数除以墙钟秒，说明是否另统计输入 token |
| goodput | 满足 TTFT/TPOT/E2E 和成功条件的请求数除以窗长 |

首 token 为 0.4 s，末 token 为 2.4 s，21 个 token 得 TPOT 0.1 s。若 100 秒内请求成功 900 个，其中 800 个满足 SLO，成功吞吐为 9 请求/s，goodput 为 8 请求/s。用 goodput 比较策略时固定质量门槛、输入输出分布和 SLO。

<a id="practice"></a>

## 实践 A · CPU 流式时序与代理缓冲

在一个练习目录中保存为 `stream_lab.py`。服务仅绑定本机回环地址，以一个内容帧模拟一个 token。三个模式只用于复现时序。

~~~python
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:18814"
PORT = 18814

def frame(delta):
    payload = {"choices": [{"delta": delta}]}
    return ("data: " + json.dumps(payload) + "\n\n").encode()

DONE = b"data: [DONE]\n\n"

class Demo(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/v1/models":
            self.send_error(404)
            return
        body = json.dumps({"data": [{"id": "demo"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        modes = {"/v1/chat/completions", "/buffered", "/truncated"}
        if self.path not in modes:
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length > 4096:
            self.send_error(413)
            return
        self.rfile.read(length)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def emit(data):
            self.wfile.write(data)
            self.wfile.flush()

        frames = [frame({"content": word}) for word in ["one", " two", " three"]]
        try:
            emit(frame({"role": "assistant"}))
            time.sleep(0.20)
            if self.path == "/buffered":
                time.sleep(0.16)
                emit(b"".join(frames) + DONE)
                return
            for index, data in enumerate(frames):
                if index:
                    time.sleep(0.08)
                emit(data)
                if index == 0 and self.path == "/truncated":
                    return
            emit(DONE)
        except (BrokenPipeError, ConnectionResetError):
            self.log_message("client disconnected")

def probe(path):
    body = json.dumps({
        "model": "demo", "stream": True,
        "messages": [{"role": "user", "content": "hello"}],
    }).encode()
    req = Request(BASE + path, data=body, headers={"Content-Type": "application/json"})
    token_times = []
    done = False
    start = time.perf_counter()
    with urlopen(req, timeout=3) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                done = True
                break
            delta = json.loads(data)["choices"][0]["delta"]
            if delta.get("content"):
                token_times.append(time.perf_counter() - start)
    ttft = token_times[0] if token_times else None
    tpot = ((token_times[-1] - token_times[0]) / (len(token_times) - 1)
            if len(token_times) > 1 else None)
    print(path, {"ttft": ttft, "tpot": tpot, "content_frames": len(token_times),
                 "complete": done, "e2e": time.perf_counter() - start})
    return done

if __name__ == "__main__":
    if sys.argv[1] == "serve":
        with ThreadingHTTPServer(("127.0.0.1", PORT), Demo) as server:
            server.serve_forever()
    else:
        sys.exit(0 if probe(sys.argv[1]) else 2)
~~~

终端 A 启动 `python stream_lab.py serve`。终端 B 执行以下三次请求，或者用 curl 的 `-N` 观察流事件。

~~~bash
python stream_lab.py /v1/chat/completions
python stream_lab.py /buffered
python stream_lab.py /truncated
~~~

正常流首个内容约 0.20 s，TPOT 约 0.08 s；缓冲样例约 0.36 s 才看到内容，客户端测出接近零的帧间隔；截断样例仍收到 HTTP 200，却缺少正常终止且脚本退出码为 2。时间受环境调度影响。实体服务的帧和 token 需通过引擎或 tokenizer 统计，独立量化代理与客户端延时。

故障练习时用 Ctrl+C 停止服务器，再访问同地址，记录连接拒绝与流内截断的差异。练习结束在终端 A 停止进程，按需保留实验脚本和结果。

## 实践 B · 真实推理与容量基线

在自有且受支持的推理实例运行。先确认驱动、模型授权和版本匹配。在有足够显存且模型已下载时，可以用 `vllm serve "$MODEL_PATH" --host 127.0.0.1 --port 8000 --served-model-name lab-model --max-model-len 1024` 启动。以所装版本的 `vllm serve --help` 为准。基线先保持默认精度，模型加载失败则查内核支持、模型格式和显存，资源不足时使用更小的兼容模型或远端实验环境。

1. 通过 `/v1/models` 确认 `lab-model`，发短请求检查 finish reason 和 usage。保存模型修订和启动参数。
2. 使用该版本的 `vllm bench serve --help` 核对数据集、输入输出长度和限并发参数。以同一短长输入分布测并发 1、4、8，必要时再用开环记录超载。
3. 在完全相同配置下只改输入长度，观察长 prompt 的 TTFT 和缓存；恢复配置后只改批量预算，观察输出尾延迟。
4. 把客户端数据、引擎数据和日志对齐。若 P95 TTFT 上升而引擎 TTFT 无变化，复验直连与网关两条路径。完成后停止实验推理进程。

## 实践 C · 按开环流量验收准入策略

固定并发压测会在请求变慢时自动放慢发包。为了判断排队策略能否承受用户实际到达率，按预定时刻独立发请求，从计划发送的时刻开始记录整条链路。机器资源有限时，先离线回放常见超载状态，再到隔离推理实例复测。以下实验仅需 Python 3.10+。

将代码保存为 `admission_replay.py`。场景有两个同质抽象 worker，每个工作项占用 160 ms，开工 55 ms 后返回首 token。请求 300 ms 超时，TTFT 目标为 120 ms。队列满则拒绝，发出的每个请求都进入 SLO 分母。这个简化模型用于学习准入与取消，不模拟连续批处理或 GPU 算子。

~~~python
from collections import Counter
from heapq import heapreplace
from math import ceil

SERVICE_MS = 160
FIRST_MS = 55
DEADLINE_MS = 300
TTFT_SLO_MS = 120
OFFERS = 120

def replay(period_ms, queue_budget_ms, propagate_cancel):
    available = [0, 0]
    outcomes = Counter()
    successful_ttft = []
    for index in range(OFFERS):
        offered = index * period_ms
        start = max(offered, available[0])
        deadline = offered + DEADLINE_MS

        if queue_budget_ms is not None and start - offered > queue_budget_ms:
            outcomes["rejected"] += 1
            continue
        if start >= deadline:
            outcomes["timeout_before_start"] += 1
            continue

        finish = start + SERVICE_MS
        free_at = min(finish, deadline) if propagate_cancel else finish
        heapreplace(available, free_at)
        if finish > deadline:
            outcomes["timeout_in_service"] += 1
            continue

        ttft = start - offered + FIRST_MS
        successful_ttft.append(ttft)
        outcomes["good" if ttft <= TTFT_SLO_MS else "slow_success"] += 1

    good = outcomes["good"]
    samples = sorted(successful_ttft)
    p95 = samples[ceil(.95 * len(samples)) - 1] if samples else None
    window_s = OFFERS * period_ms / 1000
    assert sum(outcomes.values()) == OFFERS
    print(f"{1000/period_ms:5.1f} offered/s, queue={queue_budget_ms}, "
          f"cancel={propagate_cancel}, outcomes={dict(outcomes)}")
    print(f"  success-only p95 TTFT={p95} ms, good={good/OFFERS:.1%}, "
          f"SLO goodput={good/window_s:.2f} req/s")
    return outcomes

baseline = replay(100, None, True)
unbounded = replay(50, None, False)
with_cancel = replay(50, None, True)
protected = replay(50, 60, True)

assert baseline["good"] == OFFERS
assert unbounded["timeout_before_start"] > 0
assert with_cancel["timeout_in_service"] > 0
assert protected["rejected"] > 0
assert protected["slow_success"] == 0
assert protected["good"] > unbounded["good"]
~~~

10 请求/s 时 120 个请求全部达标。20 请求/s 且不限队列时，仅前 4 个请求达标。启用 60 ms 队列预算后，76 个达标，44 个被拒。脚本按 6 秒到达窗算出 12.67 达标请求/s，该批次允许在窗口结束后排空。若要测长期稳定吞吐，应扩大观察窗口并记录完成时间，两 worker 的理论容量为 12.5 请求/s。保护策略缓解超时，超出容量的需求仍须由增加容量、减少单请求成本或业务限流处理。

### 在真实引擎复测与形成发布判据

1. 使用实践 B 的同一模型和单独测试池，保留基线镜像、路由和请求长度分布。读取所安装版本的 `vllm bench serve --help`，在固定 token 范围下用有限 `--request-rate` 阶梯发包。可配置 `--max-concurrency` 保护发压机，同时采集其排队时间；出现明显发压机调度滞后时调整容量或剔除该轮。
2. 输出每档的 offered、实际提交、拒绝、超时、未结束流、成功、成功但未达标和达标。分别记录测量窗口与尾部排空窗口；按到达窗口作为请求 cohort，将该批请求完整归类。以达标数/到达窗秒数比较策略，另保留 timeout 从发送到截止的时间和服务释放的时间。
3. 保持相同发包脚本，仅开启新的队列预算或取消传播策略。示例发布门槛是目标到达率下至少 99% 请求达标；超载时拒绝可观测，取消后活跃请求回落，停止发压后等待队列在一个冷启动窗口内回到基线。以不同混合长度复测。若实际到达率与目标偏差过大、旧流未释放或最长请求类别退化，停止扩大流量，回退路由与队列配置并重跑目标档。
4. 停止发压，确认无测试活跃请求，保留原始请求时间线、引擎版本与两版结果。回收测试池和有费 GPU。离线模拟不创建服务，脚本退出即完成清理。

官方 benchmark 支持的到达率、请求并发与客户端等待字段随版本核对。[vLLM Benchmark CLI](https://docs.vllm.ai/en/stable/benchmarking/cli/)

## 分层自测 · 从一条响应到上线决策

- **入门** 实践 A 中先看到 role 再在 0.2 秒收到文字。用户等待应填哪一个时刻？先画时间轴。答案思路是从发出请求到第一段可见内容才计近似 TTFT，首角色帧用于协议描述。模拟帧约定每段是一个 token，真实服务须核对。
- **进阶** 将实践 A 的输出段数和间隔各改一次，预测 TPOT 与 E2E 会怎么动。先固定一个值。只增加输出 token 数时，近似每 token 速度不变，总时间延长；加大每段间隔则两者都增长。与缓冲路径比较，说明为什么客户端看见的间隔可能失真。
- **生产** 实践 C 有三个超载策略。给回滚评审填达标比例、拒绝、超时和队列恢复。答案思路是保护策略能把更大比例用于达标请求，同时要独立交代超过容量的需求和公平影响。只有在真实测试池做同模型同长度复测、达到审批 SLO 后，才把结论用于发布。

<a id="review"></a>

## 面试案例与验收

- **高峰期 GPU 利用率 55%，TTFT 已恶化，应该加卡吗？** 先拆客户端、网关、排队、Prefill 和传输时间，按模型与输入长度定位。若队列积压且实例容量已耗尽，可扩容并以同负载复验。若 CPU tokenizer、网络或键值缓存压缩了容量，针对瓶颈实验，再看扩容是否改善 goodput。
- **显存看似足够，长上下文仍提前失败。** 写出权重、KV、临时分配三类预算。按最大请求总长度、实际 KV 头数和并发估计，核查分块取整、PP/TP 复制与引擎容量配置。给出缩短上下文、限并发、改 KV 精度或拓扑的取舍和质量验证。
- **切了量化模型，token/s 增长 40%，可以全量吗？** 对照相同输入长度、输出质量、SLO 和预算。监控版本维度的质量、流成功率、拒绝和尾延迟，构建金丝雀和回退指标。分清缩短输出、吞吐提高和用户体验变化。
- [ ] 提交容量估算表、压测原始数据、实验配置与一份含故障证据的复盘。
- [ ] 能用同一压测报告解释平均吞吐和 SLO goodput 的差距，并说明推荐副本数如何计算。

## 官方与论文参考

- [vLLM Serving Benchmarks](https://docs.vllm.ai/en/stable/benchmarking/cli/)
- [vLLM Production Metrics](https://docs.vllm.ai/en/stable/usage/metrics/)
- [PagedAttention 论文](https://arxiv.org/abs/2309.06180)
- [SGLang 论文](https://arxiv.org/abs/2312.07104)
- [KServe LLMInferenceService 部署指南](https://kserve.github.io/website/docs/0.20/admin-guide/kubernetes-deployment-llmisvc)
- [OpenAI Chat Completions API](https://platform.openai.com/docs/api-reference/chat/create)
