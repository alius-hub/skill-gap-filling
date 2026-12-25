# C++ / CUDA / Triton 编号学习清单

> 目标：从 Python + Java 转向推理引擎、算子和框架研发，做到能写 C++17、能开发和分析 GPU 算子、能沿 vLLM / SGLang 调用链读到 kernel。
> 更新：2026-12-13。以下均为待学习任务，不代表已经掌握。
> 与[总体学习路线](./C++_CUDA_vLLM_Learning_Path.md)配合使用：本文件拆解知识点和验收任务；环境与实际完成情况记录在[学习进度](../Learning_Progress.md)。

## 1. 学习顺序与优先级

| 顺序 | 内容 | 优先级 | 通过标准 |
| --- | --- | --- | --- |
| 1 | C++17 语言与内存管理 | 必修 | 独立写出资源安全的 C++ 程序 |
| 2 | 构建、调试与并发 | 必修 | 能构建、测试、定位内存和线程问题 |
| 3 | GPU 架构与 CUDA 基础 | 必修 | 写出正确的基础 kernel |
| 4 | 算子优化与性能分析 | 必修 | 用测量解释两轮优化的收益 |
| 5 | PyTorch C++/CUDA 互操作 | 必修 | Python 可调用自定义 GPU 算子 |
| 6 | Triton | 必修 | 独立实现并调优融合算子 |
| 7 | Attention 与量化 | 项目重点 | 完成一个有测试和基准的专题项目 |
| 8 | vLLM / SGLang 源码 | 必修 | 追踪一个真实算子的完整调用链 |
| 9 | 框架与多 GPU 扩展 | 进阶 | 理解训练、通信和运行时边界 |

先完成第 2–7 节的基础，再进入大型项目。Attention 和量化项目先选一个做完整，之后再补另一个。

## 2. C++17 语言基础

### 2.1 类型、函数和对象

- [ ] 理解值、引用、指针、`const`、`constexpr`、`auto` 和类型转换。
- [ ] 掌握栈与堆、作用域、对象生命周期、数组与指针的区别。
- [ ] 掌握函数重载、默认参数、头文件声明与源文件定义。
- [ ] 理解类、构造/析构、成员初始化列表、访问控制、组合与继承。
- [ ] 理解虚函数、虚析构、动态多态，以及运行时开销。
- [ ] 理解未定义行为：越界、悬空引用、未初始化读取和有符号整数溢出。

### 2.2 所有权与资源管理——重点

- [ ] 掌握 RAII，用对象生命周期管理内存、文件、锁和 GPU 资源。
- [ ] 理解拷贝构造、拷贝赋值、移动构造和移动赋值；理解 Rule of Zero / Five。
- [ ] 理解左值/右值、`std::move` 与 `std::forward`；知道 move 不保证实际发生资源移动。
- [ ] 掌握 `unique_ptr`、`shared_ptr`、`weak_ptr`，识别循环引用。
- [ ] 理解异常安全、`noexcept` 和析构期间的错误处理。

### 2.3 STL 与现代 C++

- [ ] 熟悉 `vector`、`array`、`string`、`unordered_map`、`map`、`queue`。
- [ ] 理解迭代器失效、容器扩容、连续存储和缓存局部性。
- [ ] 掌握常用算法、lambda、捕获方式，以及引用捕获的生命周期风险。
- [ ] 掌握函数/类模板、模板特化、类型推导、可变参数模板基础。
- [ ] 能读懂 `type_traits`、`enable_if`、完美转发和编译期类型分派。
- [ ] 掌握 C++17 常用能力：结构化绑定、`if constexpr`、`optional`、`variant`、`string_view`；注意 view 不拥有数据。

**练习与验收：** 写一个具有明确所有权的二维 CPU Tensor，支持 shape、连续内存、移动语义和边界检查；用模板支持两种数值类型。能够解释每个资源由谁释放，以及传值、传引用和移动的区别。

## 3. C++ 工程、调试与并发

### 3.1 构建与链接

- [ ] 理解预处理、编译、汇编、链接，以及头文件、目标文件、静态库、动态库。
- [ ] 掌握 CMake target、include、依赖链接、Debug/Release 和编译选项。
- [ ] 能解释 undefined reference、重复定义、ODR 和基本 ABI 问题。
- [ ] 理解 host 编译器、nvcc、CUDA Toolkit、PyTorch 构建版本之间的兼容关系。

### 3.2 调试与测试

