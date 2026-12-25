# 06 K8s 存储

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./05_K8s_Networking.md) · [下一章](./07_K8s_Scheduling.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 8 个知识点</summary>

- [1. Volume](#topic-1)
- [2. PV / PVC](#topic-2)
- [3. StorageClass](#topic-3)
- [4. CSI 存储插件](#topic-4)
- [5. NFS 共享存储](#topic-5)
- [6. MinIO 对象存储](#topic-6)
- [7. Ceph 分布式存储](#topic-7)
- [8. 模型权重与训练数据挂载](#topic-8)

</details>

**先区分三个动作。** 申请是告诉平台需要多少空间，绑定是将这次申请关联到具体卷，挂载是让程序可以通过某个目录访问这个卷。把 PVC 理解成申请记录，PV 理解成后端存储在集群中的资源记录。看到 Bound 后，下一项检查应是目标 Pod 在正确路径下能否读到期望的数据。

**学习目标** 能选择临时卷、文件卷或对象存储，分辨 PVC 未绑定、调度受拓扑限制、挂载失败与应用权限失败。

## 核心知识

**把第一课的预测程序放大。** [model.py](./starter/model.py) 从四条记录计算两个数字，进程丢失后重新计算很便宜。若训练花了三天、权重有 16 GiB，你会希望发布时每个副本读同一份版本、训练中断能续跑、临时缓存可随时丢弃。这三种数据的寿命和访问方式不同。

| 第一遍先回答 | 去哪里看 | 可验证结果 |
| --- | --- | --- |
| 文件写在哪里，换 Pod 后还在吗 | 1～3 和 volume-check 实验 | 重建后持久标记仍在，临时标记消失 |
| 为什么卷已经绑定，程序仍打不开 | 4、5 和权限实验 | 分清卷没挂好、路径错误和用户没权限 |
| 训练失败后如何找到可用模型 | 6～8 和 Python 清单实验 | 能跳过未完成或损坏的分片 |

下面 `k` 表示 Ubuntu Bash 函数 `k() { kubectl --context kind-infra-lab "$@"; }`。只在自己的实验集群写入测试数据。没有集群时可以先做“验证检查点发布协议”，仅需 Python 标准库。

<a id="topic-1"></a>

### 1. Volume

容器的镜像层提供出厂文件，运行时可写层保存该容器的改动。进程把内容写到 `/data`，并不能由路径名判断数据是否安全。**先找这个路径究竟映射到哪里。** Pod 的 `spec.volumes` 定义可用的卷，容器的 `volumeMounts` 用相同的 name 引用它，`mountPath` 决定在这个容器里从哪里访问。两个容器可以用不同路径看到同一批文件。

假设镜像内已有 `/models/default.bin`，现在把空卷挂到 `/models`。挂载后原文件会被遮住。先对照清单与容器内 `df -T /models`、`ls -la /models`，确认具体挂载点，再考虑重新打包。卷名相同但属于不同 Pod 的两个 `emptyDir` 不共享内容。

| 写到哪里 | 同一 Pod 内容器重启 | 删除原 Pod 再建 | 建议用途 |
| --- | --- | --- | --- |
| 容器可写层 | 新容器一般看不到旧改动 | 丢失 | 可丢弃临时结果 |
| emptyDir | 保留 | 原卷随旧 Pod 移除 | 预取、解包、容器间交接 |
| 经 PVC 挂载的持久卷 | 保留 | 重新挂载同一有效卷后可读 | 需要跨 Pod 使用的产物 |

`emptyDir.medium: Memory` 使用内存，写入会消耗内存预算。磁盘型暂存卷也会遇到节点磁盘压力。`projected` 可组合多种配置来源。`hostPath` 直接访问所在节点路径，换机器可能内容不同，且需要严格限制路径和写权限。

<a id="topic-2"></a>

### 2. PV / PVC

申请存储时应用通常只知道“要 1 GiB、能写文件”。PVC（持久卷申请）记录这个需求，属于命名空间。PV（持久卷）是集群范围的供给记录，指向实际存储。Pod 通过 `claimName` 引用同一命名空间里的 PVC。绑定时一份 PVC 对应一份 PV。数据在底层存储上，备份 YAML 无法单独恢复数据。

在下方实验中读 `k -n infra-claim06 get pvc lab-model -o wide` 的 VOLUME 列，再用 `k describe pv NAME` 对照申请者、容量、存储类、拓扑和回收策略。`Bound` 仅说明申请找到了卷。两个副本在不同节点时，还要看卷能否同时挂载。

| 访问模式 | 设计目的 | 易误解之处 |
| --- | --- | --- |
| ReadWriteOnce（RWO） | 单节点读写 | 同一节点多个 Pod 仍可能共用 |
| ReadWriteOncePod（RWOP） | 限定一个 Pod 挂载 | 需要支持此模式的 CSI 驱动与组件 |
| ReadOnlyMany（ROX） | 多节点只读 | 还应在挂载及后端明确只读 |
| ReadWriteMany（RWX） | 多节点读写 | 不会自动协调两个进程的并发写入 |

看到 Multi-Attach 时先查旧节点是否仍挂接、旧进程是否停写及新 Pod 所在节点。贸然强制卸载可能导致数据损坏。模型分发常采用版本只读，独立训练任务则分目录或分卷。[访问模式和限制](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes)

<a id="topic-3"></a>

### 3. StorageClass

准备一百份 PV 等待申请既费事又难预测需要多大。StorageClass 让管理员定义一类卷由哪个供应器创建、使用哪些存储参数、何时绑定、以后怎样回收。动态供应时，创建 PVC 可驱动供应器分配后端空间并产生 PV。静态供应则由管理员提前准备 PV。先执行 `k get storageclass`，核对默认类、供应器和绑定方式。PVC 省略存储类时可使用默认类，显式写 `storageClassName: ""` 表示不选存储类。

假设只有区域 B 有 GPU。Immediate 可能提前在 A 创建一块不可跨区的磁盘，使后续 Pod 同时要求 A 的盘和 B 的 GPU。`WaitForFirstConsumer` 等首个使用卷的 Pod 出现，结合调度条件再选择位置。PVC 单独 Pending 且事件提示等待消费者时，先创建引用它的 Pod，检查调度事件。不要通过 `spec.nodeName` 绕过调度器，使用节点选择器表达位置要求。[绑定时机](https://kubernetes.io/docs/concepts/storage/storage-classes/#volume-binding-mode)

清理前核对实际 PV 的 `persistentVolumeReclaimPolicy`。Delete 通常会在释放申请后让供应器删除后端资产，Retain 则保留给管理员后续处理。二者都需要独立备份。扩容前检查允许扩展、驱动支持与后端容量，操作后同时核对 PVC 状态和容器里文件系统的实际大小。选存储类时还要对比吞吐、写入延迟、故障域与恢复费用。

<a id="topic-4"></a>

### 4. CSI 存储插件

CSI 是容器编排系统调用存储驱动的标准接口。控制器侧处理集群层面的供给或挂接，节点侧把设备或远程文件系统准备好，交给容器使用。把“有一块盘”“这台机器能看到盘”“进程能打开文件”分开，排查就有顺序。

| 阶段 | 常见动作 | 失败时先看 |
| --- | --- | --- |
| 供应 | 供应器调用 CreateVolume 获得卷 ID | PVC 事件、存储类、配额和供应器日志 |
| 挂接 | 需要此步骤的驱动把卷关联到目标节点 | FailedAttachVolume、VolumeAttachment、旧节点状态 |
| 节点准备与发布 | 驱动可先执行 NodeStageVolume，再用 NodePublishVolume 发布到 Pod 使用的路径 | FailedMount、节点驱动、文件系统支持和存储网络 |
| 应用读取 | 容器看到挂载目录，以进程身份打开文件 | 文件是否存在、父目录执行权限、数字用户和组 |

用 `k get csidrivers`、`k get csinodes` 看实际注册情况。部分本地供应器或网络文件系统不使用独立块盘挂接，不能要求每种卷都出现 [VolumeAttachment](https://kubernetes-csi.github.io/docs/external-attacher.html)。同节点所有卷都失败，优先看节点插件。单卷跨节点都失败，优先看卷状态与后端。挂载成功但加载耗时长，分开测量首次组权限调整、目录遍历和业务读文件的时间。

<a id="topic-5"></a>

### 5. NFS 共享存储

NFS 让多台 Linux 机器通过网络访问服务器导出的目录。应用仍使用打开文件、列目录、读取和写入等操作，适合已有训练程序按路径加载数据。假设服务器导出 `/export/models`，Pod 挂载到 `/models`，应用看见的 `/models/v3/config.json` 对应共享目录里的同一版本。多个客户端可缓存数据和属性，要明确新版本发布与读取时机。

先区分三类错误。挂载超时先查发起挂载的节点到服务端的路径、端口和客户端工具。挂载被拒先核对导出路径、允许的客户端范围和协议版本。挂载成功却打不开文件时，在使用卷的容器内检查 `id`、`ls -ldn /models /models/v3`。常见数字身份模式下，不同机器上的同名用户可能对应不同 UID。服务端的 [root_squash](https://www.man7.org/linux/man-pages/man5/exports.5.html) 还可能把远端 root 请求映射到匿名身份。优先修正授权组和目录权限。

若 8 个 Pod 同时读 4 GiB，远端总吞吐只有 1 GiB/s，完全冷读的理想下限约为 32 秒。若同样字节量被拆成百万小文件，频繁查属性和打开文件可能先耗尽元数据处理能力。分别测单大文件顺序读取、多小文件、单客户端与并发客户端，并区分首次冷读和缓存命中后的复读。

<a id="topic-6"></a>

### 6. MinIO 对象存储

对象存储用“桶 + 对象键”定位数据。以 `s3://study-models/run-42/v3/part-0.bin` 为例，桶名是 `study-models`，后面整段是键。斜线常用于组织前缀。应用通过兼容 S3 的接口上传、查询和下载对象。使用 SDK 时需要明确服务地址、桶、访问身份和重试策略。原先使用本地 `open()` 的训练程序需要下载到暂存目录或使用合适适配层。

设训练产生两份分片。尝试 A 上传第一份后断电，尝试 B 从头重来。若都覆盖同一组键，读端可能读到混合版本。可以分别写入 `run-42/attempt-A/` 与 `run-42/attempt-B/`。写端等全部上传完毕，最后写入一份清单，列明键、长度、摘要及可用的对象版本。读端只接受已发布的清单，逐个下载到临时位置，验证全部成功后再切换本地版本。

一次 PUT 成功只能证明该对象请求成功。不能假设重命名一段前缀就能原子切换所有分片。桶开启[对象版本管理](https://docs.min.io/aistor/administration/objects-and-versioning/)后可记录版本 ID，还需测试旧版本可读性、过期清理和跨区域复制延迟。区分训练写入者与线上只读身份，限制桶、前缀和允许的动作，避免一个任务覆盖别人的成品。

<a id="topic-7"></a>

### 7. Ceph 分布式存储

单台文件服务器达到容量或带宽上限后，可以把数据分布到多台机器的磁盘上。Ceph 底层的 RADOS 组织对象，OSD 进程管理数据存放、复制与恢复，Monitor 维护集群状态和映射。客户端依据映射与放置规则确定访问位置。先从应用习惯的接口选，再看后端代价。

| 接口 | 程序实际获得什么 | 适合先验证的负载 |
| --- | --- | --- |
| RBD | 像磁盘一样的块设备，可在其上建文件系统 | 单实例持久卷的随机读写与同步写延迟 |
| CephFS | 多客户端可用的共享目录，MDS 管理文件系统元数据 | 多节点并发列目录、打开和读取小文件 |
| RGW | 兼容对象 API 的网关 | 模型分片并行下载与检查点归档 |

假设使用三副本策略，每 10 TiB 逻辑数据粗略需要 30 TiB 原始空间，还未计入元数据与故障恢复余量。三份副本应按主机或机架等故障域分散。选择纠删码时还要比较编码与修复成本。[Ceph 架构](https://docs.ceph.com/en/latest/architecture/)

业务突然变慢时，先把请求延迟与集群恢复时间线对齐。若发生故障重建，恢复流量和用户读写可能共用磁盘与网络。比较健康状态、磁盘延迟、网络利用率、前台完成量和剩余冗余，再决定限制训练并发还是调整恢复节奏。副本能应对部分硬件故障，误删仍可能同步到所有副本。

<a id="topic-8"></a>

### 8. 模型权重与训练数据挂载

把一次训练拆成输入、临时处理、可恢复状态和可部署成品，分别决定能否写入、由谁清理、多久能恢复。以下是设计示例，目录名由应用和平台共同约定。

| 路径 | 谁负责 | 故障后怎样处理 |
| --- | --- | --- |
| `/datasets/v5` | 数据团队发布固定版本，训练只读 | 校验数据清单和样本数量，避免恢复时数据变化 |
| `/scratch` | 当前 Pod 解包与缓存，可写 | 删除后能重新生成，限制容量和并发下载 |
| `/runs/42/checkpoints` | 训练进程按步数和尝试写入 | 从最近一份完整可校验的版本恢复 |
| `/models/v3` | 发布流程生成，推理只读 | 新版本失败时回到保留的旧权重与配置 |

在 Pod 模板里记录镜像摘要、模型版本和数据清单。初始化容器准备文件，推理容器以 `readOnly: true` 挂载，程序启动时校验权重并加载到内存，预热成功才报告就绪。即使把目录内容切换为 v4，已驻留显存的 v3 也不会自动改变。验收应查看服务实际报告的模型版本与固定输入输出。

节点缓存按版本和内容摘要区分，同一版本首次下载可协调为单次写入，其他进程等就绪标志。清理前确认没有活跃读取者并保留回滚版本。预估容量时计入压缩包、解包临时副本、新旧版本并存和失败重试留下的文件。

## 分层自测

1. **入门。** 容器重启后文件还在，能否认定它已持久化？同一 Pod 的 emptyDir 也能做到，先看挂载来源，再用新 UID 的 Pod 读回相同文件。
2. **排障。** PVC 已 Bound，应用读文件返回 PermissionError。先查真实挂载路径，再核对数字 UID/GID、父目录执行权限、ACL 和服务端身份映射。换更大的卷解决不了授权问题。
3. **设计。** 两份分片只传完一份就中断。不要按目录名选最大步数，按有效清单、完整性和框架兼容性选最近可恢复版本。写下损失的训练步数、重算时间和额外费用。

<a id="practice"></a>

## 实践与自测

先用 `k() { kubectl --context kind-infra-lab "$@"; }` 定义函数。用 `k get storageclass` 确认默认供应器。若没有可用的默认类且没有预建匹配 PV，先在自己的实验环境选择可用类，明确填写 `spec.storageClassName`。下列资源用专用空间隔离。首次运行时执行 `k create namespace infra-claim06`，保存 claim.yaml 后执行 `k -n infra-claim06 apply -f claim.yaml`。

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: lab-model
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 1Gi
```

用 `k -n infra-claim06 describe pvc lab-model` 查看事件。若等待消费者，继续创建下方 Pod。它在同一命名空间引用 lab-model 并挂载到 /data。

### 将 PVC 从声明验证到实际写入

将以下内容保存为 `volume-check.yaml`。已包含下一节的临时卷，避免对已创建的 Pod 就地添加卷。假定 03 已将 lab-api:v1 导入节点。

~~~yaml
apiVersion: v1
kind: Pod
metadata:
  name: volume-check
spec:
  containers:
    - name: lab
      image: lab-api:v1
      command: ["python", "-c", "import time; time.sleep(3600)"]
      volumeMounts:
        - name: storage
          mountPath: /data
        - name: scratch
          mountPath: /scratch
  volumes:
    - name: storage
      persistentVolumeClaim:
        claimName: lab-model
    - name: scratch
      emptyDir:
        sizeLimit: 64Mi
~~~

执行 `k -n infra-claim06 apply -f volume-check.yaml` 后用 `k -n infra-claim06 wait --for=condition=Ready pod/volume-check --timeout=120s` 等待。若失败先按表排查，直到可以执行下面的读写对照。

| 阶段 | 可用证据 |
| --- | --- |
| 供应 | PVC 事件和 StorageClass |
| 调度 | Pod 事件、PV 拓扑 |
| 挂载 | FailedMount 与节点 CSI 日志 |
| 应用读取 | 实际路径、进程 UID、文件校验和 |

- [ ] 分别说明删除容器、Pod、PVC 后数据的预期位置。
- [ ] 在目标存储类实测重建后文件可读，记录回收策略。

## 补充实战 · 对照暂存盘和持久卷

`/data` 引用 PVC，`/scratch` 使用 emptyDir。下方函数仅在本次对照中指定实验命名空间，实验结束恢复通用的 k。

支持 fsGroup 的卷可在 Pod 的 `spec.securityContext` 配置运行组 10001，再通过 `id` 与 `ls -ld /data /scratch` 验证写权限。若驱动不改组权限，使用练习卷能支持的权限设置。切勿通过改动共享生产目录验证实验。

~~~bash
k() { kubectl --context kind-infra-lab -n infra-claim06 "$@"; }
k get storageclass
k get pv,pvc
k describe pvc lab-model
k describe pod volume-check
k exec volume-check -- sh -c 'id; df -T /data /scratch; ls -ld /data /scratch'
k exec volume-check -- python -c "from pathlib import Path; Path('/data/marker').write_text('persistent'); Path('/scratch/marker').write_text('temporary')"
k get pod volume-check -o jsonpath='{.metadata.uid}'
~~~

确认上述文件均写入成功，且 volume-check 只属于这个实验，再重建 Pod。不要删除 PVC。

~~~bash
k delete pod volume-check --timeout=90s
k apply -f volume-check.yaml
k wait --for=condition=Ready pod/volume-check --timeout=120s
k get pod volume-check -o jsonpath='{.metadata.uid}'
k exec volume-check -- python -c "from pathlib import Path; print(Path('/data/marker').read_text()); print(Path('/scratch/marker').exists())"
k get pvc lab-model -o wide
k get pv "$(k get pvc lab-model -o jsonpath='{.spec.volumeName}')" -o wide
k() { kubectl --context kind-infra-lab "$@"; }
~~~

预期 UID 改变，输出依次为 `persistent` 和 `False`。对照 PV 回收策略，确认只有本课测试数据且可以释放后，再用 `k delete namespace infra-claim06` 删除专用空间。若回收策略为 Retain，应另行确认实际后端资产的处理和费用。

### 纸面容量与冷启动预算

模型有 16 GiB 权重、集群 8 个新副本分布在 4 个节点、总可用远端带宽 2 GiB/s。如果每副本直接拉取，总读量约 128 GiB，理想下限 64 秒。按节点缓存，总读量约 64 GiB，远端理想下限 32 秒。实际还要测容器启动、校验、解包、磁盘读、GPU 内存加载。若热点总权重 300 GiB、节点最多只能放 80 GiB，估算淘汰后命中率，并观察缓存并发和冷启动 P95。

| 证据 | 备注 |
| --- | --- |
| 权重版本与校验结果 | 跨 Pod 一致才算可复现 |
| 应用开始读权重到模型 Ready | 包含加载、初始化、预热 |
| 供应、挂接、挂载耗时 | 通过 PVC、事件、驱动日志拆分 |
| 远端字节量、请求频率与节点缓存命中率 | 解释扩容时外部存储压力 |

## 面试与验收

- [ ] 遇到 `PVC Bound`、Pod Pending，能列出调度拓扑、Multi-Attach 与 FailedMount 的排查顺序。
- [ ] 能给训练检查点画出完整写入、校验、发表、断点恢复的状态转换。
- [ ] 能回答“把 NFS 全换成对象存储会怎样”，从并发读、POSIX 语义、大文件、小文件、隔离、成本及回滚说明。
- [ ] 能描述备份策略、恢复演练与删除回收策略三者各自的证据。

## 实战 · 验证检查点发布协议

使用 Python 3 在 01 的 Linux 主目录运行。这个最小模拟用临时目录，无须云存储或 Kubernetes。每个训练 attempt 按唯一版本目录写分片，所有分片写完才发布清单，读端逐片校验。该协议验证“完整版本可识别”，上线前另验证目录同步、崩溃耐久和对象存储 API 的提交语义。

~~~python
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_generation(root, generation, complete=True):
    checkpoint = root / generation
    checkpoint.mkdir()
    expected = ("rank-0.bin", "rank-1.bin")
    for name in expected if complete else expected[:1]:
        (checkpoint / name).write_bytes(f"{generation}-{name}".encode())
    if complete:
        manifest = {name: digest(checkpoint / name) for name in expected}
        temporary = checkpoint / "manifest.tmp"
        temporary.write_text(json.dumps(manifest), encoding="utf-8")
        # 临时文件与最终路径位于同一文件系统
        temporary.replace(checkpoint / "manifest.json")


def valid_generation(checkpoint):
    manifest_path = checkpoint / "manifest.json"
    if not manifest_path.is_file():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if set(manifest) != {"rank-0.bin", "rank-1.bin"}:
        return False
    return all(
        (checkpoint / name).is_file() and digest(checkpoint / name) == expected
        for name, expected in manifest.items()
    )


with TemporaryDirectory() as temporary_directory:
    root = Path(temporary_directory)
    write_generation(root, "step-0001")
    write_generation(root, "step-0002", complete=False)
    write_generation(root, "step-0003")
    (root / "step-0003" / "rank-1.bin").write_bytes(b"corrupted")
    candidates = sorted(root.iterdir(), reverse=True)
    restored = next((item.name for item in candidates if valid_generation(item)), None)
    print(restored)
    assert restored == "step-0001"
~~~

预期保存 `step-0001` 为最后有效版本，第二个缺清单，第三个校验失败。生产使用分片格式提供的能力，并记录框架、world size、分片布局、随机状态、步数、模型和优化器版本。对象存储可将清单作为单独对象并按明确的版本发布，不能依赖 POSIX rename。大文件逐块计算校验，避免将整个分片读入内存。

<a id="review"></a>

## 资深实战 · 卷已挂载却读不到模型权重

用同类型卷、同一镜像与两种进程组身份，复现 PermissionError 并验证最小权限修复。用 03 的 kind、已加载的 `lab-api:v1` 和 Bash。实验用 emptyDir 排除云存储差异，生产还需用目标 StorageClass 重新验收。

保存为 `weights-bad.yaml`。初始化容器在专用卷中准备一个由组 2000 读取的文件，模型进程以 UID 10001 运行。模型挂载保持只读。

~~~yaml
apiVersion: v1
kind: Pod
metadata:
  name: weights-bad
spec:
  automountServiceAccountToken: false
  initContainers:
    - name: seed
      image: lab-api:v1
      imagePullPolicy: Never
      securityContext:
        runAsUser: 0
        runAsGroup: 0
      command:
        - sh
        - -ec
        - |
          mkdir /weights/releases
          printf 'model-v1\n' > /weights/releases/VERSION
          chown -R 10002:2000 /weights/releases
          chmod 2750 /weights/releases
          chmod 0640 /weights/releases/VERSION
          ls -ldn /weights/releases /weights/releases/VERSION
      volumeMounts:
        - name: weights
          mountPath: /weights
  containers:
    - name: model
      image: lab-api:v1
      imagePullPolicy: Never
      securityContext:
        runAsUser: 10001
        runAsGroup: 7001
        allowPrivilegeEscalation: false
      command: ["python", "-c", "import time; time.sleep(900)"]
      volumeMounts:
        - name: weights
          mountPath: /weights
          readOnly: true
  volumes:
    - name: weights
      emptyDir: {}
~~~

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-volume06
kn() { k -n infra-volume06 "$@"; }
kn apply -f weights-bad.yaml
kn wait --for=condition=Ready pod/weights-bad --timeout=60s
kn logs weights-bad -c seed
kn exec weights-bad -c model -- id
kn exec weights-bad -c model -- python -c "from pathlib import Path; print(Path('/weights/releases/VERSION').read_text())"

sed -e 's/weights-bad/weights-good/' -e 's/runAsGroup: 7001/runAsGroup: 2000/' weights-bad.yaml > weights-good.yaml
kn apply -f weights-good.yaml
kn wait --for=condition=Ready pod/weights-good --timeout=60s
kn exec weights-good -c model -- id
kn exec weights-good -c model -- python -c "from pathlib import Path; print(Path('/weights/releases/VERSION').read_text())"
kn exec weights-good -c model -- python -c "from pathlib import Path; Path('/weights/should-fail').write_text('unsafe')"
~~~

两个 Pod 都可以 Ready，说明生产的应用 readiness 要覆盖权重可读、版本和加载状态。第一组读取出现 PermissionError，核对进程 GID 和父目录 x 权限。第二组读取 `model-v1` 成功，写入在只读挂载上失败。若实际 Pod Security 策略拒绝 root init，先保留准入错误，在允许该实验的独立集群操作，或由受管数据准备流程创建卷内容。不要为演示放宽现有共享集群策略。结束后删除专用命名空间。

### 用 CSI 重验并估算修复成本

1. 从 PVC、StorageClass 和 PV 定位实际驱动及卷 ID。用 `kubectl describe pod POD` 区分挂载层 FailedMount 与应用读取失败。如果已挂载，用 `kubectl exec POD -- id` 与 `ls -ldn PATH` 核对所有父目录、读写模式和节点视角。
2. 比较驱动的 fsGroup 能力、底层 ACL、NFS 身份映射和容器身份。支持时用 Pod 的 fsGroup 测一次。若 CSI 负责挂载组设置，fsGroupChangePolicy 的实际效果取决于驱动。大目录可能因递归更改权限影响冷启动，应保存挂载前后的时长。
3. 在实际测试卷保留原 owner/group、ACL 与版本作为回退依据。对少量副本验证读正确 digest、禁止写入、访问失败可观测，再推广。若预计 12 个卷同时挂载且单卷更改权限 40 秒，理论上可并行但共享元数据服务可能串行拥塞，应比较 P95 挂载耗时与业务 Ready 延迟。回退时恢复有效身份或挂载配置，避免对共享权重目录全量改权限。

## 官方参考

- [Pod 安全上下文、fsGroup 和 CSI 挂载行为](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/)

- [卷](https://kubernetes.io/docs/concepts/storage/volumes/)
- [持久卷](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)
- [存储类](https://kubernetes.io/docs/concepts/storage/storage-classes/)
- [Ceph 架构](https://docs.ceph.com/en/latest/architecture/)
