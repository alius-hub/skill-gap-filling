# 推理引擎内部原理

沿着一次文本生成请求，追踪引擎如何排队、处理输入、管理显存和逐步返回结果。

## 学习清单

- [ ] 从 [大模型推理服务](../Cloud%20Native%20GPU%20Scheduling/14_LLM_Inference.md) 的 CPU 流式实验开始，区分首个内容到达和完整响应结束。
- [ ] 用一条短请求画出 Prefill 和 Decode，标出哪些中间结果会写入 KV Cache。
- [ ] 画出 PagedAttention 的逻辑块与物理块映射，计算最后一个块的空闲空间。
- [ ] 比较固定批处理与连续批处理，观察长短请求混合时的等待时间。
- [ ] 结合 [AI 平台指标](../Cloud%20Native%20GPU%20Scheduling/16_AI_Metrics.md) 评估预填充与解码分离时的数据传输开销。
- [ ] 按 [C++、CUDA 与 vLLM 路线](../C++%20And%20CUDA%20Programming/C++_CUDA_vLLM_Learning_Path.md) 固定源码版本，追踪一个请求的调度与释放过程。

## 第一题 · 一条请求占几个缓存块

假设每个块容纳 16 个 token，当前要缓存 35 个 token，暂不考虑前缀共享。需要 3 个块，共 48 个位置，最后一个块空余 13 个位置。

继续生成 13 个 token 后，第三块恰好填满。再生成一个就要申请第四块。画出这三个时刻的块表，并标出请求结束后哪些块可以回收。

[返回仓库首页](../README.md) · [学习进度](../Learning_Progress.md)
