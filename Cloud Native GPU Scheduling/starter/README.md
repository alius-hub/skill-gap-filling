# 第一课 · 让一个模型回答你的请求

[回到零基础路线](../00_Start_Here.md) · [完整知识清单](../AI_Infra_K8s_Plan.md)

**今天只做第一部分，约 30～45 分钟。** 准备一个 Windows PowerShell 窗口。按 Win 键，输入 PowerShell，打开普通窗口即可。灰色代码框里的命令逐行复制，按回车执行。暂时不用打开 Ubuntu、Docker 或 Kubernetes。

## 第一部分 · 在自己的电脑上运行

### 1. 先猜，再运行

假设一个识别图片的程序处理一批图片需要一定时间。我们给电脑四条虚构记录，让它预测第五条。

| 图片数量 | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- |
| 耗时（毫秒） | 3 | 5 | 7 | 9 | 你猜是多少？ |

```powershell
Set-Location -LiteralPath 'D:\ResumeAndCareerGrowth\Skill Gap Filling\Cloud Native GPU Scheduling\starter'
Get-ChildItem -Name
python --version
python -B model.py
```

第一行把终端切换到实验文件夹。第二行列出文件，应能找到 [model.py](./model.py) 和 [server.py](./server.py)。第三行检查运行 Python 程序的工具。最后一行执行模型文件，`-B` 用来避免生成缓存文件。若找不到 `python`，试一下 `py -3 --version`，能显示 Python 3 版本就把后面的 `python` 换成 `py -3`。

```text
slope = 2.0 intercept = 1.0
batch = 5, predicted_ms = 11.0
```

把直线想成“固定准备时间 + 每张图增加的时间”。模型从数据算出固定时间为 1，每张图增加 2。**从样本得到这两个数叫训练，使用这两个数算出 5 张图需要 11 毫秒叫推理。** 这是最简单的线性回归。这里的 11 是预测值，真实机器上的耗时需要另外测量。

打开 model.py，从末尾往上读三处即可。`predict(5)` 把 5 交给一个叫 predict 的函数，`return` 将结果交还给调用者，`fit(SAMPLES)` 从样本中求出参数。今天先跳过拟合公式。

### 2. 把一次计算变成随时可以调用的服务

在刚才的窗口 A 执行下面一行。

```powershell
python -B server.py
```

看到 `Listening on 127.0.0.1:18090` 后保留这个窗口。程序正在等待请求，所以暂时没有新的命令提示符。正在运行的程序叫**进程**。打开第二个 PowerShell 窗口 B，请求服务。B 不需要切换目录。

```powershell
curl.exe --noproxy "*" -i "http://127.0.0.1:18090/health"
curl.exe --noproxy "*" -i "http://127.0.0.1:18090/predict?batch=5"
```

`curl.exe` 扮演客户端，`--noproxy "*"` 使本次本机请求直连，`-i` 让你看到状态行和响应头。第一条返回 `{"status": "ready"}`。第二条应有 `200 OK`，末尾的 JSON 文本为 `{"batch": 5, "predicted_ms": 11.0}`。回窗口 A，找到包含相同路径和状态码的日志。

| 地址的一部分 | 含义 | 用自己的话记 |
| --- | --- | --- |
| `http://` | 请求与响应遵循的协议 | 怎么讲话 |
| `127.0.0.1` | 本机回环地址 | 找哪台机器 |
| `18090` | TCP 端口 | 敲哪扇门 |
| `/predict` | 接口路径 | 想让服务做什么 |
| `?batch=5` | 查询参数 | 提供什么输入 |

试着把 5 换成 8。先心算，后执行。如果能解释结果，继续下一步。服务对外约定的路径、参数、返回值和错误就是这个小项目的 API。

### 3. 亲手制造三个不同的错误

保持 A 运行，在 B 执行前两条。先看看 A 有没有出现新日志。

```powershell
curl.exe --noproxy "*" -i "http://127.0.0.1:18090/predict?batch=0"
curl.exe --noproxy "*" -i "http://127.0.0.1:18090/predcit?batch=5"
```

第二条故意把 predict 拼错。现在切回 A，按 **Ctrl+C** 停止服务。回 B 再执行下面一条。

```powershell
curl.exe --noproxy "*" --max-time 5 -i "http://127.0.0.1:18090/health"
```

| 结果 | 证据说明什么 | 你的修复 |
| --- | --- | --- |
| 400 | 服务收到请求，参数不符合要求 | batch 只传一个 1 到 32 的整数 |
| 404 | 服务收到请求，找不到对应路径 | 检查 predict 拼写 |
| 连接失败，没有 HTTP 状态码 | 这次没连上服务，应用没机会返回 400 或 404 | 在 A 重新启动，确认地址和端口，重试健康检查与预测 |

如果启动时提示端口占用，在 A 执行 `$env:LAB_PORT = "18091"` 再启动，把 B 所有请求中的端口也换为 18091。不要结束陌生进程。实验结束可关闭这两个窗口。

