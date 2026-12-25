# 技能补强学习进度

## 当前优先计划 · AI Infra 与 Kubernetes（2026-12-16）

先做 [第一课 · 本机预测服务](./Cloud%20Native%20GPU%20Scheduling/starter/README.md)，再按 [00 零基础路线](./Cloud%20Native%20GPU%20Scheduling/00_Start_Here.md) 练习。需要深入某个主题时打开 [01～21 完整清单](./Cloud%20Native%20GPU%20Scheduling/AI_Infra_K8s_Plan.md)。自己独立完成后再勾选。

- [ ] 第 1 天，启动服务、请求预测、区分 400、404 和连接失败。
- [ ] 第 1 周，读懂模型函数，独立增加一个测试用例。
- [ ] 第 2 周，在 Ubuntu 找到进程和端口，用 Git 保存修改，写一次故障复盘。
- [ ] 第 3～4 周，完成 Linux 健康检查脚本和容器化预测服务。
- [ ] 第 5～8 周，部署双副本，验证服务发现、数据持久化、权限和回滚。
- [ ] 进阶项目，完成监控、GPU 调度、训练恢复与推理压测，区分实测和推演。
- [ ] 平台项目，实现多租户任务 API 和控制器，保留测试、设计、故障与成本证据。
- [ ] 岗位准备，完成一次项目演示和系统设计面试，记录真实团队协作与生产责任。

## C++ / CUDA / vLLM 学习进度

> 最后更新：2026-12-06  
> 当前阶段：环境与模型准备；CUDA 学习尚未正式开始。  
> 详细路线见：[C++ / CUDA / vLLM 学习路线](./C++%20And%20CUDA%20Programming/C++_CUDA_vLLM_Learning_Path.md)

## 1. 当前总体状态

| 模块 | 状态 | 说明 |
| --- | --- | --- |
| GPU / WSL 验证 | 已完成 | GTX 1650 4GB 可在 WSL2 中正常使用 |
| CUDA Toolkit 验证 | 已完成 | nvcc 12.4.131 可用 |
| 模型路线确定 | 已完成 | Qwen3-0.6B 作为第一份 vLLM 源码模型，Qwen3.5-0.8B 作为第二阶段模型 |
| Qwen3-0.6B 下载 | 已完成 | 已保存到 D 盘并验证模型文件 |
| uv 公共缓存迁移 | 进行中 | `D:\uv-cache` 文件数已一致，尚未完成 checksum 级校验 |
| uv 管理 Python 迁移 | 未完成 | DrvFS 符号链接兼容问题导致目标目录不完整，计划改用 uv 直接重建 |
| 旧 vLLM 环境清理 | 待执行 | `/home/xchenc/vllm` 仍保留，待迁移验证后删除 |
| 版本化 vLLM 环境 | 待执行 | 计划创建 `D:\AIGC_PRJ\envs\vllm-<version>` |
| C++17 / CMake / gtest | 未开始 | 下一步学习内容 |
| CUDA Kernel | 未开始 | 尚未建立 CUDA 练习项目 |
| PyTorch C++/CUDA Extension | 未开始 | 尚未开始 |
| Triton | 未开始 | 尚未开始 |
| vLLM 源码阅读 | 未开始 | 已确定路线和模型，尚未开始逐模块阅读 |

## 2. 环境与模型准备清单

### 2.1 已完成

- [x] 确认 Windows 驱动版本为 617.14。
- [x] 确认 WSL 可以看到 NVIDIA GeForce GTX 1650。
- [x] 确认 GPU 显存为 4GB，计算能力为 7.5。
- [x] 确认 WSL CUDA UMD 为 13.4。
- [x] 确认 WSL CUDA Toolkit / nvcc 为 12.4.131。
- [x] 确认现有 PyTorch 可以通过 CUDA 调用 GPU。
- [x] 确定第一份模型为 `Qwen/Qwen3-0.6B`。
- [x] 确定第二份模型为 `Qwen/Qwen3.5-0.8B`。
- [x] 下载 `Qwen/Qwen3-0.6B` 到 `D:\AIGC_PRJ\models\Qwen\Qwen3-0.6B`。
- [x] 验证 `config.json`、`model.safetensors` 和 tokenizer 文件存在。
- [x] 确认模型架构为 `Qwen3ForCausalLM`，28 层，hidden size 1024，bfloat16。
- [x] 确认公共 uv 缓存目标路径为 `D:\uv-cache`。
- [x] 确认 uv 管理 Python 目标路径为 `D:\uv-python`。
- [x] 确认多版本 vLLM 环境放在 `D:\AIGC_PRJ\envs\vllm-<version>`。