- [ ] 使用 gdb/lldb 断点、调用栈和变量检查，读懂崩溃现场。
- [ ] 使用 GoogleTest 或同类工具验证功能和边界条件。
- [ ] 使用 AddressSanitizer / UndefinedBehaviorSanitizer 检查 CPU 代码。
- [ ] 理解日志、错误码、异常与断言的适用范围。

### 3.3 CPU 并发

- [ ] 掌握 `thread`、`mutex`、`lock_guard`、`unique_lock`、`condition_variable`。
- [ ] 理解数据竞争、死锁、虚假唤醒和线程安全的对象生命周期。
- [ ] 理解 `atomic`、happens-before 和 acquire/release 的基本含义。
- [ ] 实现有界生产者/消费者队列，理解背压、退出和任务取消。

**验收：** 一个能用 CMake 构建的 C++17 仓库，包含测试、构建说明和一个可复现的调试案例。复杂无锁结构暂缓。

## 4. GPU 架构与 CUDA 编程基础

### 4.1 执行模型

- [ ] 理解 CPU/GPU 分工、SM、SIMT、warp、thread、block 和 grid。
- [ ] 使用一维/二维索引、边界判断和 grid-stride loop。
- [ ] 理解 warp divergence，以及 block 之间不能随意依赖执行顺序。
- [ ] 理解 `__host__`、`__device__`、`__global__` 和 kernel launch。

### 4.2 内存与同步

- [ ] 区分 global、shared、register、local memory 和缓存；理解寄存器溢出。
- [ ] 掌握分配、释放、Host/Device 拷贝和错误检查。
- [ ] 理解合并访存、对齐、共享内存 tiling 和 bank conflict。
- [ ] 掌握 block barrier、warp shuffle、active mask 和 atomic。
- [ ] 理解跨 block reduction 通常需要分阶段执行或适当原子操作。
- [ ] 理解 stream 顺序、event 依赖、异步拷贝、pinned memory 和资源生命周期。
- [ ] 避免在分支中错误使用 barrier，避免跨 stream 读写竞争。

### 4.3 数值基础

- [ ] 理解 FP32、FP16、BF16、INT8 的范围、精度和硬件支持差异。
- [ ] 理解低精度输入、FP32 累加、误差传播和归约顺序。
- [ ] 掌握 stable softmax、epsilon，以及绝对/相对误差检查。

**顺序练习：** Vector Add → Reduction → Transpose → tiled MatMul → Softmax → RMSNorm → RoPE。每项先写 CPU/PyTorch 参考实现，再写正确版本，最后优化。

## 5. CUDA 性能分析与优化

### 5.1 正确测量

- [ ] 使用 CUDA event 测 GPU 时间，完成 warmup，并明确同步位置。
- [ ] 将编译、首次初始化、数据拷贝和 kernel 执行时间分开报告。
- [ ] 使用多轮测量，记录中位数及波动，避免单次计时结论。
- [ ] 公平比较 dtype、shape、布局、设备和计算语义一致的实现。
- [ ] 同时观察 kernel 时间和端到端时间，解释两者差异。

### 5.2 定位瓶颈

- [ ] 用 Nsight Systems 看 CPU/GPU 时间线、空闲、拷贝和同步。
- [ ] 用 Nsight Compute 看带宽、计算利用率、寄存器、occupancy 和访存效率。
- [ ] 理解 arithmetic intensity 与 Roofline，判断计算受限或访存受限。
- [ ] 计算有效带宽：明确定义算法读写字节量，再除以 GPU 时间。
- [ ] 使用 Compute Sanitizer 排查越界与适用范围内的同步/共享内存竞争问题。

### 5.3 优化方法

- [ ] 比较 block size、每线程工作量、向量化和共享内存布局。
- [ ] 比较 warp/block reduction 与分阶段 reduction。
- [ ] 通过融合减少中间张量和 launch，记录额外寄存器开销。
- [ ] 理解 occupancy 并非越高越快；让指标服务于瓶颈判断。
- [ ] 进阶学习 Tensor Core、WMMA、流水线和异步拷贝；在支持的设备上验证。

**验收：** 至少一个算子保留 baseline 和两轮优化，写明假设、测量、指标变化与结论；不能只放“加速 X 倍”。

## 6. PyTorch C++ / CUDA 互操作

