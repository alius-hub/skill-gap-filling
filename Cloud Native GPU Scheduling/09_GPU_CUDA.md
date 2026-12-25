# 09 GPU 与 CUDA 基础

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./08_K8s_Management.md) · [下一章](./10_K8s_GPU.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深岗位面试与复盘](#review)

<details>
<summary>展开本章 10 个知识点</summary>

- [1. GPU 基本架构](#topic-1)
- [2. GPU 显存与计算单元](#topic-2)
- [3. CUDA 基本概念](#topic-3)
- [4. NVIDIA Driver 与 CUDA 的关系](#topic-4)
- [5. cuDNN](#topic-5)
- [6. NCCL 集合通信](#topic-6)
- [7. PCIe / NVLink / NVSwitch](#topic-7)
- [8. FP32 / FP16 / BF16 / FP8](#topic-8)
- [9. nvidia-smi 使用与问题排查](#topic-9)
- [10. GPU 利用率与显存分析](#topic-10)

</details>

**先读懂实验里的量。** 张量可以先理解为带形状的一组数。例如两行三列共有六个元素，若每个占四个字节，原始数据占 24 字节。dtype 描述每个数用什么格式保存，kernel 是运行在 GPU 上的计算程序，显存是设备存放这些数和中间结果的空间。后面的 GPU UUID 用于辨认设备，避免把两张卡的记录混在一起。

**学习目标** 从驱动、运行库、CUDA kernel、显存和互联逐层验证 GPU 环境，测出端到端吞吐与 GPU 执行时间，并用证据区分显存容量、显存带宽、算力、主机开销和通信瓶颈。

## 环境与验收边界

| 环境 | 可以练习 | 高级实验前提 |
| --- | --- | --- |
| Ubuntu / WSL2 + CPU PyTorch | 张量、精度对比、Profiler CPU 活动、12 的 Gloo 分布式 | GPU 项标记为待验证 |
| 当前 GTX 1650 / WSL2 | 在框架构建覆盖设备架构且驱动兼容的前提下，验证单卡 CUDA、显存分配、定时与主机开销 | 不把设备名当作每种精度和每个工具的兼容性证据。NVML 指标可能由 WSL 限制 |
| 原生 Linux + 受支持数据中心 GPU | Nsight、DCGM、受支持的 BF16/FP8 路径、MIG、多卡 NCCL 和互联对照 | MIG、NVLink、GPUDirect RDMA 分别核对设备与节点支持 |

每次实验记录 GPU 型号与 UUID、计算能力、驱动、框架版本、镜像 digest、输入规模、dtype、预热次数和计时口径。记录理论带宽时注明十进制 GB/s，记录显存时注明 GiB 或 MiB。

## 从第一课走到 GPU

第一课的 [预测程序](./starter/README.md) 给 batch=5 返回 11.0。这个 11.0 是模型根据样本预测的毫秒数，真实请求耗时要另测。GPU 入门先沿同一条链问三件事。程序什么时候完成输入准备，什么时候设备完成计算，什么时候客户收到结果？

| 目标 | 阅读顺序 | 过关证据 |
| --- | --- | --- |
| 刚接触 | 先读 1～4，再看 9 中的判断表 | 能区分 CPU、GPU、显存、驱动和框架。没有显卡也能画出调用链 |
| 能动手 | 做实验 A 与 C，按 2、3、8 解释输出 | CPU 也可运行张量逻辑与 roofline 推演。测量 GPU 时间的结果只记到实际设备上 |
| 能诊断 | 回到 5～10 和实验 B | 拿同输入的两组时间线解释快慢，说明样本、单位、计算和接口能否对齐 |
| 能做设计 | 按 6、7 进入 [10 设备接入](./10_K8s_GPU.md) 和 [19 网络](./19_HPC_Networking.md) | 写出兼容矩阵、真实突发分布和上线回退阈值 |

## 核心知识

<a id="topic-1"></a>

### 1. GPU 基本架构

第一课让 CPU 计算 `2 × batch + 1`，收到一次请求只做几次运算。若要给一百万张图各做相同计算，每张图之间又没有依赖，就可以把独立计算拆给很多 GPU 线程。GPU 擅长同时执行大量相似的工作。每次提交工作、拷入数据和读回结果都需要时间，单个小请求未必更快。

例如给 1000 个 FP32 数各加 1，每线程处理一个元素，每个 block 设 128 个线程，则需要向上取整为 8 个 block。总共启动 1024 个线程，最后 24 个必须通过 `i < 1000` 跳过，否则会越界。若同一 warp 中奇偶元素走很长的不同分支，先运行一个分支时另一组线程可能闲置。若只在最后一个 warp 做边界判断，受影响范围较小。性能评审要看多少有效工作、是否有越界和真实耗时。一个 launch 看似用了很多线程，也可能只有很少有用输出。[NVIDIA CUDA SIMT 指南](https://docs.nvidia.com/cuda/cuda-programming-guide/02-basics/writing-cuda-kernels.html)

GPU 由多个 SM（Streaming Multiprocessor）组成。一次 kernel launch 定义 grid，grid 由 block 组成。一个 block 的线程在同一 SM 执行，SM 可以同时驻留多个 block，具体取决于每 block 的线程数、寄存器和共享内存用量。SM 按 warp 调度线程，NVIDIA CUDA 中一个 warp 通常为 32 线程。warp 内线程访问同一顺序路径时容易充分使用执行槽，分支分歧会使部分线程在某段指令期间被屏蔽。不同 warp 执行不同分支产生的影响与 warp 内分歧不同。

Occupancy 是驻留活跃 warp 数相对于硬件上限的比例。增加驻留 warp 能隐藏部分延迟，但如果一味降低每线程寄存器占用，局部变量溢出到 local memory 也可能拖慢 kernel。比较两种 block size 时，同时检查 kernel 时间、寄存器、内存吞吐和活动 warp。Tensor Core 能加速满足数据类型和布局条件的矩阵运算，GPU 产品名称无法证明任意 kernel 会走对应指令。

<a id="topic-2"></a>

### 2. GPU 显存与计算单元

显存是 GPU 可直接访问的设备内存，CPU 内存、GPU 显存和硬盘是三笔不同的资源。模型文件读自硬盘，在 CPU 上解码，再把参数放到设备。算子运行时既需要容得下数据，又需要把数据持续送到计算单元。扩容显存可能解决装不下的错误，计算没吃饱还需要检查传输效率。

假设一块设备只留出 2 GiB 给某段代码。一个 FP32 的 `1024 × 1024` 张量约为 4 MiB，两份输入加一份输出至少为 12 MiB。把两个维度各扩大 4 倍，每份就到 64 MiB，三份 192 MiB，算子工作区另外统计。即使总量远不到 2 GiB，若 32 个线程各读相距很远的地址，仍可能产生较多内存事务。比较按连续地址读与按大步幅读的同输出实验，先确认访存用时和带宽变化。按实际 dtype 重算全部常驻与峰值分配，才能决定是改布局、降低 batch 还是更换设备。

| 层次 | 可见范围 | 性能与容量观察 |
| --- | --- | --- |
| 寄存器 | 单线程 | 分配过多降低驻留 block 数。spill 时需检查 local memory 访问 |
| Shared Memory | 同一线程块 | 可显式重用 tile。并行访问不利的 bank 布局会增加压力 |
| L1 / L2 | 按架构分级 | 重复访问可能命中缓存，实际 DRAM 流量会小于逻辑字节数 |
| 设备全局内存 | GPU 设备与可访问进程 | 权重、激活、梯度、优化器状态、KV cache、工作区；跨线程连续访问通常更利于合并访存 |
| 主机内存 | CPU 与受支持的设备访问 | H2D / D2H 受节点互联和页锁定资源约束。数据移动要单独计时 |

用 roofline 初步判断瓶颈。理想算力上限近似为 `min(峰值 FLOP/s, DRAM 带宽 byte/s × 算术强度 FLOP/byte)`。例如假设有效带宽 600 GB/s、峰值 60 TFLOP/s，交点为 100 FLOP/byte。FP32 的向量加法每元素两次读和一次写、一次加法，粗略为 1/12 FLOP/byte，通常受数据移动影响。大矩阵乘法能重复使用已加载 tile，可能获得更高算术强度。面试时先说理论模型假设，再说明需用 profiler 观察实际字节和 kernel 时间。

容量预算分持久与峰值。7B 参数的 BF16 权重最低约 14 GB，尚需为激活、KV、通信、allocator 和临时工作区留空间。常见非分片混合精度 Adam 预算因实现而异，若每参数用 2 字节权重、2 字节梯度、4 字节主权重以及 8 字节 FP32 动量，合计约 16 字节/参数，另外计算激活和峰值临时缓冲。实际框架可能使用不同 dtype、融合优化器、分片或卸载，因此要测。

<a id="topic-3"></a>

### 3. CUDA 基本概念

CUDA 是 NVIDIA GPU 的软件执行平台。Python 里的 `x + y` 经 PyTorch 选择实现后，会把一个 kernel 放入设备的执行队列。可以把 stream 看成有顺序的工作单，同一条 stream 上前一步完成才轮到后一步。CPU 发出工作后，能先做别的事。需要读回结果时要等相应设备操作完成。

例如 CPU 记下 `t0`，提交一个实际需要约 3 ms 的 kernel，0.1 ms 后就得到“提交结束”。把 0.1 ms 当 GPU 耗时，会把吞吐高估。若下一条代码读张量标量，阻塞又转移到这一行，profiler 可能显示慢在打印附近。练习先比较提交前后，然后在同一 stream 记录起止 CUDA event，最后测整个请求。跨 stream 消费数据要建立明确的事件依赖。异步 H2D（从主机向设备复制）还要求主机缓冲区在复制完成前保持有效且未被改写。评估能否流水化时检查数据依赖和硬件是否支持重叠。[NVIDIA CUDA 异步执行](https://docs.nvidia.com/cuda/cuda-programming-guide/02-basics/asynchronous-execution.html)

kernel launch 通常相对 CPU 异步。同一 stream 的操作保持顺序，多个 stream 只有在依赖满足、硬件可并发且有资源时才重叠。跨 stream 传递张量应通过事件、等待和适当的内存生命周期管理建立依赖。页锁定主机内存和 non_blocking 复制可帮助 overlap，但实际是否与计算并行要看拷贝引擎、流布局、事件依赖和输入缓冲区是否提前准备好。

- **kernel 时间** 用同一 stream 上 CUDA event 计量，结束事件完成后方可读取。
- **端到端时间** 用主机时钟计量真实输入到输出，两端做合适同步，按需要纳入解码、H2D、D2H、序列化和排队。
- **隐式同步** 常见于把 GPU 张量拷回 CPU、读标量或显式同步，循环里每步 `loss.item()` 可能减少重叠。异步错误也可能在后来一次同步才浮现。定位练习可对当前进程设 `CUDA_LAUNCH_BLOCKING=1`，性能压测需去掉。

<a id="topic-4"></a>

### 4. NVIDIA Driver 与 CUDA 的关系

把驱动理解成应用通向 GPU 的接口。Toolkit 是开发与编译 CUDA 程序的一套工具，框架安装包则可能自带运行时依赖。容器把用户程序和库打包后仍需通过外面节点的驱动使用设备。判断能否运行要同时验证驱动、框架和实际 GPU 架构。

例如同一节点上 `nvidia-smi` 有设备列表，`nvcc --version` 却提示找不到命令。若当前 PyTorch 安装包带兼容运行库，第三节的加法仍可能通过。若要编译自定义 CUDA 扩展，需要另外安装相容 Toolkit。另一种情况是旧的量产镜像可跑，升级后新镜像报告 `no kernel image available`，先在同一节点分别测试两版镜像与最小算子，再核对 wheel 和扩展二进制的生成架构。WSL 下驱动来自 Windows，重复在发行版安装原生 GPU 内核驱动可能破坏路径。不要根据一个版本字符串直接决定装哪个包。[CUDA 版本兼容性](https://docs.nvidia.com/deploy/cuda-compatibility/)

在原生 Linux 上，内核驱动负责 GPU 设备与用户态 CUDA 驱动 API 的衔接。CUDA Toolkit 带编译器 `nvcc`、开发头文件和库。框架 wheel 可能自带 CUDA 运行依赖，常规使用不一定需要本地安装完整 Toolkit，编译自定义算子则要核对 `nvcc`、宿主编译器、运行库和构建目标。容器镜像带用户态环境，GPU 注入仍依赖节点上的兼容驱动和运行时配置。

| 命令或属性 | 回答的问题 |
| --- | --- |
| `nvidia-smi` | 驱动能否枚举设备。标题里的 CUDA Version 是驱动报告的 CUDA 支持信息 |
| `nvcc --version` | PATH 当前选中的 Toolkit 编译器版本 |
| `torch.version.cuda` | 当前 PyTorch 构建的 CUDA 版本，CPU build 通常是 None |
| `torch.cuda.is_available()` | 框架当前能否使用 CUDA，后续仍需真实算子测试 |
| `torch.cuda.get_device_capability(0)` 和 `torch.cuda.get_arch_list()` | 设备计算能力与当前库编译目标的线索。PTX JIT 和扩展可能有各自限制 |

在 WSL2 由 Windows 侧驱动向发行版暴露 CUDA 能力。学习 Toolkit 时根据 WSL 指南选择不覆盖驱动的安装项。向生产迁移前核对驱动最低要求、容器用户态版本、组件支持矩阵和实际 kernel 兼容性。遇到 `no kernel image is available`，即使 `nvidia-smi` 正常，也应检查框架 wheel 或单独扩展是否包含当前架构可用的代码。

<a id="topic-5"></a>

### 5. cuDNN

cuDNN 把图像卷积等常见神经网络算法封装为优化实现。一个卷积计算可以用不同方法得到相近结果，有的多占临时内存换更高吞吐，有的能适应较紧的显存。框架选择到哪个实现取决于算子、输入布局、dtype 和运行环境。

比如输入照片的张量形状为 `8 × 3 × 224 × 224`，用 16 个 `3 × 3` 滤波器，stride=1、padding=1，输出应为 `8 × 16 × 224 × 224`。保持输入和权重不变，在两种内存布局下先比输出误差，再分开统计第一批和预热后的 P95。若工作区从假设 64 MiB 升到 256 MiB，延迟改善 5%，上线要结合显存余量和 OOM 概率判断。只做矩阵乘或看 cuDNN 版本无法判断这次卷积用了哪个后端，用 profiler 核实实际 kernel。动态 shape 重复掉进选算法的冷路径时，也可先按形状分桶对照。[cuDNN 官方文档](https://docs.nvidia.com/deeplearning/cudnn/)

cuDNN 为卷积、归一化、注意力等深度学习操作提供优化路径。框架通常根据形状、dtype、布局、硬件能力和 workspace 预算选择实现。固定 shape 的训练可比较算法搜索与稳定后的吞吐，动态 shape 可能重复触发搜索。确定性训练有时排除高吞吐算法。用 `torch.backends.cudnn.version()` 记录版本。比较 CNN NCHW 和 channels-last 时，同时记录输出误差、冷启动、稳定耗时和显存峰值。GPU 上一次 `@` 运算可以验证 CUDA 张量计算。测试 cuDNN 时选择卷积等合适的算子，再通过 profiler 确认实际使用的后端。

<a id="topic-6"></a>

### 6. NCCL 集合通信

多个 GPU 进程各算一部分结果后需要交换数据。集合通信约定一组成员一起参加，规定每个成员拿到什么。DDP 里常见的是 AllReduce，各卡先计算自己的梯度，再一起汇总。应用要按训练目标选择求和或平均的归一化。

两 rank 的输入为 `[1, 2]` 和 `[3, 4]`。以 SUM 做 AllReduce，每个 rank 都拿到 `[4, 6]`。若做 SUM ReduceScatter 并各收一元素，rank 0 和 rank 1 分别取 `[4]` 和 `[6]`。再对这两个分片 AllGather，两边都会得到 `[4, 6]`。若一个 rank 进入下一步而另一边尚未走到同类 collective，前者可能先报告超时。先按相同步数核对各 rank 的操作、形状、dtype 和来源日志，再看网络。在全部正确参与后，才有理由比较跨机拓扑或调整消息桶大小。[NCCL 集合操作语义](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/usage/collectives.html)

| 操作 | 输出语义 | 训练中的例子 |
| --- | --- | --- |
| AllReduce | 每 rank 得到归约后的完整结果 | DDP 梯度同步，框架通常配合除以 world size |
| AllGather | 每 rank 收集所有 rank 的分片 | FSDP 在计算前物化参数分片 |
| ReduceScatter | 先归约，再给各 rank 一份结果 | FSDP 得到分片梯度 |
| Broadcast | 指定 rank 的数据发给组内其余 rank | 执行前对齐部分状态 |
| AllToAll | 按目标 rank 交换各自的分块 | 部分 MoE 实现的 token 路由 |

collective 选用何种算法和传输由消息量、拓扑与版本决定。ring AllReduce 粗略可拆成 reduce-scatter 与 all-gather。若组大小为 N、逻辑消息大小为 S，每 rank 理想发送字节约 `2 × (N−1)/N × S`，另考虑协议、并发和启动延迟。对 AllReduce 压测记下消息大小、平均用时、算法带宽和总线带宽定义，避免把两个值直接与硬件端口标称值比较。先做 rank 与设备分配，再用 12 和 19 的流程验证实际通信。

<a id="topic-7"></a>

### 7. PCIe / NVLink / NVSwitch

把机器画成一张地图，GPU、CPU、网卡是画出的点，PCIe、NVLink 和经过 NVSwitch 的通路是点之间的路。买了同型号卡并不能推出任意两张卡之间速度相同。两块 GPU 还可能分别贴近不同的 CPU 和 NIC，影响训练网络的数据路径。

假设复制 8 GB 的同机数据，有效吞吐 20 GB/s 的路径约花 0.4 秒，有效 100 GB/s 的路径约花 0.08 秒。这是下限估算，未计启动、同步、总线竞争和数据转换。对 4 张卡先记录 GPU UUID，查 `nvidia-smi topo -m`，再用两卡基准逐对验证。若只有频繁跨 CPU socket 的组合慢，先改 rank 到设备的映射。所有组合都低于前次性能时再查升温、时钟、并发任务和传输方式。把每层都通信的 TP 优先放在测出的快链路上，也要结合节点故障后还剩多少同拓扑容量。

PCIe 连接 NIC、GPU 和 CPU 等设备，能力由链路代际、宽度和实际训练状态决定。NVLink 是高带宽互联，NVSwitch 通过交换网络连接多 GPU；采购和调度要看机器具体拓扑。原生 Linux 可看 `nvidia-smi topo -m`，例如 `PIX` 表示经过单个 PCIe 桥，`SYS` 路径包含 NUMA 节点之间的系统互联，`NV#` 表示通过绑定的 NVLink 链路。将拓扑矩阵对照 `nvidia-smi -L` 的设备清单，区分快速 GPU 对与跨 CPU socket 路径。部分显示受 WSL 和设备支持限制。

选择任务放置时，优先在机内更快的域放频繁逐层通信的 TP 组。DP 跨节点时比较每步计算能覆盖多少梯度通信。对于 NCCL 数据面和 rendezvous 控制面，确认网卡、NUMA 和容器网络分别可用。

<a id="topic-8"></a>

### 8. FP32 / FP16 / BF16 / FP8

浮点格式用固定位数表示数值的大致范围和小数精度。范围太小时，极大的结果可能变成 Inf，极小的值可能被表示成零或精度极低。小数位减少时，彼此接近的数字可能舍入成同一个值。FP16、BF16 和 FP8 的差异同时影响数值稳定性、模型显存与 kernel 是否加速。

例如把一百万个 FP32 数存为 FP16，只计张量体积由 4,000,000 字节降到 2,000,000 字节。约 100,000 的数超出 FP16 的有限值范围，转为该格式可能是 Inf。BF16 可以保留下有限值，但其小数精度更低，近邻数仍可能落到同一值。训练前找含极大、极小及阈值附近的输入，比较 FP32 基线与混合精度输出、loss 与跳步。同样的存储节省不能推论速度放大到两倍，因为算子的累加格式、转换开销、带宽和硬件效率都会影响结果。

| 格式 | 每元素典型字节数 | 主要取舍 |
| --- | --- | --- |
| FP32 | 4 | 更细的有效精度与宽范围，显存和带宽成本较大 |
| FP16 | 2 | 比 BF16 的尾数更精细，指数范围较窄，训练常配动态 loss scaling |
| BF16 | 2 | 指数范围接近 FP32，尾数更短，要求后端有合适的实现 |
| FP8 | 1 | E4M3 和 E5M2 等编码在精度与范围上有差异，通常需缩放、校准与匹配硬件 |

AMP 自动按算子选择适当精度，训练权重、梯度、累加、优化器状态可有不同 dtype。FP16 训练检查 NaN/Inf、是否跳步和 loss scale。BF16 也需要看收敛和溢出。服务端验证吞吐时，用固定输入集对照任务质量、显存峰值和尾延迟。即使 CPU 能创建某种 dtype 张量，也不能据此声称 GPU 有原生加速。当前 GTX 1650 以 FP32 基线和实际可用的路径练习，不将新显卡原生 BF16 或 FP8 吞吐作为本机目标。

<a id="topic-9"></a>

### 9. nvidia-smi 使用与问题排查

`nvidia-smi` 是方便的设备观察工具。先用列表确认驱动看到了什么，再查显存、温度或进程。它显示的设备序号可能随环境改变，设备 UUID 适合做稳定的关联键。可见性由宿主、容器和应用三层共同决定。

例子是宿主能列出 GPU-111 与 GPU-222，Pod 申请一张，容器中只列出 GPU-222。PyTorch 仍可能称它为 `cuda:0`。这两个编号体系无需相等。若容器看不到设备，先查资源是否申请并实际分配，再查 runtime 注入。容器能列卡而应用不能运行时，收集实际 kernel 报错与框架 build。用查询命令时，从程序开始前到结束按时间采集几次 UUID、显存和活跃度，避免拿空闲瞬间判定卡未工作。WSL 遇到个别查询项是 N/A 时，保留支持的字段并结合 PyTorch 自检，不把指标缺失计为零。

~~~bash
nvidia-smi -L
nvidia-smi --query-gpu=index,uuid,name,driver_version,memory.total,memory.used,utilization.gpu --format=csv
nvidia-smi --query-compute-apps=gpu_uuid,pid,used_gpu_memory --format=csv
~~~

有的指标或进程字段在 WSL 中不可报或显示 N/A。采集时优先保留支持的字段。宿主机 PID 与容器 PID 可能属于不同命名空间。以整段时间窗内 GPU UUID、节点和 workload 来复核。单进程同时受 `CUDA_VISIBLE_DEVICES` 影响，逻辑 cuda:0 可对应宿主索引其他值。

| 症状 | 证据和处理 |
| --- | --- |
| 宿主无法枚举 | 原生 Linux 查驱动加载与设备，WSL 核对 Windows 驱动和发行版 GPU 接入 |
| 宿主可枚举，容器无法枚举 | 查 Engine 或 CRI 环境、Toolkit、容器请求和设备注入 |
| 容器可枚举，框架返回 False | 记录框架构建、驱动库加载和可见性环境 |
| 可创建 CUDA 张量，特定算子失败 | 收集最小算子示例、CUDA 错误、架构支持与 dtype |
| 稳态慢、跑久后变慢 | 对照功耗、温度、时钟、数据排队、PCIe 和每步时间 |

<a id="topic-10"></a>

### 10. GPU 利用率与显存分析

利用率、占用显存、实际完成的工作量是三件事。显存里可能长期放着模型但没有请求。GPU 也可能在采样窗口里一直执行少量短 kernel，吞吐仍远低于理论值。排查先问“用户在等什么”和“系统每秒完成多少”，再看设备数据。

假设服务在空闲时占 3 GiB、活跃度 0%，与实际空闲相符。压测后活跃度 85%，吞吐一直是 20 请求/秒、P95 继续上涨，则用固定输入分别量排队、CPU 预处理和执行。如果把输入预先放到卡上后吞吐涨至 32 请求/秒，说明端到端输入路径还有瓶颈。显存例子是删除张量后 allocated 从 2 GiB 降到 1 GiB，reserved 仍是 3 GiB。优先按时间和 GPU UUID 匹配 allocator、进程、其他库与整体占用，观察反复运行是否持续增长。以相同输入形状和并发复测，再决定是否需要调整 batch 或定位碎片。[PyTorch CUDA 内存管理](https://docs.pytorch.org/docs/stable/notes/cuda.html)

`utilization.gpu` 是采样窗口内 GPU 有工作执行的时间比例。高活动时间无法直接读出 FLOP 峰值利用率或 SM occupancy。显存总量与实际显存带宽同样需要分开分析。观察推理低利用率时先问是否有等候请求；训练低利用率要按 batch 阶段拆开输入准备、CPU 调度、H2D、前向、反向、通信与优化器。对 GPU 时间与端到端步时使用相同的请求负载。

PyTorch 的 allocated 统计张量当前占用，reserved 统计缓存分配器管理的内存。NVML 或 nvidia-smi 还可能包括非 PyTorch 分配、CUDA 上下文及其他进程。释放 Python 引用后 allocated 可能降低、reserved 保持，碎片化则要看 allocator 统计、可用块和不断变化的输入大小。以峰值指标、峰前时间线和 OOM 报错共同判断。日常看板同时查看 10 的设备与 Pod 归属，以及 15、16 的队列和作业时序。

<a id="practice"></a>

## 实践与自测

### 实验 A · 自检、warmup 与正确计时

使用已经安装 PyTorch 的本地虚拟环境。无 CUDA 则自动统计 CPU。将以下代码保存为 `gpu_baseline.py`，运行 `python gpu_baseline.py`。不需要数据集。

~~~python
import statistics
import time

import torch

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print("torch", torch.__version__, "cuda_build", torch.version.cuda, "device", device)
if device.type == "cuda":
    print("gpu", torch.cuda.get_device_name(), "capability", torch.cuda.get_device_capability())
    print("arch_list", torch.cuda.get_arch_list())

x = torch.ones((512, 512), device=device)
assert (x @ x)[0, 0].item() == 512
print("output_bytes", x.numel() * x.element_size())

def measure_ms(fn, repetitions=30):
    for _ in range(5):
        fn()
    results = []
    if device.type == "cuda":
        torch.cuda.synchronize()
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        torch.cuda.reset_peak_memory_stats()
        for _ in range(repetitions):
            start.record()
            fn()
            end.record()
            end.synchronize()
            results.append(start.elapsed_time(end))
    else:
        for _ in range(repetitions):
            start = time.perf_counter()
            fn()
            results.append((time.perf_counter() - start) * 1000)
    return statistics.median(results), sorted(results)[int(0.95 * (len(results) - 1))]

for label, op in [("matmul", lambda: x @ x), ("add", lambda: x + x)]:
    print(label, "median_ms, approx_p95_ms", measure_ms(op))
    if device.type == "cuda":
        print("peak_allocated", torch.cuda.max_memory_allocated(),
              "peak_reserved", torch.cuda.max_memory_reserved())
~~~

输出张量逻辑字节为 1,048,576，GPU 峰值会包含其他张量和分配影响。CUDA event 表示从该 stream 两个事件之间经过的设备时间，这个逐次同步实验测序列单算子延迟，不代表流水线吞吐。增加一个吞吐版本，在 N 次操作前后各同步一次，用总耗时除以 N，然后解释两种计时差异。使用环境变量 `CUDA_VISIBLE_DEVICES="" python gpu_baseline.py` 可在 Bash 中模拟设备对当前命令不可见，预期打印 CPU，其余设备状态不受影响。

### 实验 B · 用时间线验证瓶颈

1. 从相同模型、dtype、输入尺寸和 batch 建立基线。为吞吐采集固定时长和固定输入分布。
2. 依次只改一个变量。比较真实数据与直接驻留设备的数据，若后者明显提高吞吐，则进一步细分 I/O、预处理、H2D 和同步。比较不同 batch，若每步变慢但样本每秒提升，记录延迟预算。
3. 在支持的 GPU 上用 PyTorch Profiler 的 CPU/CUDA activities 或 Nsight Systems 观察 CPU 空档、CUDA kernel、传输与集合通信。将 trace 的时间区间与日志对齐。
4. 结束后退出进程，让分配器与上下文释放，评估显存是否返回其他基线值。保存运行命令、结果、失败日志和两组实验原始数据。工具 trace 可能影响性能，仅拿未启用 profiler 的运行作最终吞吐基线。

### 实验 C · 将 roofline 推导转换为上线决策

本节使用 Python 3 标准库先校验计算口径，再把样本数字替换成相同机器、相同 dtype 下的测量。准备一份逐阶段性能表，保留 batch、序列长度、是否命中缓存、P50/P95 以及数值误差。CUDA 环境用实验 A 的 event 和同步后的端到端时钟取样，用 Nsight Compute 取得设备级数据时另留未开 profiler 的基线。

以下样本数值为教学假设。FP32 向量长度为 2²²，算子对每元素两读一写。矩阵按 N×N FP32 GEMM 估算约 2N³ 次操作，理想逻辑流量覆盖两个输入与一个输出。缓存、重复访存、压缩、融合和实际 kernel 选择都会改变设备流量。以连续读写粗略估计上限，用 DRAM 计数和必要的 L2 指标复核。

~~~python
from math import isclose

def operator_rates(flops, bytes_moved, gpu_ms):
    seconds = gpu_ms / 1000
    return flops / seconds / 1e12, bytes_moved / seconds / 1e9

def serial_speedup(stages, accelerated_stage, acceleration):
    old_ms = sum(stages.values())
    new_ms = old_ms - stages[accelerated_stage] * (1 - 1 / acceleration)
    return old_ms, new_ms, old_ms / new_ms

peak_tflops = 60
peak_gbytes_per_s = 600
ridge = (peak_tflops * 1e12) / (peak_gbytes_per_s * 1e9)
print(f"roofline crossover: {ridge:.1f} FLOP/byte")

size = 2 ** 22
_, bandwidth = operator_rates(size, size * 3 * 4, 0.12)
n = 1024
gemm_flops = 2 * n ** 3
gemm_bytes_lower_bound = 3 * n ** 2 * 4
tflops, _ = operator_rates(gemm_flops, gemm_bytes_lower_bound, 0.40)
print(f"vector: {bandwidth:.1f} logical GB/s")
print(f"gemm: {tflops:.2f} TFLOP/s, ideal logical intensity {gemm_flops/gemm_bytes_lower_bound:.1f}")
stages = {"queue": 1.1, "prepare": 1.9, "copy": 1.4, "gpu": 4.6, "serialize": 1.0}
old, new, gain = serial_speedup(stages, "gpu", 2.0)
print(f"2x GPU speed: {old:.1f}ms -> {new:.1f}ms, {gain:.2f}x end-to-end")
assert isclose(new, 7.7)
~~~

预期交点为 100 FLOP/byte，向量逻辑带宽约 419.4 GB/s，GEMM 约 5.37 TFLOP/s，GPU 阶段减半以后总时延约为 7.7 ms。这个加速比只用于独立、无重叠的串行阶段。线上用请求级时序找关键路径。跨请求的 P95 相加会混合不同请求，不能估计服务整体 P95。

| 观察结果 | 对照实验 | 决策依据 |
| --- | --- | --- |
| 输入规模跨过缓存容量后带宽骤降 | 前后改变 tensor 大小，保留相同 kernel 和 dtype | 看到 DRAM 流量上升才将原因归到缓存失配。小尺寸也可能受 launch 开销支配 |
| event 时间下降，端到端变化很小 | 保持工作量与延迟窗口，单独替换数据输入与传输 | 先降低真正主导的准备、排队或复制时间 |
| 升精度路径提高 throughput 但模型误差上升 | 同 checkpoint 与数据跑任务指标和边界样本 | 以业务容差、显存峰值和 P95 联合判定 |
| 高频变动的 shape 让 P99 异常 | 固定 shape 与真实分布分别采样 | 查动态 kernel 选择、缓存未命中和重分配，按一项改动做回归 |

提交两组计时、一个假设和对应反证。人为将控制组的输入再做一次 CPU 往返，核对 GPU event 和客户端耗时哪些变化。结束进程释放显存，保留脱敏的原始数据、版本与回归阈值。

<a id="review"></a>

## 资深岗位面试与复盘

- **训练 GPU 活动时间高，扩 GPU 后吞吐涨幅很低。** 分开定义 samples/s、每步耗时、有效 batch 和规模效率。对照每 rank step 时间、NCCL 数据、拓扑和 DataLoader，定位是通信未覆盖、load skew、缓存命中变化还是批量小。用固定全局 batch 的强扩展实验和固定每卡 batch 的弱扩展实验验证。
- **显存报告 95%，应用说仅分配 60%。** 先对齐 GPU UUID、时间与单位。分别检查 allocator reserved、上下文、其他进程和通信工作区。通过固定与变化 shape 的对照实验判断碎片，避免直接依赖一次清缓存后的数据。
- **升级容器后驱动可见但第一个算子报错。** 在同一节点运行旧镜像与新镜像，固定输入与设备，检查 driver/build/arch 几列。验证镜像和设备交叉矩阵，按节点池灰度并保留兼容旧镜像。
- [ ] 用计时实验和一张表区分 kernel 延迟、端到端延迟和吞吐。
- [ ] 计算权重、优化器和激活各自的预算，说明假设并核对单位。
- [ ] 保存一次 WSL 与原生 Linux 能力对照，注明每个硬件相关结论的验证环境。

## 分层自测

1. **入门。** 启动了 8 个各有 128 个线程的 block，输入只含 1000 个数。哪些线程必须跳过，为什么一个小任务可能跑在 CPU 上更快？思路是算出 1024 与 1000 的差值，再把固定调用与传输成本加到 GPU 路径。
2. **动手。** 一个 `2048 × 2048` FP32 张量占多少空间，两份输入和一份输出最低多少，若转为 FP16 呢？思路是先乘元素数与每个元素字节，再除以 1024²，得到每份 16 MiB，两入一出 48 MiB，FP16 减半。workspace 和缓存另测。实验 A 将维度改小再验证打印值。
3. **诊断。** 新算子快了两倍，可服务 P95 只改善 3%。先比同一请求的 queue、prepare、copy、compute、serialize，再核对输入、并发和监控采样。用实验 C 算串行理想值，同时用实验 B 的同请求时间线找实际可缩短的路径。
4. **资深。** 需要支持两种卡和两套镜像时，列出驱动、构建架构、数值误差、显存预算、压测与回退的证据。设置一次设备看不到与一次能看见但 kernel 失败的对照。只有可见性在同层可比较，CUDA 正确性和尾延迟需要在指定硬件实测。

## 官方参考

- [CUDA Programming Guide 的 SIMT 与内存机制](https://docs.nvidia.com/cuda/cuda-programming-guide/)
- [CUDA Best Practices Guide](https://docs.nvidia.com/cuda/cuda-c-best-practices-guide/)
- [CUDA Compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/)
- [CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/)
- [PyTorch CUDA semantics](https://docs.pytorch.org/docs/stable/notes/cuda.html)
- [cuDNN Documentation](https://docs.nvidia.com/deeplearning/cudnn/)
- [NCCL Collective Operations](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/usage/collectives.html)
- [NVIDIA SMI Documentation](https://docs.nvidia.com/deploy/nvidia-smi/)