### 2.2 进行中

- [ ] 对 `D:\uv-cache` 做 checksum 或 rsync dry-run 校验。
- [ ] 删除不完整的 `/mnt/d/uv-python`。
- [ ] 使用 uv 直接向 `/mnt/d/uv-python` 安装 Python 3.12。
- [ ] 验证 `uv cache dir` 指向 `/mnt/d/uv-cache`。
- [ ] 验证 `uv python dir` 指向 `/mnt/d/uv-python`。

### 2.3 待执行

- [ ] 在 WSL `~/.bashrc` 中加入：
  ```bash
  export UV_CACHE_DIR=/mnt/d/uv-cache
  export UV_PYTHON_INSTALL_DIR=/mnt/d/uv-python
  ```
- [ ] 校验成功后删除 `/home/xchenc/.cache/uv`。
- [ ] 校验成功后删除 `/home/xchenc/.local/share/uv/python`。
- [ ] 校验成功后删除 `/home/xchenc/vllm`。
- [ ] 清理第一次错误迁移留下的 `/mnt/d/AIGC_PRJ/cache/uv`。
- [ ] 清理第一次错误迁移留下的 `/mnt/d/AIGC_PRJ/cache/uv-python`。
- [ ] 创建 `D:\AIGC_PRJ\envs\vllm-0.30.0`。
- [ ] 在版本化环境中验证 PyTorch CUDA 和 vLLM。
- [ ] 使用 Qwen3-0.6B 跑通第一次 vLLM 推理。

## 3. 学习清单

### 阶段 0：C++17 与工程基础

- [ ] 掌握 RAII、引用、指针和移动语义。
- [ ] 掌握 `std::vector`、`std::unique_ptr`。
- [ ] 理解类、继承、虚函数和模板基础。
- [ ] 掌握 `std::thread`、`mutex`、`condition_variable`。
- [ ] 能使用 CMake 构建 C++ 项目。
- [ ] 能使用 gtest 编写单元测试。
- [ ] 能使用 gdb 调试单线程和多线程问题。
- [ ] 建立第一个 C++ 练习仓库。

### 阶段 1：CUDA 编程基础

- [ ] 理解 Thread、Block、Grid。
- [ ] 掌握 `threadIdx`、`blockIdx`、`blockDim`。
- [ ] 理解 Global Memory、Shared Memory、Register。
- [ ] 能完成 CPU/GPU 内存拷贝。
- [ ] 理解 Stream 和 Event。
- [ ] 能正确配置 Kernel launch。
- [ ] 理解 Warp 和 warp-level primitive。
- [ ] 理解合并访问。
- [ ] 理解 Shared Memory tiling。
- [ ] 能识别和优化 bank conflict。
- [ ] 掌握 Atomic 操作。
- [ ] 掌握 Warp shuffle reduction。
- [ ] 能进行 CUDA 错误检查。
- [ ] 完成 Vector Add。
- [ ] 完成 Reduction。
- [ ] 完成 Transpose。
- [ ] 完成 MatMul。
- [ ] 完成 Softmax。
- [ ] 完成 LayerNorm / RMSNorm。
- [ ] 完成 GEMV。

### 阶段 2：代表性推理算子

- [ ] 完成 Fused Bias + Activation。
- [ ] 完成 Fused Add + LayerNorm。
- [ ] 完成 RoPE。
- [ ] 完成简化版 Attention。
- [ ] 每个算子都有正确性测试。
- [ ] 每个算子都有 benchmark。
- [ ] 每个算子都有 Nsight 分析记录。

### 阶段 3：PyTorch C++/CUDA Extension

- [ ] 掌握 `torch.utils.cpp_extension.load`。
- [ ] 掌握 pybind11。
- [ ] 理解 ATen Tensor。
- [ ] 理解 CUDA Tensor data pointer。
- [ ] 理解 CUDA Stream。
- [ ] 能编写自定义 autograd Function。
- [ ] 完成 `fused_rms_norm` 自定义算子。
- [ ] 完成 Python 调用 CUDA 的正确性测试。
- [ ] 完成与 PyTorch 原生算子的性能对比。