- [ ] 通过 `torch.utils.cpp_extension` 构建最小扩展，理解 JIT 编译与预编译包的差别。
- [ ] 学习 pybind11、ATen Tensor、`data_ptr`、shape、stride 和 contiguous。
- [ ] 校验 device、dtype、shape、布局，以及空张量和越界尺寸。
- [ ] 使用正确的 device guard 和当前 PyTorch CUDA stream，避免硬编码默认 stream。
- [ ] 理解 PyTorch dispatcher、自定义算子 schema 与 CPU/CUDA 注册。
- [ ] 理解 Fake/Meta 实现、`torch.compile` 集成和适用的算子注册检查。
- [ ] 推理项目先完成 forward；训练方向再补 autograd、backward 和梯度检查。

**验收：** 从 Python 调用 `fused_rms_norm(x, weight, eps)`，覆盖正确输入、错误输入和非默认 stream；与 PyTorch 参考结果比较，并记录编译方式和依赖版本。

## 7. Triton 编程

- [ ] 掌握 `@triton.jit`、`tl.program_id`、launch grid 和 `tl.constexpr`。
- [ ] 掌握 `tl.arange`、广播、pointer arithmetic、mask、`tl.load/store`。
- [ ] 掌握 `tl.sum/max`、`tl.dot`、block tiling 和累加精度。
- [ ] 理解 `num_warps`、`num_stages`、autotune 配置及其资源开销。
- [ ] 理解 stride、非整齐尺寸与尾部 mask，避免只支持单一对齐 shape。
- [ ] 理解融合边界；查看生成的 TTIR/TTGIR/PTX 与寄存器等信息。
- [ ] 在 PyTorch 调用侧理解 stream 行为；多 stream 属于运行时集成问题。

**练习顺序：** Vector Add → Softmax → RMSNorm → Bias + Activation → MatMul。随后完成第 8 或第 9 节项目。

**验收：** 独立修改 tile 和 warp 配置，能解释哪些输入规模变快、哪些变慢；与 PyTorch/CUDA 比较时报告相同计算语义。

## 8. Attention 专题项目

### 8.1 先补原理

- [ ] 写出 scaled dot-product attention，理解 Q/K/V、head dimension 和 tensor layout。
- [ ] 理解 causal mask、padding mask、MHA/MQA/GQA。
- [ ] 区分 prefill 和 decode 的计算量、访存量与 KV cache 使用方式。
- [ ] 理解 online softmax 的分块递推，解释如何避免保存完整注意力矩阵。
- [ ] 理解 FlashAttention 的 IO 优化思路，以及 PagedAttention 的 KV cache 地址映射；两者关注点不同。

### 8.2 分级实现

1. **基础版：** PyTorch 参考实现 + 小尺寸 Triton attention forward。
2. **增强版：** 分块、online softmax、causal mask，支持多组序列长度与 head dimension。
3. **进阶版：** decode attention 或简化 paged KV cache，补 GQA 与不规则长度。

**验收：** 检查不同形状、mask 和 dtype 的结果；报告时间、峰值显存和误差。先做正确的 forward，backward 和生产级 FlashAttention 全覆盖列为进阶任务。

## 9. 量化专题项目

### 9.1 必备概念

- [ ] 理解对称/非对称量化、scale、zero point、clamp 和舍入误差。
- [ ] 理解 per-tensor、per-channel、per-group，以及离线/动态量化。
- [ ] 区分 weight-only 与权重/激活均量化；理解 W8A8、W4A16 的含义。
- [ ] 理解 INT4 packing/unpacking、分组元数据、反量化和累加精度。
- [ ] 区分存储压缩收益与实际计算加速，结合目标硬件判断。

### 9.2 分级实现

1. **基础版：** PyTorch 参考 + Triton INT8 quantize/dequantize。
2. **增强版：** group-wise INT4 解包与反量化，覆盖尾组和不同 group size。
3. **进阶版：** 融合反量化 + MatMul，对比“先反量化再 MatMul”的时间和显存。

**验收：** 同时报告误差、权重与元数据占用、延迟；明确量化范围和舍入规则。不要把低比特存储直接等同于低比特硬件计算。

## 10. vLLM / SGLang 源码阅读

### 10.1 阅读方法

- [ ] 先选一个引擎，固定 tag/commit、依赖与硬件信息，再读另一个做对比。
- [ ] 从 RMSNorm/RoPE 等简单算子开始：Python 调用 → 注册/绑定 → C++ wrapper → CUDA/Triton kernel → 测试。
- [ ] 标注张量 shape、stride、dtype、设备、stream、launch 参数与模板实例化。
- [ ] 阅读 shape/dtype dispatch、向量化读取、归约、边界处理和错误检查。
- [ ] 用源码搜索追踪符号，不把某个版本的类名或目录当成永久结构。