### 4. 今天怎么知道自己学会了

在 A 停止服务后运行下面的测试。它会自己临时启动一个服务，使用系统分配的空闲端口并在测试结束时关闭。

```powershell
python -B test_lab.py
```

出现 `Ran 2 tests` 和 `OK` 就是通过。两个测试分别检查模型和接口，后者包括 10 种请求，出现预期的 400 和 404 也是通过的一部分。自动测试通过后，合上说明，自己再启动一次并请求预测。

- [ ] 能说出模型从四条记录中学到的两个数。
- [ ] 不看示例，成功预测 8 张图片的耗时。
- [ ] 能用窗口 A 的日志分辨“路径错了”和“程序停了”。
- [ ] 能停止服务、重新启动，再用同一个请求证明恢复。

写下三行笔记即可。记录你输入了什么、看到什么、由此能推断什么。例子是“请求拼错的路径得到 404，A 有对应日志，所以这次网络连通，先改路径”。

**今天到这里就可以停。** 明天按 [第 2 天练习](../00_Start_Here.md#week-one) 读懂一个 Python 函数。

## 第二部分 · 学到 02 时装进容器

以下使用 Ubuntu / WSL2 的 Bash。先完成 [02 的基础镜像实验](../02_Docker.md)，确认同一终端里的 `docker info` 可连接 Linux 容器引擎。此目录的镜像叫 `batch-demo:v1`。02 和 03 原有的 `lab-api:v1` 用于静态健康检查，两者分开保留。

```bash
cd '/mnt/d/ResumeAndCareerGrowth/Skill Gap Filling/Cloud Native GPU Scheduling/starter'
docker build -t batch-demo:v1 .
docker run --rm -d --name batch-demo-local -p 127.0.0.1:18092:8000 batch-demo:v1
curl --noproxy '*' -i 'http://127.0.0.1:18092/predict?batch=5'
docker logs batch-demo-local
docker stop batch-demo-local
```

等程序输出 Listening 后再请求。若容器名冲突，先核实已有容器用途，换个实验名并同步修改后两条命令。读 [Dockerfile](./Dockerfile)，找到复制的两个文件。容器内进程监听 8000，宿主机只在本机地址发布 18092，预测仍应是 11。`--rm` 让测试容器在停止后自动移除，镜像仍在。

## 第三部分 · 学到 03～05 时交给 Kubernetes

完成 [03 的 kind 建群步骤](../03_K8s_Cluster.md)，在同一 Bash 环境、同一 starter 文件夹操作。先看集群名称与三个节点的 Ready 状态。仅在自己的实验集群继续。首次运行时创建专用命名空间，若已存在先确认归属。

```bash
kubectl --context kind-infra-lab get nodes
kind load docker-image batch-demo:v1 --name infra-lab
kubectl --context kind-infra-lab create namespace batch-study
study() { kubectl --context kind-infra-lab -n batch-study "$@"; }
study apply -k .
study rollout status deployment/batch-demo --timeout=120s
study get pods,svc -o wide
study get endpointslices -l kubernetes.io/service-name=batch-demo
```

读 [k8s.yaml](./k8s.yaml)，用手指顺着 `replicas: 2` 找到两个 Pod，再把 Service 选择的 `app: batch-demo` 与 Pod 标签对照。镜像策略 Never 表示只使用节点已有镜像。如果出现 ErrImageNeverPull，核对镜像名、标签和加载的集群。[kind 镜像加载说明](https://kind.sigs.k8s.io/docs/user/quick-start/#loading-an-image-into-your-cluster)

**先从集群内部请求服务。** 让一个副本充当客户端，使用同命名空间的服务名访问 80 端口，观察是否得到相同的结果。

```bash
study exec deployment/batch-demo -- python -c "from urllib.request import urlopen; print(urlopen('http://batch-demo/predict?batch=5', timeout=5).read().decode())"
```

**再从本机看结果。** 在当前 Bash 执行下方转发，在另一个 WSL 终端执行 `curl --noproxy '*' -i 'http://127.0.0.1:18093/predict?batch=5'`。结束后在前一个窗口按 Ctrl+C。

```bash
study port-forward service/batch-demo 18093:80
```

[端口转发](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_port-forward/)选择一个匹配的 Pod 进行转发。它可以帮助调试，但单靠它无法证实集群 DNS 和 Service 转发正常。比较两种请求方式，就能理解为什么要做上一步。

在定义了 study 的窗口清理本课的 Deployment 和 Service。确认命名空间仅用于本课且无其他资源后再删除它，保留 kind 集群供后续章节使用。

```bash
study delete -k .
kubectl --context kind-infra-lab delete namespace batch-study
```

这套代码用于受控实验。样本是合成数据，训练在进程启动时完成，[Python 内置 HTTP 服务](https://docs.python.org/3/library/http.server.html)仅供教学。不要把它直接暴露到公网。后续逐步加入模型文件、版本验证、超时、监控和发布回滚。
