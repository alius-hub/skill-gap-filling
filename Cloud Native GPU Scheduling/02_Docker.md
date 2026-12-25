# 02 Docker 与容器技术

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./01_Linux_Basics.md) · [下一章](./03_K8s_Cluster.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. Docker 基本操作](#topic-1)
- [2. Dockerfile 编写](#topic-2)
- [3. 镜像分层与构建优化](#topic-3)
- [4. Docker 网络模式](#topic-4)
- [5. Volume 数据持久化](#topic-5)
- [6. Docker Compose](#topic-6)
- [7. Harbor 私有镜像仓库](#topic-7)
- [8. OCI、containerd、runc 基本原理](#topic-8)
- [9. NVIDIA Container Toolkit](#topic-9)

</details>

**开始时只需要分清三个动作。** build 用本地材料构建镜像，run 根据镜像启动容器，pull 从远端取得镜像。想象在电脑 A 构建了 v1，电脑 B 直接用这个名字却找不到。检查两台电脑各自的镜像列表，就能理解为什么构建完成后还要安排分发。下文的 tag 表示便于人识别的标签，digest 是根据内容计算的摘要。

## 从“我电脑上能跑”到另一台机器也能跑

先看 [00 的模型服务](./starter/README.md)。为了让新同学复现预测结果，需要把 Python、代码、工作目录和启动命令交代清楚。Docker 把前几项制成可分发的镜像，机器在启动容器时再提供 CPU、内存、网络、挂载和设备。Linux 容器共享运行它的 Linux 内核。Windows 上使用 Linux 容器时，这个内核通常来自 WSL2 或虚拟机。

```text
源代码 + Dockerfile → build → 镜像 → run → 容器中的进程
                                ↓ push            ↓ 写入
                             镜像仓库          可写层或外部卷
                                ↓ pull
                          另一台机器上的镜像
```

**阅读与实践顺序。** 先看 1、2、4，做静态健康检查实验。读完 3、5、6 后做缓存与卷实验，再回到 [第一课第二部分](./starter/README.md) 容器化真正的预测程序。7～9 用来解释跨机器交付与 GPU。二次阅读时做 PID 1 实验，准备第 04 章的发布演练。

**学习目标** 熟悉镜像、容器和运行时的关系，能从 WSL2 部署小服务并定位启动、端口、存储和 GPU 问题。

## 核心知识

<a id="topic-1"></a>

### 1. Docker 基本操作

#### 先分清客户端和引擎

终端中输入的 `docker` 是客户端。它把请求发给当前上下文指定的 Docker Engine，后者在自己的主机上查找镜像、准备隔离环境并启动进程。`docker version` 只有 Client 信息，随后出现连接错误，就连引擎这一步还没通过。先看 `docker context ls` 中带星号的目标，再检查相应服务的状态。此时改 Python 文件无法解决问题。

假设本章下方的镜像已经构建完成。读 `docker run -d --name lab-api -p 127.0.0.1:18080:8000 lab-api:v1` 时，从右向左认出下面几项。

| 片段 | 实际意义 | 改变它会怎样 |
| --- | --- | --- |
| `lab-api:v1` | 镜像仓库名与标签 | 换成另一个标签，后续新容器可能使用不同代码 |
| `-p ...` | 宿主地址、宿主端口、容器端口 | 改中间数字要同步修改客户端 URL |
| `--name lab-api` | 为这个实例命名 | 已停止的同名容器仍占用名字 |
| `-d` | 让客户端与前台进程分离 | 返回容器 ID 后仍可能因程序错误立即退出 |

**预测现象。** 执行 `docker run --rm lab-api:v1 python -c "print(2 * 5 + 1)"`。运行参数覆盖默认 CMD，容器打印 11 后正常结束。它没有启动 HTTP 服务。`--rm` 会在结束时清理容器，第一次调试异常退出时保留实例更容易查证。

已有容器如需再次启动，可用 `docker start`。若要在运行中的容器里临时执行一个新进程，例如观察身份，可用 `docker exec`。

从 `docker context show` 确认实际 Engine。镜像和容器分别用 `docker image ls`、`docker ps -a` 查看。容器启动即退出时，用 `docker inspect --format '{{json .State}}' NAME` 读退出码和错误，再查 `docker logs NAME`。stop 保留实例的可写层，rm 会移除该层。

一次运行要区分四个对象：镜像、容器、进程和存储。容器创建时引用某个镜像，随后它的主进程退出，容器记录仍然存在。对正在响应的进程才使用 `exec`。调整启动参数后要重建容器，因为 `start` 会沿用已有实例的配置。

| 观察问题 | 命令 | 关注字段 |
| --- | --- | --- |
| 实际运行了哪个镜像 | `docker inspect --format '{{.Image}} {{.Config.Image}}' lab-api` | 本地镜像 ID 与创建时引用 |
| 应用退出、重启还是 OOM | `docker inspect --format '{{json .State}}' lab-api` | ExitCode、OOMKilled、Error、FinishedAt |
| 请求到达应用了吗 | `docker logs --timestamps --tail 30 lab-api` | 时间、响应码与应用异常 |
| 资源限制如何配置 | `docker inspect --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}}' lab-api` | 内存字节数、CPU 配额配置 |

退出码 137 常见于进程收到 SIGKILL。判断 OOM 需要结合 OOMKilled、主机事件和限制配置。容器频繁被重新创建时，日志需要聚合到外部介质供检索。

<a id="topic-2"></a>

### 2. Dockerfile 编写

#### 对照第一课的文件逐行阅读

打开 [starter/Dockerfile](./starter/Dockerfile)。在 starter 目录执行构建时，命令末尾的点决定可供构建使用的本地文件范围，这个范围叫构建上下文。

| 行 | 这一步解决的问题 | 可以验证的现象 |
| --- | --- | --- |
| `FROM python:3.12-slim` | 给程序提供 Linux 用户空间和解释器 | 运行 `docker run --rm batch-demo:v1 python -V` |
| `WORKDIR /app` | 此后相对路径以指定位置为基准 | server.py 应当在 /app 下 |
| `COPY model.py server.py ./` | 只复制推理需要的两个文件 | 改本地文件不会自动改变已经构建的镜像 |
| `ENV LAB_HOST=0.0.0.0 LAB_PORT=8000` | 程序调用 getenv 时能得到容器网络所需的值 | 用 run 的 `-e LAB_PORT=8001` 覆盖时须同步修改端口映射 |
| `USER 10001:10001` | 指定主进程的数字用户与组 | 对代码目录有读取权限即可，写日志到该目录可能失败 |
| `EXPOSE` 和 `CMD` | 描述端口，提供默认启动程序 | `-B` 避免 Python 字节码缓存，`-u` 便于及时观察日志 |

**反向练习。** 若报 COPY 找不到文件，先检查构建目录与 .dockerignore。若构建通过却在启动时报找不到 server.py，转查 WORKDIR、容器运行参数、覆盖该目录的挂载，以及实际运行的镜像。两种错误发生在不同阶段。[Dockerfile 指令说明](https://docs.docker.com/reference/dockerfile/)

FROM 选基础环境，WORKDIR 固定工作目录，COPY 放入构建上下文内的文件，RUN 在构建时执行。CMD 给出默认启动命令，推荐数组形式，便于主进程接收信号。

ENTRYPOINT 适合固定可执行程序，CMD 可提供默认参数。用普通用户运行应用，再用 `docker exec NAME id` 核验运行身份。对比 ENTRYPOINT 与 CMD 组合时，检查 `docker inspect` 中的 Path、Args。多阶段构建借助 COPY --from 只复制最终产物。

**指令执行阶段。** FROM、RUN、COPY 属于构建流程。USER、WORKDIR、ENV、ENTRYPOINT、CMD 等也提供镜像配置，部分配置同时影响后续构建步骤。exec 形式的命令会直接启动程序。shell 形式适合需要变量展开或管道的场景，脚本最后应用 `exec` 启动前台服务，使信号直接交给应用。

**镜像交付。** 构建阶段可使用编译器和依赖下载凭据，运行阶段只包含产物及运行时依赖。用 BuildKit secret mount 注入构建凭据，防止凭据进入 Dockerfile、镜像元数据或层中。将模型权重单独版本化有助于复用应用镜像，但会引入启动时下载、可用性和校验问题。小型离线模型可以随镜像一并交付。

<a id="topic-3"></a>

### 3. 镜像分层与构建优化

#### 为什么只改一行代码也可能重新装十分钟依赖

把构建过程画成一条依赖链。文件系统发生改变时，构建器可以把新增、修改或删除记录为一层差异。镜像还包含启动参数等配置。多个容器可以复用只读数据，每个实例自己的写入彼此分开。常见联合文件系统首次修改下层文件时可能先复制数据到可写层。直接在容器中改一个巨大权重文件会放大写入成本。

想象未来增加一个安装 Python 依赖的步骤，安装需要 120 秒，复制程序需要 2 秒。若先复制整个项目，再安装依赖，改 server.py 就可能使两步都重做。将依赖清单与代码分离后，只改业务代码时能复用安装结果。下面是顺序示意，需要项目已有 requirements.txt，当前纯标准库的 starter 可省略安装步骤。

```dockerfile
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY model.py server.py ./
```

`--no-cache-dir` 控制 pip 自己的包缓存，Docker 仍可复用构建步骤的结果。升级依赖时要改变锁定的输入或有计划地重建。重复构建很快只能证明缓存命中，还需要在干净环境验证依赖确实可以重建。

只读镜像层上叠加容器可写层。依赖清单先复制安装，业务代码后复制，减少无关缓存失效。用 .dockerignore 排除权重、虚拟环境和密钥，多阶段构建只保留运行产物。

用 `docker build --progress=plain .` 分别记录冷构建和仅修改源文件的耗时。用 `docker image history IMAGE` 查大层。跨两个步骤写入再删除文件时，先前层仍可能包含该文件。镜像部署记录同时保存源提交、CPU 架构和 digest。

BuildKit 的缓存键取决于参与某步的构建输入。COPY 的文件范围越宽，修改无关文件时越容易失效。普通 RUN 步骤有缓存时可能复用之前安装的包，更新基础镜像或依赖需要有计划地触发重建。以锁文件记录依赖版本，记录基础镜像 digest，尽量让同一输入得到一致产物。

| 缓存方式 | 典型收益 | 验收方式 |
| --- | --- | --- |
| 排序与 .dockerignore | 编辑代码可跳过依赖准备 | 对比构建日志的 CACHED |
| `RUN --mount=type=cache` | 依赖层需重做时仍可复用下载 | 对比联网请求、下载阶段耗时 |
| CI 外部缓存 | 临时构建机也能共享缓存 | 用新 CI runner 复算冷、热构建 |
| 镜像仓库共有层 | 节点已有层时减少拉取流量 | 在空节点与已有基础层的节点比较 |

记录构建上下文、仓库压缩体积和节点磁盘占用三组数据。镜像历史层大小、注册表传输大小与容器运行时本地占用不宜直接相加对比。

<a id="topic-4"></a>

### 4. Docker 网络模式

#### 一条请求有三个不同的出发点

假设服务名为 api，容器中的 Python 监听 `0.0.0.0:8000`，宿主机发布 `127.0.0.1:18080:8000`。网络地址总要配合调用者所在的网络命名空间解读。

| 从哪里访问 | 访问地址 | 失败时先检查 |
| --- | --- | --- |
| API 容器自己 | `http://127.0.0.1:8000/health` | Python 进程、实际监听端口与路径 |
| 同一 Compose 网络的客户端容器 | `http://api:8000/health` | 服务名解析、网络成员、进程是否只绑定了回环 |
| 引擎宿主机 | `http://127.0.0.1:18080/health` | 端口是否发布以及映射右侧是否正确 |

如果第一行通过、第二行失败，尝试从客户端容器解析 api。解析正确后仍连接失败，再看监听与网络策略。如果前两行都通过，只有第三行失败，先确认命令发往哪个引擎。在远程引擎上发布的端口属于远端主机。`0.0.0.0` 是这里的绑定地址，客户端请求时使用具体可达地址。

自定义 bridge 支持按容器名通信。host 在原生 Linux 上共享主机网络，none 只保留回环。EXPOSE 只描述端口，-p 才发布端口。容器内服务应监听可达接口。

-p 的顺序是宿主地址:宿主端口:容器端口。依次从容器内、同网络容器、宿主发请求，对照 `docker network inspect` 与 `docker port NAME`。服务只绑定容器回环地址时，通过容器 IP 一般无法访问。

bridge 网络给容器独立的网络视图，端口发布将宿主流量送入容器。容器访问其他服务应配置可重新解析的名称；复用连接的客户端还需要断线重连。host 网络降低一层网络转换，但容器与宿主争用端口，故障隔离范围也会改变。WSL2 下同时记录 Docker Engine 和 Windows 侧调用路径，避免把宿主访问失败归因于容器服务。

<a id="topic-5"></a>

### 5. Volume 数据持久化

#### 为什么我重新启动时数据还在，重新部署时却丢了

假设容器 A 将训练进度写入 `/output/step`。停止再启动 A 会继续使用它的可写层。删除 A 后用同一镜像新建 B，B 只拥有新的可写层。若 A 和 B 都将同一个命名卷挂到 /output，B 可以读回卷中的记录。要恢复某个时间点的内容，还需要另外保留历史副本和恢复说明。

**第一次挂载的陷阱。** 绑定宿主的空目录会遮住镜像里原有的同路径文件。Docker 将一个空命名卷挂到已有内容的镜像目录时，默认会把镜像目录内容复制进空卷。以后镜像升到第二版，沿用非空旧卷时可能仍然读到旧模型。因此发布记录要把应用摘要和模型版本一起保存，在服务启动时核对权重清单。[卷初始化规则](https://docs.docker.com/engine/storage/volumes/)

判断路径时写出完整映射。下文 seed 中的 `/data/version` 与 api 中的 `/srv/models/version` 指向同一卷中的 version。写入者挂载可写，读取者用 ro。只读挂载能限制这条访问路径，其他拥有可写挂载的进程仍然可能改变内容。

命名卷由 Docker 管理，bind mount 直接映射宿主路径。挂载会遮盖目标目录已有内容。权重只读挂载，输出单独持久化，重建容器后检查文件。

使用 `docker inspect --format '{{json .Mounts}}' NAME` 核对 Source、Destination 与 RW。应用出现 EACCES 时比较容器进程 UID/GID 和目录权限。权重可以只读挂载，输出另写命名卷。

为模型缓存定版本键和清理策略，例如模型 digest 加并行分片格式。卷使用空间、缓存命中率与首次加载时间应分别监控。训练结果或计费记录需要明确独立备份；命名卷的生命周期独立于容器，却仍依赖节点磁盘。

| 介质 | 常见用途 | 跨容器重建 | 跨节点迁移 |
| --- | --- | --- | --- |
| 容器可写层 | 小量临时数据 | 删除原实例后新建容器不会保留 | 需显式导出或重建 |
| 本地命名卷 | 本机缓存和数据 | 保留 | 复制、备份或使用外部驱动 |
| bind mount | 开发目录、固定宿主路径 | 取决于原路径 | 需在目标主机准备等价路径 |
| tmpfs | 临时敏感数据、短期缓存 | 容器停止后消失 | 重新生成 |

<a id="topic-6"></a>

### 6. Docker Compose

#### 把几个容器组成一次可复现的实验

Compose 使用 YAML 描述一个项目。缩进表示归属，冒号左边是字段名，短横线常用于列出多个值。阅读下方 compose.yaml 时，把顶层 volumes 看作卷声明，服务内部的 volumes 看作这个服务怎样挂载它。`build: .` 指构建位置，`image` 提供镜像引用，`ports` 把内部端口发布给外部调用者。

本实验有两个职责。seed 只写入一次版本文件，成功退出符合设计。api 长期运行，等待客户端请求。先单独执行 seed，看到退出码 0，再启动 api。若直接同时启动两者，可能先访问到 404，随后才出现版本文件。连续运行的数据库则可以用健康检查配合 `depends_on` 的 `service_healthy`，一次性初始化任务可考虑 `service_completed_successfully`。客户端仍要处理运行中断线与重连。

**试一次跨容器访问。** 下方启动 api 且它已就绪后，在相同项目目录执行这条命令，临时让 seed 用 Python 充当客户端，覆盖原有的写文件命令。应看到 v1。若名字无法解析，先对比项目与网络。[Compose 网络说明](https://docs.docker.com/compose/how-tos/networking/)

```bash
docker compose run --rm --no-deps seed python -c "from urllib.request import urlopen; print(urlopen('http://api:8000/models/version', timeout=3).read().decode())"
```

services 描述进程，networks 定义互通范围，volumes 声明数据卷。服务间使用服务名和容器端口。启动顺序不能保证依赖已就绪，可配置 healthcheck 和条件依赖。

用 `docker compose config` 验证变量展开，再用 `docker compose ps -a` 和 `docker compose logs --tail 50 api` 看运行结果。项目名会影响卷和网络名；换目录后找不到旧数据时先检查项目名。依赖服务运行期断开仍需客户端重试。

在 Compose 解析 YAML 时，宿主机变量可用于插值。传给容器的环境则取决于 environment、env_file 和镜像中的 ENV。只核对无敏感信息的字段。写健康检查时先确认镜像中确实存在使用的命令。平台做成本核算时，要分别定义资源占用与业务可用时长，计入或单列加载与退出阶段。

<a id="topic-7"></a>

### 7. Harbor 私有镜像仓库

#### 为什么在开发机能跑，换到节点却拉不到镜像

本机 build 只会把构建产物放在所用构建器或指定输出端。在普通本地 Docker 构建中，镜像通常进入本机引擎。让其他机器获取它，需要推送到双方都能访问的仓库，或像第 03 章那样显式导入。Harbor 为团队提供私有制品存储、项目权限和发布治理。

拆开示意引用 `registry.example.com/team-a/batch-demo:v1`。第一段是仓库服务域名，team-a 是 Harbor 项目，batch-demo 是项目内仓库，v1 是标签。`docker tag` 只是给已有镜像增加一个本地引用，`docker push` 才会把需要的层与清单上传。标签可能被重新指向其他版本，按摘要引用能固定所需清单。多平台镜像还要区分索引与具体架构的清单。

**回滚演练题。** 开发机已经缓存 v1，节点刚扩容且磁盘为空。若仓库只保留最近两个版本，旧副本看似正常，新节点却可能无法恢复 v1。发布前用独立的测试运行环境按旧摘要拉取，检查权限、保留策略和目标架构。仅在开发机执行 inspect 无法验证下载路径。

仓库路径按域名、项目、镜像组织。构建者使用项目写权限推送，部署端使用只读机器人账号。记录 digest，防止同名标签更新后无法复现。

部署端应从自己的网络路径使用只读凭据拉取已记录的 digest。连接超时查域名和端口，TLS 错误查节点运行时的证书信任，401 和 403 分别核查凭据和项目权限。避免在 Dockerfile 中复制登录令牌。

镜像仓库提供 OCI 制品存取，也可按项目配置扫描、保留与复制。扫描结果是当时数据库下的风险信息，交付流程应记录扫描时间并允许重新评估。清理旧 tag 要考虑镜像仍被线上版本通过 digest 或另一个 tag 引用。跨区域仓库复制可降低大模型镜像冷启动延迟，代价是复制窗口与存储费用。回滚前在目标节点验证旧摘要仍可拉取。

<a id="topic-8"></a>

### 8. OCI、containerd、runc 基本原理

#### 镜像怎样变成一组 Linux 进程

OCI 是开放容器倡议，分别约定镜像怎样描述、运行时如何启动容器等。清单指向配置和层，运行时需要将它们准备成可用的根文件系统，再结合本次运行要求生成进程参数、隔离与资源配置。典型 Linux 容器的启动关系如下，具体组件以部署配置为准。

```text
Docker 客户端 → Docker Engine ─────┐
                                  ├→ containerd → shim → runc → Python
Kubernetes kubelet → CRI 接口 ─────┘
```

图中是两条常见调用路径，可能连接不同的 containerd 实例。runc 完成创建或启动动作后可以退出，长时间运行的 shim 协助处理进程生命周期、标准流和退出状态。找不到常驻 runc 进程本身不代表容器异常。

**根据最后成功的一步排查。** 找不到镜像清单时，进程隔离还未开始。运行时提示可执行文件无权限时，先查入口文件、用户和挂载选项。已经看到 Python 抛出 ModuleNotFoundError，说明解释器确实启动了，下一步查安装路径和依赖。第 03 章 kind 节点内部的镜像与宿主 Docker 镜像要分开核对。

OCI 定义镜像与运行时等规范。典型 Linux 环境中 Docker Engine 委托 containerd 管理容器，shim 衔接进程生命周期，runc 根据 OCI 配置创建隔离进程。Kubelet 可经 CRI 直接使用 containerd。

沿仓库与镜像存储、容器创建、应用进程三个阶段定位。CRI 环境可用 `crictl ps -a` 检查当前端点，Docker 列表只反映对应 Engine。理解 runc 的职责有助于区分隔离初始化失败和应用退出。

在原生 Linux 上查看进程树和挂载，关联镜像元数据、运行参数和 cgroup 路径。Docker 使用的容器运行时可能与某个 kubectl 上下文所属集群完全独立。CRI 定义 kubelet 到运行时的接口，OCI 规范定义产物与低层容器执行约定。运行时启动失败、应用权限失败和调度失败应由不同证据判定。

<a id="topic-9"></a>

### 9. NVIDIA Container Toolkit

#### 容器里写了 CUDA，为什么还依赖宿主机

训练代码调用框架，框架调用 CUDA 用户空间库，最终要通过驱动访问物理 GPU。NVIDIA Container Toolkit 帮助容器运行时按照设备请求准备可见的设备和所需驱动库。只安装 Python 包不能为没有物理设备的机器提供 GPU。没有合适硬件时，可以先完成下表的纸面排障。

| 已通过的检查 | 下一步失败 | 可以缩小到的范围 |
| --- | --- | --- |
| 宿主能列出设备 | Docker 无法满足 GPU 设备请求 | 所选引擎、运行时集成与设备配置 |
| 容器内能运行 nvidia-smi | Python 找不到 torch | 当前镜像是否包含目标框架、解释器环境 |
| torch 导入成功 | CUDA 不可用 | CPU 构建、设备可见范围、驱动与框架兼容性 |
| 小张量计算成功 | 大模型加载时显存不足 | 当前空闲显存、权重、缓存与其他进程占用 |

在具备 GPU 版 PyTorch 的实验容器里，尝试 `python -c "import torch; print((torch.tensor([2,3],device='cuda') ** 2).cpu().tolist())"`。预期为 `[4, 9]`，结果回传 CPU 后才能打印。这个例子验证了实际计算和回传，不能推断多卡通信性能。更多实验见 [09](./09_GPU_CUDA.md) 和 [10](./10_K8s_GPU.md)。

工具包负责让容器访问 GPU 设备与驱动库。先验证宿主驱动，再验证容器设备可见性，最后执行框架张量计算。WSL2 使用 Windows 侧驱动，Docker Desktop 与独立 Engine 的配置位置不同。

设备注入与框架计算分两次验证。容器无法选出 GPU runtime 时先查 Docker context 和工具包配置；设备能列出但 kernel 启动失败时核对框架版本、镜像库和显卡架构。

从四层依次验证：宿主驱动、Engine 运行方式、容器设备访问、框架实际计算。记录 GPU UUID、驱动版本、容器镜像摘要与框架 CUDA 构建版本。多模型共享时还要验证可用显存与干扰。启动参数 `--gpus all` 适用于单机验证，生产容器按任务申请设备或运行时策略分配。

## 进入实验前的三道判断题

1. **入门。** 改了 server.py，再用 start 启动旧容器会加载新代码吗？若代码通过 COPY 打包，需要重建镜像并创建新实例。绑定挂载代码时须另看进程什么时候重新读文件。
2. **排错。** 容器内访问成功，宿主失败。先核对容器内监听的地址，再从同网络客户端测试，最后核对发布端口。每一步都保留命令与完整错误。
3. **设计。** 8 GiB 模型有 10 个新节点同时加载，总读取量约为 80 GiB。若共享源端有效吞吐只有 2 GiB/s，忽略缓存和额外开销也需要约 40 秒。选择随镜像分发、独立下载或节点预热时，比较冷启动时间、更新频率和回滚所需保留的版本。

<a id="practice"></a>

## 实践与自测

在 WSL2 的 Ubuntu 终端中完成。若使用 Docker Desktop，先确认它在运行，并为所用的发行版启用 [WSL 集成](https://docs.docker.com/desktop/features/wsl/)。先检查工具，再创建独立练习目录。前三条应分别显示客户端与服务端、Compose 版本以及 linux。若提示无法连接引擎，就先回到第 1 节检查目标。

~~~bash
docker version
docker compose version
docker info --format '{{.OSType}}'
docker_lab=$(mktemp -d "$HOME/docker-lab.XXXXXX") && cd "$docker_lab"
pwd
~~~

记下 pwd 输出，换终端后用 cd 回到同一目录。先用静态文件模拟模型就绪。

把以下内容保存为 Dockerfile。

```dockerfile
FROM python:3.12-slim
WORKDIR /srv
COPY health /srv/health
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "http.server", "8000", "--bind", "0.0.0.0"]
```

```bash
printf 'ready\n' > health
chmod 644 health
docker build -t lab-api:v1 .
docker image history lab-api:v1
docker run -d --name lab-api -p 127.0.0.1:18080:8000 lab-api:v1
curl -i http://127.0.0.1:18080/health
docker exec lab-api id
docker logs lab-api
docker inspect --format '{{.State.Status}}' lab-api
docker stop lab-api
docker rm lab-api
```

首次访问若被拒绝，检查进程是否已监听再重试。连续构建两次，观察 CACHED。改变 health 内容再构建，对比 COPY 之后的步骤。[Docker 构建缓存](https://docs.docker.com/learn/content/how-image-layers-and-the-build-cache-work/)

### 用 Compose 验证网络和持久化

在同一目录保存 compose.yaml。这里的静态服务仅供本地实验。

```yaml
services:
  api:
    build: .
    image: lab-api:v1
    ports:
      - "127.0.0.1:18080:8000"
    volumes:
      - weights:/srv/models:ro
  seed:
    image: python:3.12-slim
    volumes:
      - weights:/data
    command: ["sh", "-c", "echo v1 > /data/version"]
volumes:
  weights: {}
```

```bash
docker compose config
docker compose run --rm seed
docker compose up -d api
docker compose ps
docker compose exec api python -c "import socket; print(socket.gethostbyname('api'))"
curl http://127.0.0.1:18080/models/version
docker compose down
docker compose up -d api
# 等服务启动后再次读取
curl http://127.0.0.1:18080/models/version
docker compose down
```

两次均应读到 v1。第二次没有运行 seed，说明数据来自保留的卷。down 默认保留命名卷。若出现 404，检查文件路径与挂载位置；若端口冲突，只改映射左侧的宿主端口。

### 有条件时验证仓库和 GPU

仅在自己的练习仓库操作，先把 REGISTRY 和 PROJECT 设为实际域名和已授权项目。以下步骤会发布实验镜像。

```bash
docker login "${REGISTRY:?}"
ref="$REGISTRY/${PROJECT:?}/lab-api:v1"
docker tag lab-api:v1 "$ref"
docker push "$ref"
docker pull "$ref"
docker image inspect "$ref" --format '{{json .RepoDigests}}'
```

GPU 环境配置好后比较宿主和容器输出。

```bash
nvidia-smi
docker run --rm --gpus all ubuntu:22.04 nvidia-smi
```

若宿主正常而容器失败，先用 docker context show 确定实际连接的 Engine。设备可见后还需用包含 GPU 版 PyTorch 的镜像验证计算，见 09。

### 对照实验

在本章原有容器和 Compose 实验基础上，分别制造三种故障。每次只修改一个变量。

| 修改 | 预期证据 | 恢复后如何验收 |
| --- | --- | --- |
| 将映射右侧端口从 8000 改为 8001 | 容器仍 Up，宿主请求失败，映射指向无监听端口 | 恢复右侧后 /health 返回 200 |
| 将不存在的文件声明为应用启动目标 | 进程退出，logs 有文件错误 | 修正路径后 inspect 显示 running |
| 给卷写入步骤取消写权限 | 写进程报告权限或只读错误 | 分别验证写入者和只读 API |

- [ ] 保存两次构建日志并解释哪些步骤命中了缓存。
- [ ] 能从宿主端口定位容器进程，并用服务名完成容器间访问。
- [ ] 容器重建后卷内版本标记可读。GPU 环境下另记录设备枚举和一次张量计算。

## 补充实战 · 观察资源限制和请求链路

仍使用上文 `lab-api:v1`。以下步骤只操作新的本地实验容器。端口被占时同时替换宿主映射左侧端口和 curl 地址。

~~~bash
docker run -d --name lab-bounded --memory 96m --cpus 0.5 \
  --read-only -p 127.0.0.1:18082:8000 lab-api:v1
curl --retry 4 --retry-connrefused --max-time 2 -fsS http://127.0.0.1:18082/health
docker stats --no-stream lab-bounded
docker inspect --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.ReadonlyRootfs}}' lab-bounded
docker exec lab-bounded sh -c 'echo marker > /srv/should-fail'
docker logs --tail 10 lab-bounded
docker stop lab-bounded
docker rm lab-bounded
~~~

预期健康检查返回 ready，观察值为 100663296、500000000、true。写入失败并出现只读文件系统错误。对照 01 的 cgroup 和目录权限，以宿主配置与容器内现象共同解释结果。生产环境可能需要单独的临时写入目录，如为 /tmp 配置受限的 tmpfs；只读根文件系统并不会自动限制另挂载的卷。保留 `lab-api:v1` 供 03 使用。Compose 测试完成后，确认不再需要临时数据时，可在原实验目录对专用项目执行 `docker compose down --volumes`。

### 再看一次真实的 CPU 节流计数

空闲 HTTP 服务能展示配额，通常不会持续用完它。下面另起一个运行约 4 秒的计算进程。适用于容器自身的 cgroup v2 位于 `/sys/fs/cgroup` 的标准私有视图。先核对输出的组路径与配额。若实际显示的是宿主组或没有相应文件，回到 01 检查环境。

~~~bash
docker run --rm -i --cpus 0.5 lab-api:v1 python - <<'PY'
from pathlib import Path
import time

root = Path("/sys/fs/cgroup")
print(Path("/proc/self/cgroup").read_text().strip())
if not (root / "cpu.max").is_file():
    raise SystemExit("This exercise needs cgroup v2 with cpu.max")
print("quota and period:", (root / "cpu.max").read_text().strip())

def counters():
    return dict(line.split() for line in (root / "cpu.stat").read_text().splitlines())

before = counters()
end = time.monotonic() + 4
while time.monotonic() < end:
    pass
after = counters()
for key in ("nr_periods", "nr_throttled", "throttled_usec"):
    if key in before and key in after:
        print(key, int(after[key]) - int(before[key]))
PY
~~~

配额除以周期应约为 0.5，单线程持续计算时预期节流次数增加。把命令中的 `--cpus 0.5` 去掉重跑，对比同一组计数器的增量。若两次都被限制，还需检查父组、虚拟机和宿主负载。

## 生产落地取舍与面试

| 场景 | 回答思路 | 需要拿出的证据 |
| --- | --- | --- |
| 同基镜像的 20 个服务拉取时拖慢节点 | 记录复用层命中与注册表流量。区分下载、解包、权重读取和模型初始化，再考虑区域仓库、本地缓存与分批发布 | 阶段耗时、拉取错误、冷节点与热节点对照 |
| 应用镜像由 2GB 增至 12GB | 用历史层和构建产物找来源，再拆编译依赖、依赖缓存和权重。比较单镜像交付与外置权重的启动和版本一致性 | 新旧镜像体积、启动 P95、回滚校验 |
| 发布后实例不断退出，缓存路径只读 | 使用镜像摘要重现，先看状态与日志，再核对挂载、运行 UID 与预期写入路径 | State、Mounts、日志与复现步骤 |

- [ ] 能画出镜像构建、推送、按摘要拉取和运行的信任边界。
- [ ] 能交付本章 Dockerfile、Compose 配置、两次构建日志和一次故障复盘。

<a id="review"></a>

## 资深实战 · 固定发布产物并验证 PID 1 排空

场景是旧模型容器被停止时还有一个推理请求。交付验收同时看镜像身份、退出过程和请求结果。实验运行普通 Python HTTP 服务模拟耗时 5 秒的请求，供 04 继续做 K8s 排空。需要 Bash、可用的 Docker Engine 与 curl，在空目录进行。

### 构建带可追溯基础镜像的进程

保存为 `drain_api.py`。进程接到 SIGTERM 后停止接收新连接，让正在处理的请求结束。关闭监听端口后，`server_close` 等待非 daemon 请求线程。K8s 小节还会用标记文件提前摘除就绪状态。

~~~python
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from time import sleep
import signal


draining = Event()
marker = Path("/tmp/infra-draining")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        accepting = not draining.is_set() and not marker.exists()
        if self.path == "/health":
            self.reply(200 if accepting else 503, b"ready\n" if accepting else b"draining\n")
        elif self.path == "/work":
            if not accepting:
                self.reply(503, b"draining\n")
                return
            print("work-start", flush=True)
            sleep(5)
            self.reply(200, b"done\n")
            print("work-finished", flush=True)
        else:
            self.reply(404, b"unknown route\n")

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(ThreadingHTTPServer):
    daemon_threads = False


server = Server(("0.0.0.0", 8000), Handler)


def stop(signum, frame):
    if not draining.is_set():
        draining.set()
        print("term-received", flush=True)
        Thread(target=server.shutdown, daemon=True).start()


signal.signal(signal.SIGTERM, stop)
try:
    server.serve_forever(poll_interval=0.1)
finally:
    server.server_close()
    print("server-closed", flush=True)
~~~

保存 Dockerfile。选择和目标机器相同的镜像架构。BASE_IMAGE 使用拉取后用户实际得到的仓库 digest。

~~~dockerfile
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
WORKDIR /app
COPY --chown=10001:10001 drain_api.py /app/drain_api.py
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["python", "-u", "/app/drain_api.py"]
~~~

~~~bash
docker pull python:3.12-slim
base_image=$(docker image inspect --format '{{index .RepoDigests 0}}' python:3.12-slim)
test -n "$base_image"
docker build --build-arg BASE_IMAGE="$base_image" -t lab-pid1:v1 .
docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}} {{json .Config.Entrypoint}}' lab-pid1:v1
printf 'base=%s\n' "$base_image"
~~~

保留基础镜像 digest、Dockerfile、源码校验和、构建平台和本地镜像 ID。发布到练习仓库后再记录实际仓库 digest。镜像 ID 来自本地镜像配置，registry digest 标识注册表清单或索引。多架构发布要进一步记目标架构和平台清单。验证产物一致应比较明确的输入与产出，并在干净目标节点按 digest 拉取校验，不能由同一 tag 推断。

### 对照足够与不足的停止宽限

保存为 `stop-test.sh`，在同一目录用 `bash stop-test.sh` 执行。使用预留的本地端口 18086，两个对照容器名带当前进程 ID。

~~~bash
#!/usr/bin/env bash
set -euo pipefail
url=http://127.0.0.1:18086

trial() {
  local name="infra-pid1-$1-$$"
  local timeout="$2"
  docker run -d --name "$name" -p 127.0.0.1:18086:8000 lab-pid1:v1
  curl --retry 5 --retry-connrefused --max-time 2 -fsS "$url/health"
  docker exec "$name" python -c 'print(open("/proc/1/cmdline", "rb").read())'
  curl --max-time 9 -fsS "$url/work" &
  local request="$!"
  local started=false
  for attempt in {1..20}; do
    if docker logs "$name" 2>&1 | grep 'work-start' >/dev/null; then
      started=true
      break
    fi
    sleep 0.1
  done
  if [ "$started" = false ]; then
    echo "request start not observed, inspect before continuing" >&2
    docker stop --time 12 "$name"
    docker rm "$name"
    return 1
  fi
  docker stop --time "$timeout" "$name"
  if wait "$request"; then echo "request completed"; else echo "request interrupted"; fi
  docker logs "$name"
  docker inspect --format '{{.State.ExitCode}} {{.State.OOMKilled}}' "$name"
  docker rm "$name"
}

trial drained 12
trial interrupted 1
~~~

| 证据 | 12 秒宽限 | 1 秒宽限 |
| --- | --- | --- |
| 应用日志 | 收到 TERM，记录 work-finished 与 server-closed | 通常只看到 TERM 后被强制终止 |
| 客户端 | 收到 200 和 done | 连接提前断开或响应不完整 |
| 退出状态 | 正常退出 | 在确实触发超时时常见 137，并结合 OOMKilled 排除内存超限 |

故障对照依赖停止动作发生在请求执行期间。如果第二组也完成，记录时间线并检查本机 Docker 操作耗时，在独立测试中适当增加应用 sleep 时间与第一组宽限。可用 `docker ps -a --filter name=infra-pid1-` 查因脚本中断留下的实验容器，再按确切名称停止并移除。保留 `lab-pid1:v1` 供 04 使用。

生产验收同时记录 SIGTERM、最后一个新请求、最后一个有效响应和最终退出。选择宽限时把剩余请求时间、流式响应和最大可接受发布时长放进预算。回退时恢复已验证的镜像 digest 与对应停止配置，并重新验证重试是否产生重复处理。

## 官方参考

- [Docker 容器停止、信号与宽限时间](https://docs.docker.com/reference/cli/docker/container/stop/)
- [Docker 镜像构建最佳实践](https://docs.docker.com/build/building/best-practices/)
- [Dockerfile 指令参考](https://docs.docker.com/reference/dockerfile/)
- [Docker 网络](https://docs.docker.com/engine/network/)
- [卷](https://docs.docker.com/engine/storage/volumes/)
- [Harbor 文档](https://goharbor.io/docs/)
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