### 10.2 推理主链路

1. 请求入口与输入处理。
2. Scheduler、continuous batching、prefill/decode。
3. KV cache 分配、block table、回收与显存预算。
4. Model runner、attention backend 选择和 kernel 分派。
5. CUDA Graph、动态 shape 和执行模式。
6. 采样、输出与性能指标；SGLang 再研究前缀缓存等机制。

**验收：** 输出一张请求调用链图、一篇算子逐段阅读笔记和一个带测试的小修改。若本机无法运行引擎，先做源码阅读和独立算子实验，运行验证留到受支持设备。

## 11. 硬件适配与进阶边界

现有记录为 GTX 1650 4GB、计算能力 7.5；这是历史记录，本清单未重新检测设备。

- [ ] 优先在本机做 C++、CUDA 基础、FP32 归约/归一化与小尺寸算子。
- [ ] 为 PyTorch、Triton、vLLM/SGLang 分别确认目标版本的 GPU 架构、驱动和 Toolkit 要求；PyTorch 能用 CUDA 不代表其他框架也兼容。
- [ ] 在支持的 GPU 上验证 Triton、现代 attention backend 和 Tensor Core 优化，不默认 GTX 1650 能运行所有教程。
- [ ] 模型权重能放入 4GB 不代表引擎一定能启动；还需 KV cache、激活和运行时工作区预算。
- [ ] 训练框架方向后续补 backward、梯度累积、混合精度、optimizer 与 activation checkpointing。
- [ ] 多 GPU 方向后续补 NCCL collective、通信/计算重叠和张量并行；复杂 CUTLASS、PTX 深度优化按岗位需要再学。

## 12. GitHub 交付与简历验收

优先形成两个完整作品：一个 C++/CUDA 扩展项目，一个 Triton Attention 或量化项目。基础练习可以放在同一仓库，避免维护大量只有示例代码的仓库。

每个作品都应具备：

1. 问题定义：算子公式、支持范围、shape/dtype/layout 限制。
2. 可复现环境：GPU、驱动、Toolkit、依赖版本与构建命令。
3. 正确性：参考实现、随机输入、边界尺寸、误差阈值和失败案例。
4. 性能：对照实现、warmup、重复次数、同步策略与多组输入结果。
5. 分析：优化前后代码、profile 证据、瓶颈和性能退化区间。
6. 文档：一条命令运行测试/benchmark，明确不支持的特性。
7. 简历材料：只写已验证的设备、输入规模与实测指标，不预填加速倍数。

## 13. 建议执行节奏

| 阶段 | 建议时间 | 核心交付 |
| --- | --- | --- |
| A | 第 1–3 周 | C++17、CMake、测试与资源管理练习 |
| B | 第 4–6 周 | CUDA 基础算子与一份优化报告 |
| C | 第 7–8 周 | PyTorch C++/CUDA RMSNorm 扩展 |
| D | 第 9–10 周 | Triton 基础算子与调优记录 |
| E | 第 11–13 周 | Attention 或量化专题项目 |
| F | 第 14–16 周 | 引擎源码笔记、小修改与作品整理 |

以上按每周约 8–12 小时估算，作为排期参考；每阶段以验收结果推进。源码中的简单算子阅读可从阶段 B 开始穿插进行。

## 14. 官方资料入口

1. [C++ 语言与标准库参考](https://en.cppreference.com/w/cpp)：按第 2 节知识点查阅。
2. [CUDA Programming Guide](https://docs.nvidia.com/cuda/cuda-programming-guide/index.html)：执行模型、内存与同步的主要参考；安装版本与在线文档可能不同。
3. [Triton 官方教程](https://triton-lang.org/main/getting-started/tutorials/)：覆盖基础算子到融合 attention，运行前检查示例设备要求。
4. [Triton Fused Attention](https://triton-lang.org/main/getting-started/tutorials/06-fused-attention.html)：用于第 8 节的分块 attention 阅读与对照。
5. [PyTorch 自定义 C++/CUDA 算子教程](https://docs.pytorch.org/tutorials/advanced/cpp_custom_ops.html)：用于扩展、注册与测试。
6. [vLLM CustomOp](https://docs.vllm.ai/en/stable/design/custom_op/) 与[贡献指南](https://docs.vllm.ai/en/latest/contributing/)：用于算子接入与提交前检查。
7. [SGLang 源码](https://github.com/sgl-project/sglang)：固定版本后搜索算子名称，追踪对应实现与测试。
