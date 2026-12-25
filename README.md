# AI Infra 工程师学习与实践

从在本机运行一个 Python 预测服务开始，逐步学习容器化、Kubernetes 部署、GPU 调度、分布式训练和推理服务，最后设计一个能让多个团队提交任务、查看日志、管理配额的 AI 平台。

**[零基础路线](./Cloud%20Native%20GPU%20Scheduling/00_Start_Here.md)** · **[第一课](./Cloud%20Native%20GPU%20Scheduling/starter/README.md)** · [完整学习清单](./Cloud%20Native%20GPU%20Scheduling/AI_Infra_K8s_Plan.md) · [学习进度](./Learning_Progress.md)

## 第一次运行

准备 Python 3，在仓库根目录打开 PowerShell 或 Bash。第一课只用 Python 标准库，无需 GPU、Docker 或 Kubernetes。若系统使用 `python3`，将下面的 `python` 替换为 `python3`。

```sh
cd "Cloud Native GPU Scheduling/starter"
python -B model.py
python -B test_lab.py
python -B server.py
```

1. 模型从四条模拟样本中拟合一条直线。输入 5 张图片时，预测耗时为 11 毫秒。这个数值来自模型，实际请求耗时需要另测。
2. 测试结束时应显示 `OK`。日志里有意触发的 400 和 404，用来验证服务能否正确处理错误。
3. 看到 `Listening` 后，保持终端打开，在浏览器访问 <http://127.0.0.1:18090/predict?batch=5>。预期返回 `{"batch": 5, "predicted_ms": 11.0}`。
4. 把地址里的 `5` 改成 `8`，先猜结果，再访问。最后回到终端按 Ctrl+C 停止服务。

[第一课实验指南](./Cloud%20Native%20GPU%20Scheduling/starter/README.md) 还会带你区分参数错误、路径错误和连接失败，再把同一个服务部署到 Docker 和 Kubernetes。文档中的 Windows 与 WSL 绝对路径是示例，克隆到其他目录后请按实际位置替换。

## 21 章学习地图

零基础可以按 [00 的每日练习](./Cloud%20Native%20GPU%20Scheduling/00_Start_Here.md) 推进。已有基础时，先看右栏的验收任务，遇到困难再点开对应章节。

| 阶段 | 章节 | 独立验收任务 |
| --- | --- | --- |
| 运行与打包 | [01 Linux](./Cloud%20Native%20GPU%20Scheduling/01_Linux_Basics.md) · [02 Docker](./Cloud%20Native%20GPU%20Scheduling/02_Docker.md) | 从监听端口找到进程，把预测程序打包并核对容器内外的输出 |
| 集群与应用 | [03 集群架构与部署](./Cloud%20Native%20GPU%20Scheduling/03_K8s_Cluster.md) · [04 工作负载](./Cloud%20Native%20GPU%20Scheduling/04_K8s_Workloads.md) · [05 网络](./Cloud%20Native%20GPU%20Scheduling/05_K8s_Networking.md) | 部署两个副本，删除一个后追踪替代 Pod 和服务端点的变化 |
| 存储与治理 | [06 存储](./Cloud%20Native%20GPU%20Scheduling/06_K8s_Storage.md) · [07 资源调度](./Cloud%20Native%20GPU%20Scheduling/07_K8s_Scheduling.md) · [08 应用管理与权限](./Cloud%20Native%20GPU%20Scheduling/08_K8s_Management.md) | 验证重建后数据仍可读，区分权限拒绝、配额不足和调度失败 |
| GPU 算力池 | [09 GPU 与 CUDA](./Cloud%20Native%20GPU%20Scheduling/09_GPU_CUDA.md) · [10 GPU 管理](./Cloud%20Native%20GPU%20Scheduling/10_K8s_GPU.md) · [11 任务调度](./Cloud%20Native%20GPU%20Scheduling/11_AI_Scheduling.md) | 解释从设备发现到任务用卡的过程，分析有空卡却无法开工的原因 |
| 训练与推理 | [12 分布式训练](./Cloud%20Native%20GPU%20Scheduling/12_Distributed_Training.md) · [13 训练平台](./Cloud%20Native%20GPU%20Scheduling/13_Training_Platform.md) · [14 大模型推理](./Cloud%20Native%20GPU%20Scheduling/14_LLM_Inference.md) | 从检查点恢复训练，测量推理首字延迟和有效吞吐 |
| 监控与成本 | [15 可观测性](./Cloud%20Native%20GPU%20Scheduling/15_Observability.md) · [16 AI 平台指标](./Cloud%20Native%20GPU%20Scheduling/16_AI_Metrics.md) | 用指标和日志定位排队瓶颈，按任务核算 GPU 小时 |
| 平台研发 | [17 Kubernetes 二次开发](./Cloud%20Native%20GPU%20Scheduling/17_K8s_Development.md) · [18 平台后端](./Cloud%20Native%20GPU%20Scheduling/18_Platform_Backend.md) | 设计任务提交与取消流程，验证重试不会重复创建作业或扣减额度 |
| 规模化运营 | [19 高性能网络](./Cloud%20Native%20GPU%20Scheduling/19_HPC_Networking.md) · [20 高性能存储](./Cloud%20Native%20GPU%20Scheduling/20_HPC_Storage.md) · [21 GPU 集群优化](./Cloud%20Native%20GPU%20Scheduling/21_GPU_Cluster_Optimization.md) | 比较两套放置方案，评估节点故障后的服务容量、训练恢复时间与成本 |

## 如何积累项目证据

每次实验保留环境与版本、输入负载、预期结果、实际输出和复测结论。遇到故障时，记下第一条异常证据、如何排除其他原因，以及修复失败时怎样回退。

普通电脑可做本地服务、检查点恢复和调度模拟。多卡通信、RDMA 与真实集群吞吐需要相应硬件。整理[岗位作品集](./Cloud%20Native%20GPU%20Scheduling/AI_Infra_K8s_Plan.md#senior-ai-infra)时，分开标注本机实测、集群实测和设计推演。

## C++、CUDA 与 vLLM 专项

想深入 GPU 编程和推理引擎时，可结合第 09、14 章阅读 [C++ / CUDA / vLLM 学习路线](./C++%20And%20CUDA%20Programming/C++_CUDA_vLLM_Learning_Path.md)，用 [C++ / CUDA 学习清单](./C++%20And%20CUDA%20Programming/C++_CUDA_Study_Checklist.md) 记录练习进度。
