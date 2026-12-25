# GPU 性能分析与故障诊断

从一次训练变慢或推理超时出发，用时间线和设备记录判断瓶颈在数据输入、计算、通信还是硬件。

## 学习清单

- [ ] 阅读 [GPU 与 CUDA](../Cloud%20Native%20GPU%20Scheduling/09_GPU_CUDA.md)，理解 GPU 活动时间、显存占用和计算吞吐的区别。
- [ ] 用 Nsight Systems 对齐 CPU 提交、数据搬运和 GPU 执行，标记等待区间。
- [ ] 用 Nsight Compute 研究耗时最长的计算内核，比较优化前后的执行时间和结果。
- [ ] 对照 [高性能网络](../Cloud%20Native%20GPU%20Scheduling/19_HPC_Networking.md) 核实 NVLink、PCIe 和跨节点 RDMA 路径。
- [ ] 阅读 [GPU 集群优化](../Cloud%20Native%20GPU%20Scheduling/21_GPU_Cluster_Optimization.md)，关联 Xid 驱动事件、ECC 纠错记录和失败任务。

## 第一题 · GPU 为什么在等

假设一轮训练耗时 100 毫秒，其中 GPU 计算 60 毫秒，等待下一批数据 40 毫秒，两段没有重叠。即使计算时间减半，每轮仍需 70 毫秒。

先用预生成数据替代真实输入，保持模型与批量不变。如果等待明显缩短，继续分开测量读取、解码和传输。记录每次修改前后的时间线，并说明哪条证据支持你的判断。

[返回仓库首页](../README.md) · [学习进度](../Learning_Progress.md)
