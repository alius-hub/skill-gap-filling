# C++ / CUDA / vLLM 学习路线

> 新增：[C++ / CUDA / Triton 编号学习清单](./C++_CUDA_Study_Checklist.md)，细化语言基础、算子优化、Attention、量化、源码阅读和项目验收，建议按清单顺序执行。

> 目标：从 Python / Java 背景出发，补齐 C++、CUDA、GPU 算子、Python/C++/CUDA 互操作和推理引擎源码能力，形成可验证的 GitHub 项目与简历素材。

## 1. 硬件与环境基线

| 项目 | 当前状态 |
| --- | --- |
| GPU | NVIDIA GeForce GTX 1650 |
| 显存 | 4GB |
| 计算能力 | 7.5 |
| 运行环境 | Windows + WSL2 Ubuntu 26.04 |
| Windows / WSL 驱动 | 617.14 |
| WSL CUDA UMD | 13.4 |
| WSL CUDA Toolkit / nvcc | 12.4.131 |
| 第一学习模型 | Qwen/Qwen3-0.6B |
| 第二学习模型 | Qwen/Qwen3.5-0.8B |

硬件限制与学习策略：

- GTX 1650 没有 Tensor Core，优先学习 FP32/FP16、访存、共享内存、Warp 和 Roofline。
- 4GB 显存足够运行 Qwen3-0.6B，但不适合作为大模型训练或高并发服务设备。
- 大模型训练、多卡并行等内容以理解架构和源码为主，不依赖本机大规模实验。

## 2. GPU 日常操作

### 2.1 检查 GPU

```bash
nvidia-smi
nvcc --version
```

需要区分：

- `nvidia-smi` 中的 CUDA 13.4：驱动提供的 CUDA UMD 版本。
- `nvcc --version` 中的 CUDA 12.4：CUDA Toolkit 和编译器版本。

### 2.2 检查 PyTorch

```bash
python - <<'PY'
import torch

print("torch:", torch.__version__)
print("cuda:", torch.version.cuda)
print("available:", torch.cuda.is_available())
print("device:", torch.cuda.get_device_name(0))
print("capability:", torch.cuda.get_device_capability(0))
PY
```

预期关键输出：

```text
available: True
device: NVIDIA GeForce GTX 1650
capability: (7, 5)
```

### 2.3 编译第一个 CUDA 程序

最小向量加法：

```cuda
__global__ void add(float* a, float* b, float* c, int n) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) {
        c[i] = a[i] + b[i];
    }
}
```

编译运行：

```bash
nvcc add.cu -o add
./add
```

第一个程序只需要证明：

- CPU/GPU 数据拷贝正确。
- Kernel 能启动。
- 结果正确。
- 能使用 `cudaGetLastError()` 和 `cudaDeviceSynchronize()` 检查错误。

### 2.4 性能分析

```bash
nsys profile -o report ./add
ncu ./add
```

重点回答：

- 时间是花在计算、内存拷贝还是 Kernel 执行？
- 是否达到显存带宽上限？
- Shared Memory 是否存在 bank conflict？
- Occupancy 是否合理？
- Kernel launch 和同步开销有多大？

## 3. 分阶段学习路线

### 阶段 0：C++17 与工程基础

学习内容：

- RAII
- 引用、指针与移动语义
- `std::vector`、`std::unique_ptr`
- 类、继承与虚函数
- 模板基础
- `std::thread`、`mutex`、`condition_variable`
- CMake
- gtest
- gdb / lldb

阶段产出：

- 一个使用 CMake 和 gtest 的 C++ 项目。
- 能用 gdb 调试单线程和多线程问题。
- 理解 CUDA 和推理引擎代码中常见的 C++ 工程结构。

### 阶段 1：CUDA 编程基础

学习顺序：