### 阶段 4：Triton

- [ ] 掌握 `tl.program_id`。
- [ ] 掌握 Block 切分。
- [ ] 掌握 `tl.load` / `tl.store` 和 Mask。
- [ ] 完成 Triton Vector Add。
- [ ] 完成 Triton Softmax。
- [ ] 完成 Triton RMSNorm。
- [ ] 完成 Triton Fused Bias + Activation。
- [ ] 完成 Triton MatMul。
- [ ] 掌握 Autotune。
- [ ] 查看并理解 TTGIR、LLVM IR 或 PTX。
- [ ] 完成 Triton、CUDA、PyTorch 三方性能对比。

### 阶段 5：推理引擎互操作

- [ ] 掌握 pybind11 在推理引擎中的使用方式。
- [ ] 理解 TorchLibrary / dispatcher。
- [ ] 能注册自定义 PyTorch 算子。
- [ ] 理解 CPU/CUDA dispatch。
- [ ] 理解 Stream、Event 和同步语义。
- [ ] 理解 CUDA Graph。
- [ ] 理解 Pinned Memory。
- [ ] 理解动态 shape。
- [ ] 实现简单显存复用或内存池。

### 阶段 6：vLLM 源码

- [ ] 跑通 Qwen3-0.6B vLLM 推理。
- [ ] 理解 `LLM` / `LLMEngine`。
- [ ] 理解 `Scheduler`。
- [ ] 理解 `BlockSpaceManager`。
- [ ] 理解 `KVCacheManager`。
- [ ] 理解 `ModelRunner`。
- [ ] 理解 Attention backend。
- [ ] 阅读 Qwen3 model implementation。
- [ ] 阅读 PagedAttention / FlashAttention 相关 Kernel。
- [ ] 理解 CUDA Graph 在 vLLM 中的使用。
- [ ] 画出一次请求从 API 到 Kernel 的完整调用链。
- [ ] 能解释 prefill、decode、continuous batching 和 Paged KV Cache。
- [ ] 完成一个性能或显存问题分析。
- [ ] 完成一个小型源码修改、测试、文档或 PR。

## 4. 项目进度

| 项目 | 状态 | 下一步 |
| --- | --- | --- |
| `cuda-kernels` | 未创建 | 完成 CUDA 基础后创建，先加入 Vector Add 和 Reduction |
| `pytorch-cuda-extensions` | 未创建 | 完成 CUDA Kernel 后创建，先实现 `fused_rms_norm` |
| `triton-kernels` | 未创建 | 完成 PyTorch Extension 后创建 |
| `vllm-source-notes` | 未创建 | 跑通 Qwen3-0.6B 后创建，先整理请求调用链 |

## 5. 学习日志

| 日期 | 内容 | 结果 |
| --- | --- | --- |
| 2026-12-06 | 检查 GPU、驱动、WSL 和 CUDA 环境 | 确认 GTX 1650 4GB 可在 WSL2 中使用，nvcc 12.4.131 可用 |
| 2026-12-06 | 确定 vLLM 学习模型 | 选择 Qwen3-0.6B 作为第一份源码模型，Qwen3.5-0.8B 作为第二阶段模型 |
| 2026-12-06 | 下载 Qwen3-0.6B | 已保存到 `D:\AIGC_PRJ\models\Qwen\Qwen3-0.6B` 并验证文件 |
| 2026-12-06 | 规划多版本 vLLM 环境 | 确定公共缓存、Python、环境和版本相关缓存的目录布局 |
| 2026-12-06 | 开始迁移 uv 缓存和 Python | uv 缓存文件数已一致；uv Python 因 DrvFS 符号链接问题未完成 |
| 2026-12-06 | 整理学习路线 | 建立 C++/CUDA/Triton/vLLM 的 12 周学习计划和项目验收标准 |

## 6. 下一步优先级

1. 完成 uv 缓存校验。
2. 使用 uv 重建 `/mnt/d/uv-python`。
3. 更新 `~/.bashrc` 的 uv 路径。
4. 清理旧环境和错误迁移副本。
5. 创建版本化 vLLM 环境。
6. 开始阶段 0：C++17、CMake、gtest。
7. 建立 `cuda-kernels` 仓库，从 Vector Add 和 Reduction 开始。
