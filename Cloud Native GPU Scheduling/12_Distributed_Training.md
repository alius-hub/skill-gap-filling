# 12 深度学习与分布式训练

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./11_AI_Scheduling.md) · [下一章](./13_Training_Platform.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深岗位面试与复盘](#review)

<details>
<summary>展开本章 15 个知识点</summary>

- [1. PyTorch 基本使用](#topic-1)
- [2. 模型训练完整生命周期](#topic-2)
- [3. Dataset / DataLoader](#topic-3)
- [4. Checkpoint 保存与恢复](#topic-4)
- [5. 单机单卡训练](#topic-5)
- [6. 单机多卡训练](#topic-6)
- [7. 多机多卡训练](#topic-7)
- [8. Data Parallel](#topic-8)
- [9. DDP](#topic-9)
- [10. FSDP](#topic-10)
- [11. Tensor Parallel](#topic-11)
- [12. Pipeline Parallel](#topic-12)
- [13. DeepSpeed ZeRO](#topic-13)
- [14. NCCL 通信原理](#topic-14)
- [15. torchrun](#topic-15)

</details>

**一轮、一批、一步。** 假设每轮完整遍历 100 个样本，分成每批 10 个，每批更新一次参数，这一轮（epoch）就有 10 个批次（batch）和 10 次更新（step）。若累积两批梯度才更新一次，就只有 5 次参数更新。看到日志中的 step 要先确认它统计的是什么。下文的 rank 是训练进程编号，world size 是参与这一通信组的进程总数。

**学习目标** 能从一份正确的单进程训练基线扩展到多进程与多节点，比较数据、参数、张量与流水线并行的成本，验证 checkpoint 恢复正确性，并定位常见进程组、内存和吞吐问题。

**实验环境** Ubuntu / WSL2 的 CPU PyTorch 适用于 Gloo、DDP 数据分片和恢复实验。GPU 数不足时保留 CPU 结果与推导。实际 NCCL、多节点、异构互联和大模型参数分片需在受支持的 Linux GPU 集群单独测量。用 09 的设备检查和 10 的 Pod 验证作为环境基线。

## 学习顺序与硬件要求

[第一课](./starter/README.md) 已经把训练得到参数与利用参数预测区分开。现在从一个数值参数开始理解“反复改参数”。两条主线是“模型怎么学得对”和“多个进程协作时怎么保持结果正确”。

| 阶段 | 阅读与练习 | 自己留下证据 |
| --- | --- | --- |
| 入门 | 读 1～4，手推一次 SGD，拿四个样本分成两批 | 写下预测、损失、梯度和新参数；核对训练和验证的用途 |
| CPU 实操 | 读 5、8、9、15，装 CPU PyTorch 后做实验 A。只装有 Python 可先做实验 C | 把无故障训练、注入失败与恢复的状态逐行对应 |
| 多卡进阶 | 读 6、7、10～14，按实验 B 看并行度和拓扑 | 无硬件时先画设备布局及算批量，实机再取每 rank 和集合通信数据 |
| 资深设计 | 将 4 的恢复语义与 [13 训练平台](./13_Training_Platform.md) 对接 | 定义能承诺的 RPO、RTO、资源成本、收敛等价和多轮重复验证 |

## 核心知识

<a id="topic-1"></a>

### 1. PyTorch 基本使用

第一课的模型从一组样本直接拟合出直线参数。PyTorch 常把“训练”做成许多小步，每一步算预测、比较误差、求出怎样改参数会减小误差，再应用一次更新。张量是工作中常用的数值容器。标量、向量和矩阵分别类似一个数、一行数与一张表。无 GPU 时同一概念能通过 CPU 学习。

例如模型 `y_hat = w × x`，取 `x=1, y=2, w=0`，平方误差为 4。损失对 w 的导数为 -4，SGD 学习率 0.1 更新后 (w=0.4)，下一步损失是 2.56。若真实脚本反而增加，打印 x、y、预测张量的 shape、dtype、device 和梯度范围。检查是否错误广播，把每个预测和所有标签交叉比较了。先保证小例子收敛，再考虑混合精度和迁到 GPU。PyTorch 可能在 CPU 上能计算的 dtype 到 GPU 后吞吐不同，需要逐一验证实际设备。

张量形状决定计算广播与内存布局，dtype 决定数值范围与存储，device 决定执行位置。先用打印或断言检查 `shape`、`dtype` 和 `device`，再将错误归因于 CUDA。转置可能只更新 stride，部分算子需要连续内存，会引入隐式复制。模型参数通常具有 requires_grad，前向构建自动求导图，`loss.backward()` 按链式法则累积梯度。正常单步前清空旧梯度，梯度累积时推迟到下一次 optimizer step 边界。

训练循环最小结构是 `zero_grad → forward → loss → backward → optimizer.step`。混合精度要区分 autocast 段、loss scaling、反缩放与梯度裁剪。比对小批数据的 loss 曲线时，先保持输入、随机种子、模型版本和优化器一致。

<a id="topic-2"></a>

### 2. 模型训练完整生命周期

训练生命周期描述怎样从给定数据得到可检验、可复现的模型。第一课四条记录拟合都参与了训练。如果需求是“给新批量预测”，练习再留一条新记录做验证。训练逐步改参数，验证负责在固定参数下测效果。跑到目标步数只是过程指标，是否达标还应看独立验证数据和能否重新加载交付产物。

假设生产提供 1000 条记录，按业务分组拿 800 条训练、200 条验证。训练损失持续降到 0.1，验证损失先到 0.2 后升到 0.5，需要查看过拟合、数据分布迁移或拆分错误。如果训练和验证中包含同一用户的相同记录，表面指标也可能偏乐观。记录同一数据快照、种子、镜像、代码和超参数，确保重复实验只改一个变量。为了产物可用，拿冻结的 checkpoint 或导出的模型再跑固定验证样本，记录运行时与指标之间的关联。

按数据版本、训练配置、镜像 digest、代码提交、seed 和硬件建立一次 run。从数据 ingest、预处理、shuffle、训练、验证、checkpoint 到模型导出逐步记录。模型 `train()` 与 `eval()` 改变 Dropout 和 BatchNorm 等层的行为；`torch.no_grad()` 或合适的 inference_mode 用于关闭梯度记录。验证集不能参与优化器更新，指标应按样本数或 token 权重正确汇总。跨版本或硬件不要求每次位级相同，先确定可接受的指标误差和复现范围。

训练成功要定义业务验收，常见包括完成步数、线上独立评估达标、训练可重跑且产物完整。退出码为零在没有校验产物的情况下不足以证明发布就绪。

<a id="topic-3"></a>

### 3. Dataset / DataLoader

Dataset 把程序能读取的训练样本组织起来，DataLoader 把样本拿出来组成 batch。类比第一课的四个 `(batch, predicted_ms)` 对，一个 Dataset 可以有 12 对，DataLoader 每次取 3 对，顺序遍历得到四批。真正的任务还要读取图片、分词或解码。数据喂得慢时 GPU 即使很快也会停着等。

两个 rank 跑长度 8 的索引数据时，练习先分 rank 0 得 0、2、4、6，rank 1 得 1、3、5、7。样本总数若为 7，确定是允许补齐、丢掉尾部，还是按有效样本标识去重评分。把输入时间测为“请求下一批到拿到这批”的耗时，另记 CPU 解码及 H2D。加 worker 前看 CPU 限制、内存、对象存储请求速率和共享内存。若增加 worker 让尾部更慢，用零 worker、预制数据和多个 worker 的对照判断瓶颈，并验证不同 rank 有相同训练步数。[PyTorch DataLoader](https://docs.pytorch.org/docs/stable/data.html)

map-style Dataset 用 index 访问样本，可用 DistributedSampler。IterableDataset 由流或读取器提供样本，分布式时常需由 rank 和 worker ID 一起分片，以免重复每条数据。数据加载策略包括预取、持久 worker、页锁定内存、异步 H2D 和合理的 batch/collate。多进程 worker 也消耗 CPU、内存和共享内存。把总 worker 数计算为每 rank worker 数乘同节点 rank 数，结合 cgroup CPU quota 与挂载性能调试。

在每个 epoch 调用 `DistributedSampler.set_epoch(epoch)`，让不同 epoch 的顺序改变且 rank 间一致。数据量不是 world size 整数倍时，采样器可能填充重复样本或丢弃尾部，依据配置。评估分布式指标时应跟踪样本 ID、有效 token 或真实计数。先用驻留设备的张量替换数据输入做吞吐上限对照，再逐步恢复 I/O、解码、拼接和 H2D。

<a id="topic-4"></a>

### 4. Checkpoint 保存与恢复

Checkpoint 是可恢复状态，就像保存一个编辑中的项目。在训练中，参数只告诉你当前模型的样子。优化器状态、数据位置、随机数与学习率计划告诉你从哪里和怎样继续。有些导出文件只用来推理，恢复所需字段要在训练程序的 schema 里约定。

假设每 5 步完成一个有效检查点，第 5 步写完，第 7 步节点掉线。恢复从第 5 步状态开始，第 6、7 步会重算。如果还差一个 rank 的分片，哪怕目录名看起来是 7 也不能作为最新。保存流程先写不可变的分片，验证每份大小与哈希后再发布完整性记录。对照实验 A，确认不中断与恢复得到同样的最终参数，也比较剩余步数与数据重复。业务要选 checkpoint 周期时，将写入引起的训练停顿、最大丢失进度和共享存储并发一起算。多 worker 的实现用实际生产拓扑演练分片缺失和恢复。

| 保存项 | 用途 | 漏存后典型表现 |
| --- | --- | --- |
| 模型参数与缓冲区 | 恢复权重、归一化统计 | 载入后指标不一致 |
| 优化器状态 | 恢复动量和参数更新历史 | 恢复后 loss 突变 |
| LR 调度器与全局步数 | 保持 warmup/decay 位置 | 恢复后学习率跳变 |
| AMP scaler、RNG | 保持动态精度与随机路径 | 下一批更新不一致 |
| 数据集版本、sampler 或消费进度 | 确认样本顺序及重放范围 | 重复或跳过一段样本 |
| 格式版本、拓扑和校验清单 | 匹配分片并验证完整性 | 单分片缺失仍出现可选“最新” |

单机本地文件可写临时文件后以同文件系统 rename 发布。对象存储采用不变路径加独立提交清单；所有分片成功、校验通过才更新完整检查点引用。DDP 中模型参数在合适条件下可由 rank 0 保存，rank 局部 RNG、数据消费状态可能各异。FSDP/ZeRO 要求按对应分片协议写入，验证最终发布逻辑。PyTorch DCP 支持相应模型的并行保存/加载与 reshard，变更 world size 时仍需核对并行层级和数据语义。

先跑不间断对照，再在中途结束或故障注入，比较恢复后的下一步 loss、已消费样本或 token 数以及最终指标。通常定义可接受 RPO 为最多回滚多少步，RTO 为读取并成功完成新一步需要多少时间。

<a id="topic-5"></a>

### 5. 单机单卡训练

单机单卡是最容易理解与调试的训练形式。一台机器、一份代码、一个数据流和一张 GPU。显卡存在之前也可以用 CPU 验证训练循环；同样的输入下检查权重更新和损失能帮你提前区分算法错误与设备兼容问题。

例如模型和输入都是 CPU 的，`x @ W` 会在 CPU 运行。只把 W 搬到 CUDA、忘记 x，程序会报告跨设备，两者要放到同设备或显式复制。若 batch=16 时能训练、32 时瞬间 OOM，先固定权重、dtype 和序列长度，定位峰值是否随 batch 扩大。尝试每次只处理 16、累积两次再更新的方案。对照有效批量、损失归一化、优化器步数和每秒处理的有效样本数。测到设备降频、温度或同步异常时，再按 09 的方式核对设备与应用时间线。

先让模型和 batch 放到同一块 GPU，使用最小样本过拟合验证梯度路径、标签和 loss。记录 device、峰值 allocated、峰值 reserved、batch latency 和 samples/s。OOM 时分辨整个模型常驻无法容纳、激活峰值、workspace 峰值和 allocator 碎片。针对激活可缩小 microbatch、用累积维持有效批量或开启 activation checkpointing；它通过重新计算换显存。针对持久权重和优化器状态，则考虑分片、低精度或受控 offload。

<a id="topic-6"></a>

### 6. 单机多卡训练

单机多卡就是同一台机器里的几块设备共同训练。常见配置让每个训练进程负责一张 GPU。进程之间通过 NCCL 等后端做集体通信，也要从不同样本学习。一个本地 rank 往往对应当前环境的一个逻辑设备编号。

例如一台机器两卡，(LOCAL_RANK=0,1) 的进程分别拿第一和第二张可见设备，每个进程只处理自己的数据分片。启动先让各进程日志打印 rank、CUDA device 和 GPU UUID，避免两个 rank 都挤到同一块卡。把 1 卡和 2 卡的同一工作量列出来，1 卡 100 样本/秒，2 卡 175 样本/秒，速度为 1.75 倍而非 2 倍。缩小差距可从通信重叠、数据供给和实际卡对拓扑验证。若机器只支持通过 PCIe 交换，按现有互联跑基准，不把多卡理论峰值当成实测。

常见做法一张 GPU 对应一个训练进程。启动后按 LOCAL_RANK 设置 CUDA device，确保不会让所有进程都用 cuda:0。如果容器仅暴露一张卡，进程内逻辑编号依然是 0。进程之间区分全局 rank 与本地逻辑卡号。确认拓扑与 peer access 后，再优化通信。在 d/n 相同的多个 GPU 之间也要记录哪块在同一个 PCIe root 或 NVLink 域。测量单卡与多卡时先用原始工作量对齐，然后分析通信、数据准备和模型重计算占比。

<a id="topic-7"></a>

### 7. 多机多卡训练

跨机时，节点既要相互找到训练进程，也要能交换实际数据。rendezvous 可直译为集合点，负责让大家加入同一轮训练；实际梯度通信可能走另一条 NIC 或另一张网络。每台机器的同名卡编号在各自进程内有意义，全局 rank 必须唯一。

设两台机器 A、B 各两卡，进程共四个。A 的全局 rank 0、1 的本地 rank 0、1，B 的全局 rank 2、3 也用本地 0、1。若 B 的 DNS 指向错误，rendezvous 可能迟迟缺两个成员。如果四个 rank 都已打印进组但第一次同步卡住，从训练代码、消息形状、NIC 路由和底层传输拆开检查。多机场景需先验收一致的镜像与驱动，再记录节点与 GPU 互联实际带宽。保留单机对照，逐步加到两机，容易对准第一次回归出现的位置。

启动过程依次核对作业是否准入、Pod 是否绑定节点、各角色是否跑起、所有 worker 能否连接 rendezvous 服务、数据面是否能在 GPU/NIC 之间通信。MASTER 地址需由各节点可解析并到达。跨容器和多网卡环境还要比较控制面选择的网络与 NCCL 数据面。将 Pod、node、GPU UUID 和 rank 写入结构化日志。所有节点使用同标签的镜像与代码并不足够，核对镜像 digest、驱动、torch/CUDA/NCCL 和设备信息。

固定规模例子：两台节点各四卡，共 8 rank，进程分别有 LOCAL_RANK 0～3，全球 RANK 为唯一 0～7。不要在训练逻辑中把 rank 数字当持久身份。分布式部署的稳定性还依赖训练框架能否处理重启、检查点、worker 数变化与存储权限。

<a id="topic-8"></a>

### 8. Data Parallel

Data Parallel 可以理解成两个人用同一本练习册做不同题，最后把反馈汇总为一次共同答案。如果 GPU 上分别放两份完整模型，就能用两份数据并行完成一步。吞吐取决于能否同时喂够数据、计算和同步的比例，以及分给最慢 rank 的数据是否特别难处理。

例如两个相同副本每个处理 4 条样本，分别积累两个小批次再更新，全球有效 batch 是 16。若扩到四副本还保持每个 4 条、累积两次，就变为 32，学习率和收敛口径可能跟着改变。要公平比较固定工作量，调整其中一个变量恢复原全局批量，并保持样本覆盖。若按样本计算每 rank 的平均 loss，但不同 rank 的有效 token 数不同，验证一下通过把所有 token 拼到同一份 CPU 对照计算，比较全局均值。性能结论要附上训练目标、batch 算法、度量窗口和准确度。

各副本使用同一模型，处理不同样本并同步梯度。通常全局有效 batch 为 `每数据并行副本的 microbatch × DP 度 × accumulation_steps`。TP/PP 度不计入 DP 度。在 16 卡中 TP=2、PP=2、DP=4，microbatch=8、累积 4 次，按统一梯度更新计算有效 batch 为 128。变更 DP 度时还要决定是否调整 microbatch、梯度累积、训练 LR 计划和每 epoch 的步数。

均匀的每 rank 样本数对应梯度均值的直接平均。若 rank A 有 3 个有效 token、rank B 有 9 个，先对每 rank 求平均再跨 rank 平均会让两个集的权重各占一半。正确的 token 全局均值应以总 loss 除以总有效 token 数，并按 DDP 梯度平均规则调整局部 loss 缩放。验证用小样本对比单进程参考梯度。

<a id="topic-9"></a>

### 9. DDP

DDP（DistributedDataParallel）通常把同一模型的参数放到每个训练进程。每个进程用自己的输入计算梯度，然后大家同步，保证更新后的模型相互对齐。可以把它当作把“自己写的答案”加权汇总以后，每人使用相同的新答案。

例如 rank 0 的梯度是 2，rank 1 是 6，对等样本情况下平均为 4。参数原先为 1，学习率 0.1，则同步后两个副本都应变成 0.6。检查实验 A 两个 rank 的最终 weight 是否相同。若一个进程提前退出，另一进程可能在下一次桶同步报错，导致表面错误看起来像网络。先按同一个 step 号定位最早失败的 rank，确认是否都完成了反向，随后再按消息大小、拓扑和通信 trace 深挖。性能优化要同时比真实梯度、校验收敛和通信覆盖。

DistributedDataParallel 在每个 rank 建模型副本，通常在初始化期间同步模型状态。反向传播借助梯度 hooks 和 bucket，对已就绪的梯度启用 collective，以尽量重叠反向计算和通信。所有 rank 需要兼容的参数结构、反向序列与 collective 调用。Rank 条件分支、不同迭代数、被跳过的数据或异常 worker 会打破对应关系。怀疑某些参数前向未参与时，先看模型实际图和日志，再评估 `find_unused_parameters` 的遍历开销与假设；动态模型不应轻易开启 static_graph。

使用 `no_sync()` 累积前几次 microbatch 梯度时，将这些 microbatch 的前向和反向都放在上下文内，最后一次触发同步。保持正确的损失归一化，验证两进程与单进程等价；通信测试用合适的 profiler 与 bucket 时间线。对不等长输入可依据应用使用对齐长度或支持的 join 机制，仍要理解应用额外 collectives 是否能同步。

<a id="topic-10"></a>

### 10. FSDP

FSDP 把模型状态分到多个 GPU，减轻每张卡保存完整副本的压力。轮到某个 module 做计算时，可以临时收集它需要的参数，算完根据策略再分回去。代价是额外通信与临时内存，所以首先看模型在单卡是否可放，以及网络是否支撑频繁收集。

假设参数 8 GiB、梯度 8 GiB，优化器状态 16 GiB，4 rank 全分片时理想常驻量约为 (32/4=8) GiB 每卡。若某次临时需物化一个 3 GiB 模块，每卡峰值还要考虑这份参数、激活、预取和分配器。降低每次收集的模块规模可以减低峰值，同时可能产生更多更小的通信。实验测到底是 OOM 峰值降低还是 step 时间变长。保存与恢复测试覆盖同布局和明确支持的变更布局，再决定包裹粒度、是否跨机分片。

在全分片策略下，参数、梯度和优化器状态可以跨 DP 组分片。计算某个模块之前需要 gather 参数，反向后 reduce-scatter 梯度，是否跨前后向保留 full 参数视重分片设置。通过模块分组控制粒度。组太大增加临时全参数峰值，组太小增加 collective 启动开销；prefetch 能用通信窗口换取显存。生产评估时记录每 GPU 峰值、all-gather 次数和大小、step P50/P95 与保存/恢复成本。

FSDP2 的 `fully_shard()` 常作用于 Transformer 各层并自底向上包装，具体 API 以已安装框架为准。按性能目标评估 full sharding 或 hybrid sharding。面对同机 NVLink 与跨机网络速度差距，组内使用较快互联分片，组间复制可视条件权衡显存和流量。

<a id="topic-11"></a>

### 11. Tensor Parallel

Tensor Parallel 把同一层中大块的矩阵运算切到多个设备，适合单卡吃不下某层或者需要让一层并行完成。这里先采用列向量公式 (y=W x)。设 (W=[[1,2],[3,4]], x=[1,2])，输出应为 ([5,11])。如果按输出维切，一张卡得到 5，另一张卡得到 11，需要时合并两块。如果按输入维切，两边分别计算贡献 ([1,3]) 与 ([4,8])，相加后得到相同的结果。

采用 (Y=XW) 行样本写法时，矩阵的行列称法对应关系会不同。确认切的是输入还是输出维以及当前布局，可以避免只按“行并行”猜通信。在 Transformer 里很多层都要交换数据，低延迟互联尤其有影响。用相同权重、输入和 batch 比较 TP=1/2 的输出误差、速度和每卡峰值。若同机有效、跨机非常慢，按链路和每层集合通信追踪，再决定是否为 TP 设置同机约束。

TP 切分同一层的参数与计算。例如列切分线性层输出维，每卡计算不同输出分块，可选择保持 sharded 或在后续需要时 gather；行切分可让每卡计算贡献后做 reduce。Transformer 常安排匹配的列/行切分减少层间 gather。TP 需要考虑权重与输入的布局、头数/隐藏维度的可分性、每个 token 的逐层通信与高频 latency。对 TP=2 与 TP=4 比较同节点吞吐与跨链路改善；若张量分得过小，kernel 效率和通信时延会恶化。

<a id="topic-12"></a>

### 12. Pipeline Parallel

流水线并行把模型看成需要多道工序的程序，将前几层放到一个设备，后几层放另一台。第一个小批次完成第一段后传给第二段，同时第一段可开始第二个小批次。这种并行能减少每张 GPU 常驻的层数，也引入激活传递和等待。

两段都需要一个时间单位，两个 microbatch A、B。第 1 格只有 stage 0 做 A，第 2 格 stage 0 做 B 同时 stage 1 做 A，第 3 格只有 stage 1 做 B。四次有效段计算铺在总共六个段时隙中，利用比例约 2/3。真实训练还要在反向时返回梯度，可能要保留多批 activations。若 stage 1 需要两倍时间，增加微批可部分缓解空泡，但推理和训练尾延迟、显存峰值与传输压力仍要一起测。先画出阶段图，再用 profiler 找最慢段，必要时重新分层。

PP 把连续层切成多个 stage，把一个 batch 拆成微批次通过流水线。第一批和最后几批容易形成空泡。理想均衡线性流水线中 P 个 stage 和 M 个微批次，粗略有效比例 `M/(M+P−1)`。P=4、M=8 时约 73%，在真实训练中还要考虑前后向调度、激活保留、通信和最慢阶段。GPipe 与 1F1B 的显存和气泡行为不同。模型切分按实际 stage 计算量、激活跨边界成本和输出头负载评估。模型最后阶段的 loss 或词表投影可能成为长尾。

<a id="topic-13"></a>

### 13. DeepSpeed ZeRO

ZeRO 的问题是数据并行下很多卡重复保存了相同状态。根据阶段，DeepSpeed 可以分担优化器、梯度、参数。开更深的分片可能使原先无法放下的模型可运行，也要付出参数收集、通信或 offload 带来的时间成本。

例如假设 1B 参数的低精度模型权重占 2 GB、梯度占 2 GB，优化器和主权重共 12 GB。在 4 份数据并行副本上，常驻状态无分片每卡约 16 GB；Stage 1 约 (2+2+12/4=7) GB；Stage 2 约 5.5 GB；Stage 3 约 4 GB。这里没有激活、临时通信与 materialize 峰值，实际可用配置需测。OOM 优先定位哪项主导，若优化器状态已大幅降低但峰值仍来自一个超长输入，可试减 microbatch 或 activation checkpoint。CPU/NVMe offload 会耗用主机内存、带宽及存储，先算解放的显存和新增的 step 时间。

以 FP16/BF16 训练为例，Stage 1 分片优化器状态，Stage 2 再分片梯度，Stage 3 再分片模型参数。各阶段的主体显存可按 DP 分片度近似估算，但仍要加临时 gather、通信 buffer、激活与缓存。CPU/NVMe offload 能降低 GPU 持久占用，会引入主机内存、PCIe、NVMe I/O 和梯度更新成本。先在同一硬件上做 stage 1/2/3 的相同场景对照，报告是否有可接受的吞吐和恢复成本，再决定是否引入 offload。

<a id="topic-14"></a>

### 14. NCCL 通信原理

NCCL 是多 GPU 之间进行归约、集合和数据交换的通信库。它可能通过相邻 GPU 的快速通路，也可能经 PCIe、网卡或支持的 RDMA。通信顺序必须相容。出现等待时，先明确每个参加者是否已开始同一轮交换。

例如 rank 0、1 同时执行形状 ([4]) 的梯度归约，如果 1 先遇到 OOM 而退出，0 可能直到 collective 超时才记录失败。若两个都活着，但 0 执行 all_reduce、1 执行 all_gather，一样不能正常推进。按 run、attempt、step、rank 和消息规格查第一处缺失，再对照 19 的拓扑与 nccl-tests。网络层验收时固定消息大小、dtype 和 rank 数，分别比较同机和跨机。若只有某节点或某长度出现回归，看 MTU、吞吐、重传和设备链路再决定怎样隔离。

NCCL 依托 GPU 拓扑和网络选择 collective 算法。每个 process group 的参与 rank 需以兼容顺序、shape 与 dtype 进入 collective。常见表现是某 rank 在 `all_reduce` 报超时，真正根因可能是另一个 rank 首先 OOM、数据读取失败、进入了不同步数，或通过不同 NIC 建链失败。

| 场景 | 优先证据 |
| --- | --- |
| 进程组初始化失败 | rendezvous 地址与成员数量、各 rank 的首条日志、DNS/端口 |
| 部分 rank 早退出 | 第一条应用错误、节点和作业事件 |
| 所有 rank 初始化后挂起 | collective 次数、消息 shape、rank 分支与首个不一致 step |
| 能训练但 tail 高 | 每 rank 数据耗时、GPU 互联/网卡、NCCL 选择、网络异常 |
| 大小消息表现相反 | 单次启动成本、bucket 配置、带宽与通信覆盖 |

诊断阶段可按已装版本使用 `NCCL_DEBUG=INFO` 和 init/network 日志，PyTorch 按需开启 `TORCH_DISTRIBUTED_DEBUG=DETAIL`。给每 rank 保留独立带时间戳输出，先找 earliest failure。性能基线用关闭详细调试的环境采集；数据面基准采用 19 的拓扑和 nccl-tests 流程。

<a id="topic-15"></a>

### 15. torchrun

`torchrun` 是启动普通训练脚本的工具，它为每个训练进程配置身份，并帮不同节点在一次任务中集合。它能让一个脚本同时运行多份，脚本仍需自己读取 rank、设置设备、初始化进程组和加载检查点。

例如在本机运行 `torchrun --standalone --nproc-per-node=2 train_ddp.py`，预期两份日志分别报告 rank 0 与 1，world size 为 2，并分片消费样本。若只启动了一个进程却配置等待两个，初始化可能阻塞。跨机各有 4 个进程应使用相同 rendezvous 地址与任务 ID，节点变更后可能由框架重排 rank。检查点应按模型和训练进度恢复，避免把固定 rank 对应到永久文件身份的实现。通过实验 A 注入一次进程退出，观察控制器和 torchrun 各自的重试边界、错误和已完成状态。[torchrun 官方文档](https://docs.pytorch.org/docs/stable/elastic/run)

torchrun 启动节点上的 worker 进程组，并为脚本注入 LOCAL_RANK、RANK、WORLD_SIZE 与 rendezvous 相关环境。脚本负责按正确设备初始化进程组、处理异常和关闭。多任务共用节点时使用唯一 rendezvous 标识与端点，避免互串。弹性场景中故障或成员变化会重启 worker group，RANK 和 WORLD_SIZE 可能变化，持久分片位置不要硬编码为某次执行的 rank。支撑恢复要把训练 epoch/全局 step、数据消费位置、梯度累积边界和 checkpoint 与平台 attempt 解耦。

<a id="practice"></a>

## 实践与自测

### 实验 A · CPU 两 rank 定量复现实验

需要安装含 Gloo 的 PyTorch。将以下脚本保存在全新实验目录中的 `train_ddp.py`。两 rank 分别拥有互补索引，拟合 `y = 2x`。用断言查证梯度同步和恢复。这段实验使用固定输入顺序，真实项目另保存 sampler 进度和 rank RNG。

~~~python
import argparse
import os
from datetime import timedelta
from pathlib import Path

import torch
import torch.distributed as dist
from torch.nn.parallel import DistributedDataParallel as DDP

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument("--path", type=Path, default=Path("ddp-local.pt"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--fail-at", type=int, default=-1)
    return parser.parse_args()

def main():
    args = parse_args()
    torch.set_num_threads(1)
    dist.init_process_group("gloo", timeout=timedelta(seconds=20))
    rank = dist.get_rank()
    world_size = dist.get_world_size()
    try:
        assert world_size == 2, "this lab expects exactly two workers"
        model = torch.nn.Linear(1, 1, bias=False)
        torch.nn.init.zeros_(model.weight)
        wrapped = DDP(model)
        optimizer = torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.5)
        start_step = 0

        if args.resume:
            state = torch.load(args.path, map_location="cpu", weights_only=True)
            model.load_state_dict(state["model"])
            optimizer.load_state_dict(state["optimizer"])
            start_step = state["step"]

        inputs = torch.linspace(0.5, 1.5, steps=8).reshape(-1, 1)
        indices = torch.arange(rank, len(inputs), world_size)
        x = inputs[indices]
        y = 2 * x
        print(f"rank={rank} indices={indices.tolist()} start={start_step}", flush=True)

        for step in range(start_step, args.steps):
            if rank == 1 and step == args.fail_at:
                raise RuntimeError(f"intentional failure rank={rank} step={step}")
            optimizer.zero_grad(set_to_none=True)
            loss = (wrapped(x) - y).square().mean()
            loss.backward()
            optimizer.step()

        copies = [torch.empty_like(model.weight) for _ in range(world_size)]
        dist.all_gather(copies, model.weight.detach())
        assert all(torch.allclose(copies[0], other) for other in copies)
        print(f"rank={rank} weight={model.weight.item():.8f} next_step={args.steps}", flush=True)
        if args.steps >= 40:
            assert abs(model.weight.item() - 2.0) < 0.001

        if rank == 0:
            temp = args.path.with_name(args.path.name + ".tmp")
            state = {"model": model.state_dict(), "optimizer": optimizer.state_dict(), "step": args.steps}
            torch.save(state, temp)
            os.replace(temp, args.path)
        dist.barrier()
    finally:
        dist.destroy_process_group()

if __name__ == "__main__":
    main()
~~~

~~~bash
python -m torch.distributed.run --standalone --nproc-per-node=2 train_ddp.py --steps 40 --path baseline.pt
python -m torch.distributed.run --standalone --nproc-per-node=2 train_ddp.py --steps 5 --path recover.pt
python -m torch.distributed.run --standalone --nproc-per-node=2 train_ddp.py --steps 40 --path recover.pt --resume --fail-at 7
python -m torch.distributed.run --standalone --nproc-per-node=2 train_ddp.py --steps 40 --path recover.pt --resume
~~~

第三条故意失败并返回非零，已有 `recover.pt` 仍在第 5 步。第四条恢复应记录 `start=5`，两份结果权重接近 2。可用以下脚本比较，随后将 checkpoint 文件移到实验记录目录或清除本次产物。load 仅处理自己生成的两个文件。

~~~bash
python - <<'PY'
import torch
a = torch.load("baseline.pt", weights_only=True, map_location="cpu")
b = torch.load("recover.pt", weights_only=True, map_location="cpu")
assert a["step"] == b["step"] == 40
assert torch.allclose(a["model"]["weight"], b["model"]["weight"])
print("恢复与不中断基线一致")
PY
~~~

### 实验 B · 多 GPU / 多节点的扩展曲线

有匹配设备后，把 GPU DDP 模块初始化改为 `torch.cuda.set_device(local_rank)`、`dist.init_process_group("nccl")` 与 `DDP(model.to(device), device_ids=[local_rank])`，并把输入、collective 校验缓冲放在对应设备。上述实验的同机共享文件设计迁到多机时也需用所有节点可见的持久检查点路径。先测 1/2/4 卡同机，从日志取得全局有效 batch 与有效样本每秒；有两台同规格节点后对 8 卡跨机测相同数据和代码。

下列是两节点固定规模作业的启动命令模板。训练代码需支持这一规模和 NCCL，并已在两节点同一路径准备好。两边使用同一可达的 rendezvous 地址、端口和本次运行的唯一 ID。配合防火墙、CNI 和多网卡部署时，另外验证 NCCL 所选数据网卡的可达性。

~~~bash
# 在两台实验节点各执行一次，改用实验网中实际可访问的主机地址与空闲端口。
export RDZV_ENDPOINT=trainer-host.example:29400
export RDZV_ID=infra-lab-trial-001
torchrun --nnodes=2 --nproc-per-node=4 \
  --rdzv-backend=c10d --rdzv-endpoint="$RDZV_ENDPOINT" --rdzv-id="$RDZV_ID" \
  train_gpu.py
~~~

先观察 8 个唯一全局 rank 是否全部输出初始化完成，节点内各有 local rank 0～3，再观察首步和优化器更新。让测试节点中的一个作业进程主动在指定 step 退出，确认同一 attempt 整体收尾、GPU 释放、后续 attempt 从已提交 checkpoint 恢复。没有现成集群时保留该环节为独立硬件验收项。

| 观测示例 | 样本吞吐 | 相对单卡速度 | 按卡数归一化效率 |
| --- | --- | --- | --- |
| 1 GPU | 100 samples/s | 1.0× | 100% |
| 2 GPU | 190 samples/s | 1.9× | 95% |
| 4 GPU | 350 samples/s | 3.5× | 87.5% |
| 8 GPU | 520 samples/s | 5.2× | 65% |

效率指 `T_N/(N×T_1)`，表中为练习数据。强扩展固定全局工作量，弱扩展固定每卡工作量，各自写清步数和收敛口径。用 1 台机器中的单作业与 2 台机器的同规模作业构造拓扑对照，再从数据时间、通信、同步和写检查点区分瓶颈。清理只针对本次的训练进程和输出路径。

### 实验 C · 复现慢 rank，把等待时间和带宽问题分开

同步训练的 step 完成时间可由最慢的成员主导。对真实作业按 `run/attempt/step/rank` 记录取数时间、CUDA 计算时间、通信触发点和 step 墙钟时间，先找排名变化最早的阶段。先运行下列 Python 3 标准库模拟。两个线程以屏障模拟同步点，基础准备约 20ms。每当 rank 1 在间隔 step 多准备约 80ms，对应 rank 0 的等待上升。这个例子建立时序直觉，真实带宽实验另用 19 的跨机基准。

~~~python
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from threading import Barrier
from time import perf_counter, sleep

def sample(added_delay):
    boundary = Barrier(2, timeout=5)

    def worker(rank):
        rows = []
        for step in range(8):
            boundary.wait()
            started = perf_counter()
            slow = rank == 1 and step % 2 == 1
            sleep(0.020 + (added_delay if slow else 0))
            communication_entered = perf_counter()
            boundary.wait()
            ended = perf_counter()
            rows.append((step % 2, (communication_entered - started) * 1000,
                         (ended - communication_entered) * 1000))
        return rows

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(worker, range(2)))

for mode, delay in (("baseline", 0.0), ("slow data rank 1", 0.080)):
    print(mode)
    for rank, rows in enumerate(sample(delay)):
        for group in (0, 1):
            subset = [row for row in rows if row[0] == group]
            prep = median(row[1] for row in subset)
            wait = median(row[2] for row in subset)
            print(f"rank={rank} parity={group} prepare={prep:.1f}ms wait={wait:.1f}ms")
~~~

预期故障组奇数步中，rank 1 的准备增加约 80ms，rank 0 的同步等待增加约 80ms。输出会受宿主调度抖动影响。取消 sleep 注入可恢复基线。线程随程序正常退出，复盘时仅需保留结果和环境，不需要训练数据。

在真正的 DDP 任务中，autograd bucket 会让 collective 与部分反向过程重叠。可对实验 A 的小规模配置，在训练内记录取数、forward/backward、step 日志并对一个 rank 插入临时延迟。对含 GPU 的生产版用 CUDA event 或 profiler trace 验证 stream 上的执行，保持基线没有每 step 的额外设备同步和通信栅栏。采集全 rank 因果时间线时使用 step 编号对齐，同一 rank 内部使用单调时钟测时长，跨主机绝对时钟需校准。

| 现场证据组合 | 下一步 |
| --- | --- |
| 某 rank 的取数提前变慢，其他 rank 在同 step 等通信 | 以设备预置输入作对照，检查该 rank 的数据分片、均衡长度、worker CPU quota、存储和缓存 |
| 多 rank 同时出现通信耗时增长，输入阶段相近 | 对相同消息尺寸跑 NCCL 基准，比较机架、GPU/NIC 亲和与传输路径 |
| 延迟集中在 checkpoint step | 对比分片写入慢尾、存储限速、完整性发布和训练是否在等待 |
| 仅长样本 step 变慢 | 对照每 rank token 数和有效 batch，验证按 token 平衡能否降低 P95 |

资深面试里拿出一份有注入前后数据、一次消除数据慢尾的反证和一次 GPU/NIC 实测。变更 DataLoader 或梯度累积前先锁定模型一致性目标。提交训练优化时同时验收吞吐、P95 step 和验证集质量，以能回退的配置部署。[PyTorch Profiler](https://docs.pytorch.org/docs/stable/profiler.html)

<a id="review"></a>

## 资深岗位面试与复盘

- **32 卡吞吐不到 8 卡的两倍。** 固定可比 workload 与收敛目标，划分节点内与节点间 step。比较 NCCL、per-rank 慢尾、CPU/data、训练实际序列长度和临时文件吞吐。用对照实验验证换网卡、放置、bucket、累积或并行布局的收益。
- **恢复后 loss 陡升。** 比较恢复前后的全局步数、优化器状态、训练 LR、AMP、样本序号和数据版本。先恢复固定 world size 和 seed，再测弹性重启的真值对照。数据与 checkpoint 的语义变化必须可定位。
- **模型太大放不下，如何选 FSDP/ZeRO/TP/PP。** 给持久状态与峰值激活逐项预算；先说明交叉互联、内存和目标 throughput。FSDP/ZeRO 削减副本状态，TP 拆层内单实例大矩阵，PP 拆层组。给出实验计划、checkpoint 恢复、性能/成本曲线，以及出现尾延迟恶化时的退路。
- [ ] 正确计算三维并行下的有效全局 batch。
- [ ] 用本章实验复现 rank 失败并恢复，比对两个最终状态和日志。
- [ ] 用 09、10、19 的指标说明多卡场景的根因和反证，不只引用 GPU 利用率。

## 分层自测

1. **入门。** 将 (y=w×x) 的 x 改为 2、y 改为 4、w 从 0 开始、学习率保持 0.1。先求初始 loss 16 和梯度 -16，更新到 w=1.6 后预测 3.2，损失为 0.64。用 CPU 验证张量和更新过程。
2. **动手。** 两个 rank、每个 microbatch 4 条、需要全局 32 条再更新。思路是 (4×2×4)，需要累积 4 次。尝试模拟最后一个 rank 少一条样本，算对等平均和按有效样本数加权的差异。
3. **诊断。** 某步 rank 1 数据准备额外增加 80ms，rank 0 同步等了 82ms。用实验 C 画准备、进入同步和步结束三点，先找慢 rank 的第一个分歧，再用预制输入和 NCCL 基准做反证。
4. **资深。** 新训练将从 8 卡扩为 32 卡，既受显存限制又担心恢复。给出 DP/TP/PP 维度、显存与拓扑预算、相同全局任务的基线，写清 4 的检查点发布与加载协议。上线前注入单 rank 失败，报告恢复持续多久、丢多少步、验证集表现是否满足阈值。

## 官方参考

- [PyTorch DDP 设计](https://docs.pytorch.org/docs/stable/notes/ddp.html)
- [PyTorch torchrun 与容错](https://docs.pytorch.org/docs/stable/elastic/run)
- [PyTorch FSDP2 教程](https://docs.pytorch.org/tutorials/intermediate/FSDP_tutorial.html)
- [PyTorch Distributed Checkpoint](https://docs.pytorch.org/docs/stable/distributed.checkpoint.html)
- [PyTorch Tensor Parallel](https://docs.pytorch.org/docs/stable/distributed.tensor.parallel.html)
- [PyTorch Pipeline Parallel](https://docs.pytorch.org/docs/stable/distributed.pipelining.html)
- [DeepSpeed ZeRO](https://deepspeed.readthedocs.io/en/latest/zero3.html)
- [NCCL Troubleshooting](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/troubleshooting.html)