1. Thread、Block、Grid
2. `threadIdx`、`blockIdx`、`blockDim`
3. Global Memory、Shared Memory、Register
4. Host/Device 内存拷贝
5. Stream 和 Event
6. Kernel launch 配置
7. Warp 与 warp-level primitive
8. Coalesced memory access
9. Shared memory tiling
10. Bank conflict
11. Atomic 操作
12. Warp shuffle reduction
13. CUDA 错误处理
14. 基础 benchmark

必做 Kernel：

- Vector Add
- Reduction
- Transpose
- MatMul
- Softmax
- LayerNorm / RMSNorm
- GEMV

每个 Kernel 记录：

- 输入规模
- GPU 时间
- 显存带宽
- 与 PyTorch 原生实现的差异
- Nsight 结论

### 阶段 2：代表性推理算子

推荐顺序：

1. Reduction
2. Softmax
3. LayerNorm / RMSNorm
4. GEMV
5. GEMM / MatMul
6. Transpose
7. Fused Bias + Activation
8. Fused Add + LayerNorm
9. RoPE
10. 简化版 Attention

优化目标：

- 减少显存读写。
- 使用 Shared Memory 做 tiling。
- 消除非合并访问。
- 降低 bank conflict。
- 理解 launch overhead 和 kernel 融合的边界。

示例目标：

```text
Naive:
    x = torch.bias_add(x, bias)
    x = F.gelu(x)

CUDA:
    一个 Kernel 完成 bias + GELU
```

需要解释为什么融合可能更快，以及什么规模下收益不明显。

### 阶段 3：PyTorch C++/CUDA Extension

学习内容：

- `torch.utils.cpp_extension.load`
- pybind11
- ATen Tensor
- CUDA Tensor data pointer
- CUDA Stream
- 自定义 autograd Function
- 前后向传播
- CPU/CUDA dispatch

推荐项目：

```text
pytorch-cuda-extensions/
├── csrc/
│   ├── rms_norm_cuda.cu
│   └── bindings.cpp
├── python/
│   └── fused_rms_norm.py
├── tests/
└── benchmarks/
```

目标接口：

```python
import torch
from fused_rms_norm import fused_rms_norm

x = torch.randn(4096, 1024, device="cuda")
y = fused_rms_norm(x, weight, eps)
```

该项目同时证明：

- C++17
- CUDA
- Python/C++ 互操作
- PyTorch 内部数据结构
- 正确性测试
- 性能分析

### 阶段 4：Triton

学习内容：

- `tl.program_id`
- Block 切分
- `tl.load` / `tl.store`
- Mask
- Reduction
- Softmax
- MatMul
- Autotune
- 多 Stream
- 与 CUDA 版本对比

推荐实现：

- Triton Vector Add
- Triton Softmax
- Triton RMSNorm
- Triton Fused Bias + Activation
- Triton MatMul

需要理解：

- Triton 如何生成 GPU 代码。
- 内存向量化如何发生。
- Shared Memory 和寄存器如何使用。
- Warp 如何调度。
- 性能瓶颈在哪里。

不要只停留在“Triton 能跑”，至少查看一次 TTGIR、LLVM IR 或 PTX。

### 阶段 5：Python/C++/CUDA 推理互操作

学习内容：

- pybind11
- TorchLibrary / dispatcher
- 自定义算子注册
- CPU/CUDA dispatch
- Stream、Event 和同步语义
- CUDA Graph
- Pinned Memory
- 动态 shape
- 显存管理

推荐项目：

1. 将 CUDA Kernel 注册为 PyTorch 自定义算子。
2. 让 `torch.compile` 或自定义后端调用该算子。
3. 实现简单显存复用或内存池。
4. 使用 Nsight 验证是否减少 Kernel launch 和数据拷贝。

### 阶段 6：vLLM 源码

第一份源码模型使用 Qwen3-0.6B，第二份使用 Qwen3.5-0.8B。

推荐调用链：

```text
API Server
  -> Request / Prompt / SamplingParams
  -> Scheduler
  -> Block Manager
  -> KV Cache Manager
  -> Model Runner
  -> Attention Backend
  -> Model Layers
  -> CUDA / Triton Kernels
```

重点问题：

- 请求如何进入 Scheduler？
- prefill 和 decode 如何区分？
- 多个请求如何组成 batch？
- KV cache 如何分块？
- PagedAttention 如何工作？
- Block Manager 如何分配和回收显存？
- Model Runner 如何准备张量？
- Attention backend 如何选择？
- CUDA Graph 在哪里使用？
- 显存不足时如何抢占或换出？

推荐阅读顺序：

1. `LLM` / `LLMEngine`
2. `Scheduler`
3. `BlockSpaceManager`
4. `KVCacheManager`
5. `ModelRunner`
6. Attention backend
7. Qwen3 model implementation
8. PagedAttention / FlashAttention 相关 Kernel
9. CUDA Graph
10. Metrics 和性能分析

Qwen3.5 第二阶段重点：

- Hybrid Gated DeltaNet + Gated Attention
- MTP
- 多模态和 text-only 模式
- 不同 Layer 的 KV cache 和状态管理
- 混合架构对 Scheduler 和内存管理的影响

## 4. 12 周执行计划

| 周次 | 主题 | 产出 |
| --- | --- | --- |
| 第 1–2 周 | C++17、CMake、gtest、CUDA 基础 | 可编译、可测试、可 profile 的 CUDA 项目 |
| 第 3–4 周 | MatMul、Softmax、RMSNorm、GEMV、Fused Kernel | 5–8 个带 benchmark 和 Nsight 报告的 Kernel |
| 第 5–6 周 | PyTorch Extension、pybind11、autograd、CUDA Stream | `fused_rms_norm` 自定义算子 |
| 第 7–8 周 | Triton Softmax、RMSNorm、MatMul、Autotune | Triton 算子仓库 |
| 第 9–10 周 | 请求生命周期、continuous batching、Paged KV Cache、Attention backend | vLLM 源码笔记和调用链图 |
| 第 11–12 周 | Qwen3-0.6B 实战、源码修改、benchmark、文档或 PR | 可展示的 GitHub 项目和源码分析文章 |

## 5. 最终 GitHub 项目布局

```text
cuda-kernels/
```

证明 CUDA 基础、优化和 Nsight 分析能力。

```text
pytorch-cuda-extensions/
```

证明 C++/CUDA/Python 互操作。

```text
triton-kernels/
```

证明现代 GPU Kernel 开发能力。

```text
vllm-source-notes/
```

证明理解推理引擎，而不只是会调用 API。

每个项目应包含：

- README
- 正确性测试
- benchmark
- 与 PyTorch / Triton / CUDA 的对比
- Nsight 或 profile 报告
- 硬件环境说明
- 已知限制和后续优化方向

## 6. 阶段验收标准

### CUDA 基础验收

- 能独立编译和调试 CUDA 程序。
- 能解释 Warp、Shared Memory、合并访问和 bank conflict。
- 能使用 Nsight 定位性能瓶颈。
- 能对同一个 Kernel 做至少两轮可解释的优化。

### PyTorch Extension 验收

- 能从 Python 调用自定义 CUDA 算子。
- 能处理 shape、dtype、device 和错误检查。
- 能完成正确性测试和性能对比。
- 能解释 Python 到 C++ 再到 CUDA 的调用过程。

### Triton 验收

- 能独立实现 Softmax、RMSNorm 和 MatMul。
- 能使用 Autotune。
- 能比较 Triton、CUDA 和 PyTorch 的性能。
- 能解释生成的 Kernel 为什么快或慢。

### vLLM 验收

- 能跑通 Qwen3-0.6B。
- 能画出一次请求从 API 到 Kernel 的完整调用链。
- 能解释 Scheduler、Block Manager、KV Cache 和 Model Runner 的职责。
- 能定位一个性能或显存问题，并给出验证方法。
- 能完成一个小型源码修改、测试、文档或 PR。
