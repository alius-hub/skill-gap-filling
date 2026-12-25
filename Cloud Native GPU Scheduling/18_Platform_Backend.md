# 18 AI 平台后端开发

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./17_K8s_Development.md) · [下一章](./19_HPC_Networking.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [面试案例与验收](#review)

<details>
<summary>展开本章 15 个知识点</summary>

- [1. 用户与组织管理](#topic-1)
- [2. 多租户管理](#topic-2)
- [3. 集群管理](#topic-3)
- [4. GPU 资源池管理](#topic-4)
- [5. 资源配额管理](#topic-5)
- [6. 任务提交 API](#topic-6)
- [7. 任务生命周期管理](#topic-7)
- [8. 镜像管理](#topic-8)
- [9. 数据集管理](#topic-9)
- [10. 模型管理](#topic-10)
- [11. 在线推理服务管理](#topic-11)
- [12. 日志实时查看](#topic-12)
- [13. Web Terminal](#topic-13)
- [14. 资源计量与计费](#topic-14)
- [15. 审计日志](#topic-15)

</details>

**先读懂数据库里的动作。** 表把同类记录放在一起，一行可以代表一个任务，列保存任务号、状态和资源量。事务让一组相关写入一起成功或一起撤销。唯一约束能阻止同一个业务键出现两次。幂等指同一个请求安全重试后只产生预期的一份业务效果。后面的 ACK 是接收方对处理结果的确认，确认丢失时实际写入可能已经成功。

**学习目标** 设计一个多租户 AI 平台控制面，将业务请求可靠转换为 Kubernetes 作业或推理发布。在客户端超时、控制器重启、并发取消或节点故障时保持任务、额度与审计一致。

**读法** 先回顾 [第一课](./starter/README.md) 的“输入参数 → 程序处理 → JSON 输出”。平台后端也是这样的服务，但一次请求可能触发长期运行的任务，结果还要写数据库。第一遍先学 1、2、5～7 节和下面的 SQLite 小练习。能够解释“接单成功、开始运行、完成”对应哪些证据后，再读 3～4、8～13 节。最后做故障回放、费用与审计，把设计带进 [17 的控制器实验](./17_K8s_Development.md) 和本章跨章评审。Python 模拟可在 Windows 运行，连接真实集群属于下一阶段。

## 核心知识

<a id="topic-1"></a>

### 1. 用户与组织管理

“你是谁”和“你在这个团队可以做什么”是两个问题。认证确认账号身份，组织关系描述你属于哪些团队，权限表决定能看、能提交还是能管理。可以先画三张表。users 的一行是账号 12，organizations 的一行是 team-a，memberships 的一行把 12、team-a 和 viewer 关联起来。一个人可以同时是 A 团队读者和 B 团队提交者，每次请求要选中目标团队再取相应权限。

例如用户已登录，可以查看 A 的训练进度，访问 A 的取消接口会被拒绝，同一个用户在 B 团队有 submitter 也不能将 B 的角色带到 A。排查时核对登录令牌当前是否有效、组织成员关系、所需动作和缓存未刷新的时间。撤销权利后还要看之前打开的 Web Terminal 与日志长连接何时停止。给人员和后台机器人设置独立权限，便于定位谁做了修改、撤销是否生效。

把账号、组织成员关系与资源角色拆开。登录层验证签发者、受众、过期时间与签名；授权层由服务端读取成员关系和操作权限。模型、日志、终端和配额是不同操作，至少区分 Viewer、Job Submitter 与管理员。机器集成使用单独身份与短期凭据，独立撤销。

移除成员后的最长生效时间由 token TTL、成员查询缓存与会话策略共同决定。验收要覆盖有平台账号但不在组织、仅有读角色、角色被撤销后请求仍在流式连接上的用户、镜像构建身份误用终端等情形。对事件流和终端定义授权重新检查与关闭方式。

<a id="topic-2"></a>

### 2. 多租户管理

租户可以理解成同一个平台里的独立客户或团队。大家使用相同入口和程序，数据库、对象文件、日志、GPU 额度与操作记录各有边界。一个 HTTP 请求里的组织 ID 只是用户想访问的目标，平台要从身份和成员关系核对这个目标是否允许。任务表中的一行要记录 tenant_id 及自己的任务 ID。一个常见查询写法是带上从认证上下文确认的 tenant_id，再按内部任务号搜索。

例如团队 A 和 B 都有一个叫 `nightly` 的任务。查 A 的列表时先限定 tenant=A，再做排序、分页和下载签名；只限制最后一页的显示会漏掉边界问题。即使 API 查详情做了检查，日志订阅、共享缓存、模型工件 URL 和集群代理也要分别检查。上线前用两个测试账号逐项验证允许与拒绝。专用节点能减少放置层相互影响，仍须落实数据库与文件归属。确定共享与隔离程度时看数据和故障影响。[Kubernetes 多租户](https://kubernetes.io/docs/concepts/security/multi-tenancy/)

从身份和实际成员关系得出 tenant ID。客户端标识可作为访问目标，必须校验。任务、数据集、模型和发布记录的数据库读写以 tenant ID 限定，唯一键与外键设计考虑租户。把 Namespace、仓库项目、对象前缀与集群身份映射进同一租户目录。

隔离检查横跨列表、详情、查询缓存、对象下载、日志和队列。列表在租户条件之后分页；对象下载凭据仅授权相应版本。用户指定镜像和卷需校验允许来源与引用。高隔离需求可采用专用节点、网络或集群，衡量容量利用、故障范围与运维开销。写出共享服务和专属资源的责任边界。

<a id="topic-3"></a>

### 3. 集群管理

集群管理可先当作管理一张机器群目录。目录记录它叫什么、有多大、支持什么以及上次看到它正常在哪里。平台中的一条“集群已注册”表示有一条登记信息，不保证此刻连得上。用向 API 发读请求或工作集群 agent 回报心跳，保存最后成功时间和可调度状态。已经分给该集群的任务，在中央看不到时仍可能由本地接着跑。

例如 A 在 10:00 最后一次上报 8 张可用卡，10:05 无法再联通。把 A 标记为 Unknown，查网络、证书和 agent 状态，先不要把早前数字当实时容量，也别无条件将同一任务复制到 B。恢复时从集群查任务 UID 与运行阶段，再合并中央状态。中心直连容易理解和维护少量集群，agent 可跨不同网络部署但多一套版本、证书和协议。写清失联后哪些新操作暂停、哪些正在运行的策略继续。

记录集群稳定 ID、地域、节点规格、控制面版本、存储类、GPU 资源类型、推理运行时与最后上报时间。分离能力目录、期望配置和近期实际观测。超过心跳时限标记 Unknown，暂缓新任务与自动迁移，已运行任务由集群本地控制器继续处理。

中心 API 直接连接各 Kubernetes API，部署与调用链较简单，凭据和网络访问集中。每集群 agent 出站连接降低入站网络依赖，可管理离线重连，需要协议兼容和 agent 版本治理。分别演练网络分区、证书轮换和过期状态。任务转移需要旧 attempt 停止证据或可验证的 fencing，避免两地同时计算。

<a id="topic-4"></a>

### 4. GPU 资源池管理

资源池是调度层使用的一组可比较设备，不只是所有 GPU 的数字相加。可以设训练池、低延迟推理池或不同卡型池。把节点能力列成表，记录卡型、单机卡数、显存、拓扑和已用数量，用户请求也描述它需要什么。先从能满足硬性条件的机器里挑，再比较排队、靠近数据的位置、隔离和单价。设备正在维护时需要减少新可用容量，仍占用的卡不能假设已经释放。

例如 A 节点有 2 张 40 GiB 卡空闲，B 有 6 张 80 GiB 空闲，总空闲 8 卡。一个只接受单机 8 卡的任务仍排队；一个需要 4 张 80 GiB 的任务可落在 B。大盘同时给出总数和每节点最大可行块。空闲率高但大任务进不去时查碎片、要求的卡型、CPU/内存和同机约束。合并两个低使用池可能节省成本，仍要比较关键负载等待、设备兼容和一次节点故障后可用量。

目录包含型号、显存、物理卡与切片粒度、互联域、NUMA、地域和软件兼容能力。Capacity 是物理或已发现总量，allocatable 是节点对调度器报告的可分配；admitted/reserved 体现已承诺，running 体现占用，usage 指标体现采样活动。将它们按时间和粒度对齐再决定是否扩容。

8 张卡分布在 4 个不同节点时，要求单机 8 卡的任务仍会等待。在资源池匹配阶段记录型号、单机容量、拓扑、数据驻留和电价的过滤理由。节点进入维护或健康异常时先排除新增，再处理现有任务和检查点。共享池配合公平资源策略，专属池支持性能和隔离稳定性。

<a id="topic-5"></a>

### 5. 资源配额管理

配额是一种团队在平台上可以承诺的用量上限，类似同时只许预约两个实验工位。实际卡还要调度到机器，财务可能另定金额上限。数据库的事务把“扣额度”和“写任务”组织成一次共同成功或共同失败的操作，避免扣钱后没有订单。用条件更新让数据库按当前值判断，而不要让两个后端进程各自先读“还剩两张”再同时写回。

从 SQL 小例读流程。CREATE 建一张小表，INSERT 放初始数据，UPDATE 写新值，WHERE 设置才能更新的条件，SELECT 查询。初始上限 2、已用 0。试着连续运行两次下面的 UPDATE，第一条能扣 2，第二条更新零行。后面完整实验还有事务和唯一键。生产还需关联本次预留号与 attempt，再查释放是否只发生一次。看到额度已用但没有 Pod，先判定是排队、外部创建未确认还是孤儿预留，再走对账。

~~~sql
CREATE TABLE quota (tenant TEXT PRIMARY KEY, capacity INTEGER, reserved INTEGER);
INSERT INTO quota VALUES ('team-a', 2, 0);
UPDATE quota SET reserved = reserved + 2
WHERE tenant = 'team-a' AND reserved + 2 <= capacity;
SELECT reserved FROM quota WHERE tenant = 'team-a';
~~~

将上面的 SQL 保存为 `quota.sql`，下面的 Python 保存为同目录的 `read_quota.py`，运行 `python read_quota.py`，应打印 `2`。这里用内存数据库，每次命令重新运行都会清空。把 UPDATE 在 SQL 文件里原样再复制一遍，结果仍应是 2。将第一条 UPDATE 的两个 2 都换成 1，第二条尝试再扣 2，预期仍只有 1。

~~~python
import sqlite3
from pathlib import Path

with sqlite3.connect(":memory:") as db:
    source = Path(__file__).with_name("quota.sql")
    db.executescript(source.read_text(encoding="utf-8-sig"))
    (reserved,) = db.execute("SELECT reserved FROM quota WHERE tenant = 'team-a'").fetchone()
    print(reserved)
~~~

区分平台配额、调度队列额度、设备分配与预算上限。数据库在提交时可预留业务份额，设备实际占用时才开始相应计量。为 reservation 分配独立 ID，限定一次释放。跟踪“数据库有预留、集群无任务”“集群任务已终止、预留仍未释放”等状态，利用定期对账修复。

例如上限 8、已预留 6，两个请求各需 2。使用条件更新 `UPDATE quota SET reserved = reserved + :n WHERE tenant_id = :tenant AND reserved + :n <= capacity`，把由数据库判定的成功更新与作业、outbox 插入放在同一事务。避免网络调用期间持有额度行锁。取消时等待外部终止或确认从未发出请求，才能释放相应占用。

<a id="topic-6"></a>

### 6. 任务提交 API

第一课的 GET 请求立即算出 11 并返回。训练 API 往往几秒内只接单，训练自己可以跑几小时。用 POST 提交 JSON，再用 GET 按任务号查询。比如输入 `{"image":"registry/demo:lab","gpu":2}`，教学平台先验证字段、身份和额度，返回 202 和 `job-17`，查询可看到排队。生产锁定不可变镜像版本，教学输入中的 tag 仅为示意。202 表示接收任务，不保证训练完成或已分配 GPU。

用户发 POST 后断网不知道是否成功，最简单的重试问题是“会不会多跑一单”。给这次业务操作一个重复使用的幂等键。服务器将团队、键和一致的参数固定下来，重试只返回原来的任务号，新参数重用旧键应提示冲突。操作日志要区分请求的 request ID 与逻辑任务 ID。第一次超时先按原键重试或查询状态，排查数据库、事件投递和集群 UID。区分 401、403、409、429 或服务端错误后，再判断要修输入、申请权限还是退避重试。

`POST /jobs` 指定镜像摘要、数据集版本、argv、资源类型和数量。服务端补租户、幂等键、请求 ID 和策略决策。将接受的语义字段规范化为 hash，由租户、端点及幂等键确定重复请求的作用域。相同键与参数返回同一任务，参数变更返回 409。过期与复用幂等键需契合最长重试窗口。

响应 202 附状态查询地址；语法或授权失败要让调用者能区分修改请求与重试。DB 提交后由 outbox worker 创建集群对象，命名来自稳定任务 ID。请求超时可能出现在 DB 提交前或后，调用者用原幂等键重试。读取最新状态和同步训练结果分开，保留历史 attempt。

<a id="topic-7"></a>

### 7. 任务生命周期管理

把任务的一生当一张可以沿箭头移动的状态图。提交后等待是排队，获得许可也可能还在等节点，实际执行后才是运行，结束可能成功、失败或取消。逻辑 job 表示用户想办的一件事，attempt 表示尝试第几次，外部对象 UID 表示这次在集群里的实际执行者。控制面需能把三个名字对应起来。运行失败后起第二次尝试，用户仍只看见一个逻辑任务。

例如 attempt 1 的 Pod 被回收，创建 attempt 2 并开始跑。旧节点恢复后回传 attempt 1 的 Running，不能把主页面退回旧尝试。写状态时要求当前 attempt 与版本匹配。取消键点击后先持久记录意图，看到集群上的资源都已结束才能记相应的释放。遇到任务一直显示 Running 查集群对象是否已终止、事件是否丢失、平台摘要是否停在旧时间。只有依靠日志时应先确认它说明某个实例完成，还是整个任务已经结束。

例如 Requested → Queued → Admitted → Running → Succeeded / Failed / Canceled。取消命令可进入 Canceling，随后等待集群确认。区分逻辑任务、attempt 与 Kubernetes UIDs，重试新增 attempt。写状态带可验证的当前版本，迟到或重复事件不能覆盖其他 attempt 或终态。利用 owner UID 和确定性名称弥合事件丢失与重新查询。

控制面分别保存期望状态、观察状态与最近同步时间。集群对象可能定时清理，终态与失败证据应先持久化。定期检查悬空集群对象、已入队无 Pod、集群任务已终止未回收额度。审计记录“取消请求”“实际终止”“额度释放”三个时间点。

<a id="topic-8"></a>

### 8. 镜像管理

镜像像把应用代码、依赖和启动方式打好的运行箱。仓库里有 tag 标记一个名字，例如 `train:stable`，也有 digest 表示具体内容。tag 可以被移动到新镜像，因此两次提交看似写着相同 stable，实际应用或 CUDA 依赖可能变化。把实际部署引用和运行读出的标识写到任务记录，后面可以追溯为何旧实验与本次不同。

例子是 CPU 节点能拉镜像，arm64 新节点启动时失败。先查仓库访问、架构索引、运行时 image ID 和节点事件，区分没有指定架构与凭据过期。如果拉取用了 3 分钟而加载权重只用 20 秒，先优化节点层缓存或分发布局；若已缓存镜像，实际花时间在外部下载模型，则不重复加工容器层。产物清理策略要保留还在跑的镜像和上一可回滚版本，并能用准备发布的实际节点复测。

登记仓库、镜像、digest、支持架构、构建来源、签名与扫描结果。部署端按摘要拉取，镜像 tag 可作操作别名。删除镜像前检查尚在执行的作业以及回滚版本引用。对多架构镜像记录 manifest index 与容器运行时实际 image ID，安全策略差异按目标架构核验。

拉取失败分辨 TLS、连通、仓库 401/403、缺失 digest 和节点磁盘容量。拉取账号权限最小化，业务表只存凭据引用。比较冷启动中的拉取、解包、模型下载和模型预热时长，确定启用层缓存、预拉取、共享权重缓存的收益。

<a id="topic-9"></a>

### 9. 数据集管理

数据集是训练与评估所用的一组输入记录。初学者可把第一课的四对数字看成一个小数据版本。加入第五对或改了一个标签后，即使文件仍叫 data.csv，这批数据已经不同了。在平台保存清单、版本、各分片位置与校验值，并记录训练集、验证集和测试集各自的样本。这样才能把同一模型的输出变化归因给具体样本，而不需要凭名字猜测。

例如 ds-v2 有训练样本 9,000、验证 1,000。某同学直接在原位置追加 300 条后再跑，结果不再可复现。改成创建 ds-v3，训练记录写明它的版本与分片摘要。读取失败时区分清单本身、对象访问、校验不匹配、文件格式、挂载与数据吞吐。数据访问权收回后要从清单、签名下载和执行中的临时身份查看是否还可访问。删除旧快照先确认仍有无在跑、回溯要求和替代版本。

不可变版本保存 snapshot ID、清单、校验和、样本划分、格式、来源与数据使用条件。预览、下载、训练挂载分开授权。可复用合作数据集维护访问者、许可和撤销机制。训练请求明确指定版本，训练产物和评估资料都能回溯原始数据。

大规模小文件载入可能受对象请求和元数据性能限制。缓存键包含版本或摘要，训练日志记录实际读取版本。删除先禁止新引用、检查进行中作业和复现保留期，再清理存储，记录清理证据与中断后的重试路径。

<a id="topic-10"></a>

### 10. 模型管理

训练结束产生的不是一个“看起来叫 model.bin”的孤立文件。模型管理员保存这次参数从哪份数据、哪份代码、哪个环境和哪次运行出来，附上适用分词器、格式与验证结果。发布可把别名 `prod` 指向已经批准的具体版本，而每次推理对日志保留实际版本。这样在用户投诉输出改变时，能按请求反查是哪份模型产生的。

例子是 v7 由 8 个权重分片组成。上传进程在第 6 个后断开。正确组织成临时上传位置和清单，全部校验完成才把 v7 标成可用。消费端遇到缺分片应报清晰错误，继续使用已有可用版本，避免误把同名目录识别成发布成功。量化版本和原版权重可能共享数据来源但质量、资源和加载方式不同。评审按同一问题集、生成设置与协议复测，质量不合格就保留为不可发布工件。

模型目录关联数据版本、代码提交、训练镜像 digest、训练参数、产物校验和、tokenizer 与评估结果。候选、可发布、已上线、已撤回状态分开管理。对象存储上传成功与版本发布分两步，在所有分片和清单校验后发布有效版本。晋升到 production 的别名变更应有审批、策略或自动化证据。

量化产物、适配器和模型合并记录基础模型与兼容引擎。回滚指向旧部署版本和明确模型快照。评估在相同 prompt corpus 与评价口径下比较质量、延迟、内存和成本。

<a id="topic-11"></a>

### 11. 在线推理服务管理

模型文件批准后，还要放进正在接收用户请求的服务。在线服务管理处理部署、路由、版本、扩缩和回滚。可以先启动少量新版本，只给一小部分新请求，再对比服务质量。把流量接入前确认模型真正就绪，观察谁还在处理旧请求。第一课中的 Prediction 得到数字 11 可以做功能验收；大模型有多段输出，还要确认长文本和流结束的表现。

例如旧版本满载需要 6 张卡，新版本欲先用 2 张卡做灰度，池内只有 1 张卡空闲。不能按期望副本直接推定已就绪。先评估再加卡、缩小候选或延后发布。对相同用户类型比较 5% 候选、95% 基线的首 token 延迟、截断和质量，确认样本足够。用户错误升高时切回仍然热的旧副本，同时让已在途的旧流或候选流按策略排空。记录回退多长时间恢复到原 SLO。

发布版本绑定模型、运行时与参数。新建小规模候选，验证 readiness、协议、流式完成和质量，逐步切流。按版本比较 TTFT、错误率、取消率、吞吐、单位成本和长文本质量。流式连接可能跨越切换时刻，应在路由停止新流量后留出 drain。

部署需要同时容纳新旧版本时核算两套模型权重和 KV cache。容量不足时，增加容量、分批切换与短暂停机对用户影响各异。定义暂停放量阈值、排除低样本波动的方法及回滚路由和可用副本。

<a id="topic-12"></a>

### 12. 日志实时查看

用户提交训练后希望在 10:00:30 就看到“正在加载数据”，不用每隔一秒点刷新。后端可以不断向页面推送日志。SSE 向一个方向持续发送；WebSocket 支持双向交互。先给每次尝试和容器确定身份。用户切到另一个 attempt 时，应该区分之前的错误和当前运行。传日志不需要知道 GPU 算法，但涉及权限、速度、保留时长和每个客户端占用的缓冲。

例如最后成功收到游标 105，网页重连请求从 106 继续。若日志已清理到 120，先明确缺少部分，不假装已经完整恢复。一个容器每秒输出 1,000 行，浏览器一秒只能处理 100 行，后端不能无限积压。可按额度停止长连接、分片传输或跳至较新数据，向用户展示缺口。排查中比对 Pod 日志、集中日志和浏览器收到的范围，确认是否是应用没有写、采集器没送、查询范围错或用户失去授权。

SSE 适合日志的单向流，WebSocket 适合双向会话。请求先校验任务和租户，行数据标注 job/attempt/pod/container，带时间或后端提供的游标。断线重连尽量从游标续传；游标过期明确告知。限制同时连接数、读取速率和服务端内存，给慢客户端设背压或中止策略，记录丢弃和延迟。

Pod 日志擅长当前实例查询，跨 Pod、节点或重启的日志应由集中系统保留，生产环境过滤密钥与敏感用户内容。复测 job 重新排队、容器重启、对象删除后的日志读取与权限范围。

<a id="topic-13"></a>

### 13. Web Terminal

网页终端让用户用浏览器给容器里的进程发字符，并接收程序输出。第一课是在自己的本机终端输入命令。平台里的终端针对其他机器上的容器，因此除了连通，还要明确登录人可以进入的租户、任务、Pod 实例和容器。TTY 是交互终端常用的会话形式，会处理回显、窗口尺寸和输入输出。能看日志与能在容器执行诊断命令应是不同权限。

例如作业里的 Pod 名为 `trainer-0`，Pod 重建前后名字可能相同但 UID 不同。已经建立的连接不能无声切到新实例，应结束并重新验证身份。用户关闭浏览器后后台连接也要回收。找故障时核对网页连接、代理权限、当前容器运行状态和允许的操作。用独立实验任务验证断连、失权和审计，不用生产工作负载测试。只读日志、预设诊断与交互接入可以给不同权限级别，各自验收。

终端由代理与 Kubernetes `pods/exec` 管理，含双向流、TTY resize、网络断线和会话回收。按组织、namespace、Pod UID、容器及操作授权，防止同名对象替换。独立服务账号限定能力，业务层在握手以及 session 期间核对会话有效性。

保存谁、何时、访问何目标、持续多久和是否被拒绝。构建离线诊断任务和日志出口便于受限工作负载排错。测试撤销角色后的会话行为、容器退出后的连接清理和访问跨租户目标被拒绝。

<a id="topic-14"></a>

### 14. 资源计量与计费

业务账单就像根据工位预约的时间段出明细。任务申请 4 卡不等于花费 4 卡小时，还要看实际分配了多久。配额的作用是让并发规模可控；计量持久保存已分配时段和资源规格；计费把每个时段乘适用单价，然后按约定结算。平台可以另给性能看板展示忙碌时和产出，对账时确认口径。

例如 job-1 尝试 1 占 2 卡 15 分钟后故障，尝试 2 又占 2 卡 45 分钟并成功。按分配统计为 0.5+1.5=2 卡小时。如果最初按作业完成只收 1.5，就忽略失败成本。资源释放消息重放时先按 allocation ID 和事件号去重。价格变更、跨期和修正需保留原始账目和补差记录。审批成本优化时同时看单位成功产出和总体物理费用，避免单项租户转移后声称总费用减少。可复用 [16 的价格切换实验](./16_AI_Metrics.md) 验证计算。

账本保留分配开始结束、allocation ID、GPU SKU、tenant、job、attempt、价目表版本和币种。重复事件幂等消费，费率或账期变化按半开区间拆分，迟到事件可由补差入账。监控 GPU 数、GPU seconds 和使用率分别有不同定义，账单可重放原始记录。

审计平台月报时向上对齐物理机时与总成本，向下对齐每个任务和租户的分配区间。共享 GPU 采用模型约定的切片权重或实际占用策略，明确价格分摊差额。成本优化要带成功产出，例如每成功训练和每百万达标输出 token。

<a id="topic-15"></a>

### 15. 审计日志

普通日志帮助工程师看“发生了什么错误”，审计记录帮助组织追查“谁对哪个对象做了哪条操作，结果怎样”。例如管理员把 A 的 GPU 配额从 4 改到 8，这条记录应该关联组织、操作者、时间、动作、对象、旧值与新值以及请求 ID。若实际改变涉及调用 Kubernetes，也可用对象 UID、时间和专用服务身份对齐 API 审计。用户取消、模型生产别名变化、终端连接和配额修正都要定义可追溯的记录要求。

例子是 11:03 看见线上模型已切换但发布面板没变化。查业务审计的动作记录，确认请求版本与目标租户，再用集群对象 UID 查询谁改了路由。如果记录中断，排查事务事件是否写入、传输是否堆积、接收端是否可用。对值班人的调试日志可采样，必要的操作审计按要求留存，访问也需受控。保存摘要和引用，命令、请求正文、模型输入可能含敏感内容，需要先约定允许记录的字段。[Kubernetes 审计](https://kubernetes.io/docs/tasks/debug/debug-cluster/audit/)

业务审计记录操作者、身份代理、组织、动作、资源、时间、结果、请求 ID 与版本。关联集群 API 审计时用时间、对象 UID、ServiceAccount 与请求 ID 核对。角色授予、配额变更、任务取消、登录失败、镜像批准、模型上线、访问日志和终端按动作设置留存。

调试日志可聚合与采样，计量和审计事件需要完整可验证。审计层用受控存储、受限读取和冗余实现留存，对密钥、用户 prompt 和授权内容做最小存储与脱敏。明确审计出口失联时是写同事务 outbox、受控缓冲还是阻断特定高风险操作，演练恢复对账。

## 一条可靠提交路径

~~~mermaid
sequenceDiagram
    participant U as 用户或 CI
    participant A as 平台 API
    participant D as SQL 与 Outbox
    participant W as Dispatcher
    participant K as 集群 API 与 Controller
    U->>A: 提交训练请求与幂等键
    A->>D: 同事务预留配额并写任务与事件
    D-->>A: 提交成功与任务 ID
    A-->>U: 202 与状态地址
    W->>D: 领取待投递事件
    W->>K: 以稳定名称创建并核对对象归属
    K-->>W: 返回 UID 或支持按稳定名称查询
    W->>D: 更新外部对象引用和投递状态
    U->>A: 查询同一个任务
~~~

| 边界 | 需持久化 | 失败后如何恢复 |
| --- | --- | --- |
| API ↔ DB | 幂等记录、任务、配额及事件 | 同键重读并校对 hash |
| Worker ↔ Cluster | 目标集群及稳定对象键 | 精确 GET，看到匹配的 owner 才确认 |
| Cluster ↔ 平台状态 | UID、attempt、观测时钟、终态 | 筛掉陈旧或重复事件，定期拉取对账 |
| 业务 ↔ 账单 | 分配与释放事件、价目配置 | 回放与补差，保留账期和版本 |

<a id="practice"></a>

## 实践 · 并发提交、丢 ACK 和终态竞态

将代码保存为 `platform_lab.py`。Python 3.10+，SQLite 模拟平台库和独立的集群持久化边界。无需部署 Kubernetes 即可验证事务、重复投递和终态约束。

~~~python
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import uuid

def connect(path):
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection

def initialize(db, cluster):
    with closing(connect(db)) as conn:
        conn.executescript("""
        CREATE TABLE quota (
            tenant TEXT PRIMARY KEY, cap INTEGER NOT NULL, used INTEGER NOT NULL,
            CHECK (used >= 0 AND used <= cap)
        );
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL REFERENCES quota(tenant),
            idem TEXT NOT NULL, hash TEXT NOT NULL, gpu INTEGER NOT NULL CHECK (gpu > 0),
            state TEXT NOT NULL, UNIQUE (tenant, idem)
        );
        CREATE TABLE outbox (
            job_id TEXT PRIMARY KEY REFERENCES jobs(id), sent INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO quota VALUES ('tenant-a', 2, 0), ('tenant-b', 2, 0);
        """)
    with closing(connect(cluster)) as conn:
        conn.execute("CREATE TABLE cluster_job (name TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE)")

def submit(db, tenant, idem, payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(raw).hexdigest()
    gpu = payload["gpu"]
    if isinstance(gpu, bool) or not isinstance(gpu, int) or gpu <= 0:
        return 422, "invalid gpu"
    with closing(connect(db)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, hash FROM jobs WHERE tenant=? AND idem=?", (tenant, idem)
        ).fetchone()
        if row:
            conn.commit()
            return (202, row[0]) if row[1] == digest else (409, "idempotency conflict")
        changed = conn.execute(
            "UPDATE quota SET used=used+? WHERE tenant=? AND used+?<=cap", (gpu, tenant, gpu)
        ).rowcount
        if changed != 1:
            conn.rollback()
            return 409, "quota unavailable"
        job_id = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, 'queued')",
            (job_id, tenant, idem, digest, gpu),
        )
        conn.execute("INSERT INTO outbox(job_id) VALUES (?)", (job_id,))
        conn.commit()
        return 202, job_id

def dispatch(db, cluster, job_id, lose_ack=False):
    with closing(connect(db)) as conn:
        entry = conn.execute(
            "SELECT sent FROM outbox WHERE job_id=?", (job_id,)
        ).fetchone()
        if entry is None or entry[0]:
            return

    name = f"train-{job_id}"
    with closing(connect(cluster)) as conn:
        # 独立数据库代表 Kubernetes API 已持久化。
        conn.execute(
            "INSERT INTO cluster_job VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
            (name, job_id),
        )
        owner = conn.execute(
            "SELECT job_id FROM cluster_job WHERE name=?", (name,)
        ).fetchone()
        if owner != (job_id,):
            raise RuntimeError("object ownership conflict")

    if lose_ack:
        raise TimeoutError("cluster committed, acknowledgement lost")

    with closing(connect(db)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE jobs SET state='running' WHERE id=? AND state='queued'", (job_id,))
        conn.execute("UPDATE outbox SET sent=1 WHERE job_id=?", (job_id,))
        conn.commit()

def settle(db, tenant, job_id, terminal_state):
    # 事件代表外部作业已经停止或完成。
    if terminal_state not in ("succeeded", "failed", "canceled"):
        raise ValueError(terminal_state)
    with closing(connect(db)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        item = conn.execute(
            "SELECT gpu FROM jobs WHERE tenant=? AND id=? AND state='running'",
            (tenant, job_id),
        ).fetchone()
        if item is None:
            conn.rollback()
            return False
        conn.execute("UPDATE jobs SET state=? WHERE id=?", (terminal_state, job_id))
        conn.execute("UPDATE quota SET used=used-? WHERE tenant=?", (item[0], tenant))
        conn.commit()
        return True

def run(directory):
    db = directory / "platform.db"
    cluster = directory / "cluster.db"
    initialize(db, cluster)
    payload = {"gpu": 2, "dataset": "demo@v1"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit, db, "tenant-a", "k1", payload)
        second = pool.submit(submit, db, "tenant-a", "k1", payload)
        result = first.result()
        assert result == second.result() and result[0] == 202

    job_id = result[1]
    assert submit(db, "tenant-a", "k1", {"gpu": 1}) == (409, "idempotency conflict")
    assert submit(db, "tenant-a", "k2", {"gpu": 1}) == (409, "quota unavailable")
    try:
        dispatch(db, cluster, job_id, lose_ack=True)
    except TimeoutError:
        print("API commit succeeded even though the dispatcher lost its response")

    dispatch(db, cluster, job_id)
    with closing(connect(cluster)) as conn:
        assert conn.execute("SELECT count(*) FROM cluster_job").fetchone() == (1,)
    assert settle(db, "tenant-b", job_id, "canceled") is False
    with ThreadPoolExecutor(max_workers=2) as pool:
        success = pool.submit(settle, db, "tenant-a", job_id, "succeeded")
        cancel = pool.submit(settle, db, "tenant-a", job_id, "canceled")
        assert sum((success.result(), cancel.result())) == 1

    with closing(connect(db)) as conn:
        assert conn.execute("SELECT used FROM quota WHERE tenant='tenant-a'").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM jobs").fetchone() == (1,)
        print("final state:", conn.execute("SELECT state FROM jobs").fetchone()[0])
        print("one job, one external object, one terminal transition, one quota release")

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="platform-lab-") as directory:
        run(Path(directory))
~~~

执行 `python platform_lab.py`。预期打印 ACK 丢失提示、一个终态和一次资源释放。终态根据线程时序可能是 succeeded 或 canceled。另把首次并发请求改为不同幂等键，保持每个请求 2 卡，预期一个获得额度，另一个配额不足；同时调整断言以匹配该场景。SQLite 临时数据库正常运行后随脚本退出清理。

实验使用 `BEGIN IMMEDIATE` 串行化两个写事务。生产可用 PostgreSQL 条件更新、唯一索引及行锁保持并发安全。多个 worker 通过短事务领取 lease，可用 `SELECT ... FOR UPDATE SKIP LOCKED` 读取任务，外部 I/O 放锁外，超时后去集群查对象归属。此例只模拟 Job API 持久化和终态确认，生产需要补上取消意图到外部确认、outbox 迟到触发、Pod 资源释放和审计投递。扩展练习先定义取消与投递的状态转换表，再逐案加故障注入。

## 生产演练 · 取消撞上在途投递，怎样释放额度

前一实验只在集群已报告运行后竞争终态。生产取消还会撞上 worker 已领到事件、外部创建尚未确认，或者分区中的作业继续执行。把三个时刻拆开：**取消意图已提交、旧尝试失去正式提交权、外部执行已停止且无法再创建**。前两项改变业务可见性，第三项才提供释放占用的证据。把版本判断与发布写入放在同一事务，保证晚到进度不能恢复提交权。

| 发现的状态 | 处理 | 可释放条件 |
| --- | --- | --- |
| queued，发出事件尚未被领取 | 在同一事务取消与废止事件，领取动作校验现有状态 | 确认没有活跃或已派发尝试 |
| dispatching，创建请求结果未知 | 进入 Canceling，推进提交世代，保留额度，用确定性名称查集群 | 证明在途创建已被封闭，确认无活跃执行 |
| 已找到运行对象 | 核对 namespace、任务 ID、attempt 与对象 UID，发取消并等待 | 对象停止且 GPU 回收，worker 没有同次创建权 |
| 已停止，迟到 worker 回报成功 | 拒绝旧世代正式产物，保留可审计的尝试记录 | 原释放事件保持幂等 |
| API 分区，所有状态长时间未知 | 继续对账，显示未知与人工处理路径 | 仅凭 TTL 或一次 API 404 证据不足 |

### 最小状态机回放

本地只需 Python 3.10+。下面用内存 SQLite 记录业务状态，并独立创建一张模拟集群表，回放确定性交错。脚本中的 `dispatch_closed` 与 `no_running_pods` 是已取到的外部证据，生产须由可靠协议或控制器验证。将代码保存为 `cancel_replay.py`。

~~~python
import sqlite3

db = sqlite3.connect(":memory:")
cluster = sqlite3.connect(":memory:")
db.executescript("""
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, epoch INTEGER NOT NULL, state TEXT NOT NULL, held INTEGER NOT NULL
);
CREATE TABLE result (
    job_id TEXT PRIMARY KEY, epoch INTEGER NOT NULL, manifest TEXT NOT NULL
);
INSERT INTO jobs VALUES ('a', 1, 'queued', 1), ('b', 1, 'queued', 1), ('c', 2, 'running', 1);
""")
cluster.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, uid TEXT NOT NULL, active INTEGER)")
cluster.commit()

def lookup(job):
    return db.execute("SELECT epoch,state,held FROM jobs WHERE id=?", (job,)).fetchone()

def claim(job):
    with db:
        return db.execute("""
          UPDATE jobs SET state='dispatching'
          WHERE id=? AND state='queued' AND epoch=1
        """, (job,)).rowcount == 1

def request_cancel(job):
    with db:
        # queued 带条件转终态，保证领到事件的 worker 不再符合 claim 谓词。
        queued = db.execute("""
          UPDATE jobs SET epoch=epoch+1,state='canceled',held=0
          WHERE id=? AND state='queued'
        """, (job,)).rowcount
        if queued:
            return
        db.execute("""
          UPDATE jobs SET epoch=epoch+1,state='canceling'
          WHERE id=? AND state IN ('dispatching','running')
        """, (job,))

def commit_result(job, worker_epoch):
    with db:
        accepted = db.execute("""
          UPDATE jobs SET state='succeeded'
          WHERE id=? AND epoch=? AND state='running'
        """, (job, worker_epoch)).rowcount
        if accepted:
            db.execute("INSERT INTO result VALUES (?, ?, 'checked-manifest')",
                       (job, worker_epoch))
        return bool(accepted)

def settle_cancel(job, epoch, dispatch_closed, no_running_pods):
    if not (dispatch_closed and no_running_pods):
        return False
    with db:
        return db.execute("""
          UPDATE jobs SET state='canceled',held=0
          WHERE id=? AND epoch=? AND state='canceling' AND held=1
        """, (job, epoch)).rowcount == 1

assert claim("a")
request_cancel("a")
assert lookup("a") == (2, "canceling", 1)

# 短暂查不到外部对象，先拒绝释放。其实旧 worker 的请求仍在路上。
assert not settle_cancel("a", epoch=2, dispatch_closed=False, no_running_pods=True)
with cluster:
    cluster.execute("INSERT INTO jobs VALUES ('a', 'job-uid-1', 1)")

assert not commit_result("a", worker_epoch=1)
assert db.execute("SELECT count(*) FROM result").fetchone() == (0,)
assert not settle_cancel("a", epoch=2, dispatch_closed=True, no_running_pods=False)

# 观测归属后向同一 UID 发终止并取得停止证据。
candidate = cluster.execute("SELECT uid, active FROM jobs WHERE id='a'").fetchone()
assert candidate == ("job-uid-1", 1)
with cluster:
    cluster.execute("UPDATE jobs SET active=0 WHERE id='a' AND uid=?", (candidate[0],))
no_pods = cluster.execute("SELECT active FROM jobs WHERE id='a'").fetchone() == (0,)
assert settle_cancel("a", 2, dispatch_closed=True, no_running_pods=no_pods)
assert not settle_cancel("a", 2, dispatch_closed=True, no_running_pods=no_pods)
assert lookup("a") == (2, "canceled", 0)

request_cancel("b")
assert not claim("b")
assert lookup("b") == (2, "canceled", 0)

# 当前 attempt 仍在执行时，单独验证旧提交世代已失效。
assert not commit_result("c", worker_epoch=1)
assert commit_result("c", worker_epoch=2)
assert not commit_result("c", worker_epoch=2)
assert db.execute("SELECT job_id, epoch FROM result").fetchall() == [("c", 2)]

print("late creation kept quota reserved, stale result rejected, one release")
print("pre-dispatch cancel prevents later claim")
~~~

执行 `python cancel_replay.py`，应输出两条通过信息。再把 settle 的两个证据改成只看 `no_running_pods`，首次未知创建场景应断言失败。恢复正确实现，记录发生早释放的步骤。脚本使用内存数据库，运行完成不留下状态。

### 转为生产预案

- **封闭投递** 在可见的 durable intent、稳定 attempt 命名和幂等创建基础上，明确谁能宣布旧 attempt 不再有 create 请求。若平台拥有集群准入或本地控制器，可以用 attempt 世代校验来拒绝陈旧创建；若调用方不能保证原子检查与外部创建，worker 即使租约过期也可能已经发出请求。保留 Canceling、隔离正式结果并继续对账，直到得到可靠终止条件。
- **处理产物** 允许尝试写各自临时路径，正式模型指针、终态和入账通过 epoch 校验与事务发布。审计关联 task ID、attempt、UID、请求 ID 与观测时间；内部读到 Running 不等于获准发布模型。
- **放量与回退** 在隔离租户模拟集群超时、迟到 Create 和终态乱序。监控 Canceling 的最老年龄、重复事件、孤儿作业与额度差额。凡出现创建权不清却释放、旧产物成功发布或同一分配重复回收，停止自动释放与重派，保留记录，回退 worker 和策略配置并按对象 UID 对账。只停止实验中的任务，保留演练日志与状态机版本。数据库的隔离级别、事务重试和行锁顺序随平台选型复核。[PostgreSQL 行级锁](https://www.postgresql.org/docs/current/explicit-locking.html)

## 分层自测 · 从一张任务单到可运营的平台

- **入门** 在 SQLite 小例连续更新两遍，问为什么仍显示预留 2。答案思路是更新第二次前，WHERE 用当前值计算 `2+2<=2` 不成立。接着解释提交返回 202 为何暂时还看不到训练结果。
- **进阶** 实践脚本里故意让外部 API 已创建却没有回给 worker 确认。答案思路按稳定名字查回同一个外部对象，保留作业 ID 和使用量；再配合两个租户的读取测试，解释幂等与权限检查是不同问题。
- **生产** 演练租户取消时恰好工作集群失联。回答能否释放卡、是否重派和如何对账。答案思路先持久化意图与当前 attempt，隔离迟到的正式产物，等到可靠停止与在途创建封闭证据后再释放。列出最老取消等待、重复创建和账单差额阈值与回滚负责人。

<a id="review"></a>

## 面试案例与验收

- **客户端超时重试后多跑两次训练。** 标出数据库和集群两个提交点，检查幂等键的范围、唯一约束、请求 hash、outbox 重放与对象 UID。若存在孤儿，区分补登记还是清理，核对额度与账单。
- **集群掉线 20 分钟，任务需要迁移。** 判断旧集群是否仍可能运行、checkpoint 是否完整、跨域数据是否允许移动。用唯一 attempt 和可验证排他条件做迁移，演练旧连接重新上线与集群故障反复两种情形。
- **晚到完成事件覆盖了已取消状态，配额重复释放。** 设计条件状态更新、资源 claim 释放状态和不可变事件，描述按 attempt 与外部 UID 验证的方案，列出终态冲突的决议。
- **新模型上生产后出现长请求流式中断。** 以模型修订和输入长度定位，获取网关流、引擎与 GPU 指标。旧版本仍热时回切并排空在途连接，监控 SLO goodput 恢复后复盘。
- [ ] 架构图能解释每个事务边界和失败重放路径。
- [ ] 用脚本证明同一次业务提交只创建一个任务，只扣和释放一次额度。
- [ ] 提交租户权限矩阵、一次账单修正记录和一次真实或模拟的发布回退报告。

## 跨章设计评审 · 在线推理与训练共用 GPU 池

用四台四卡节点 A、B、C、D 做一次容量评审。以下数字为演练输入。线上高峰 60 请求/s。在固定请求长度分布与 SLO 下，演练采用的单卡单副本容量为 18 个达标请求/s。训练租户有一个需要单节点四卡的作业。目标是失去任意一个推理节点后仍能处理峰值请求。验收依据为达标请求数、失败率和尾延迟，并保留超时样本。

### 从负载得出放置约束

峰值需要至少 `ceil(60 / 18) = 4` 个可用推理副本。如果以 A、B、C 三节点各放两个副本，任一节点失效后保留四个，容量估算为 72 请求/s。此估算假设同节点两副本已共同压测，且入口能在故障后把请求分给存活副本。故障探测、端点更新、客户端重试和请求突发仍需取证。把副本选址、故障域和请求分布写入发布验收。 [07 K8s 资源调度](./07_K8s_Scheduling.md) · [14 大模型推理服务](./14_LLM_Inference.md)

正常放置后 A/B/C/D 的剩余卡数为 `[2, 2, 2, 4]`，单机四卡训练仅能在 D 启动。D 运行其他作业后即使 A/B/C 合计剩六卡，四卡请求也要等待同节点释放。给训练声明资源池和队列，按可行节点数、准入等待和首次有效 step 度量影响。如果资源池隔离是硬约束，报告各池可用容量与共享容量。 [10 Kubernetes GPU 管理](./10_K8s_GPU.md) · [11 AI 任务调度](./11_AI_Scheduling.md)

### 演练顺序与决策记录

| 步骤 | 操作 | 通过依据 |
| --- | --- | --- |
| 发布前记录 | 固定镜像摘要、模型版本、负载分布和资源请求，记录端点与每节点副本 | 可追溯到服务修订，能从原始请求日志重算 SLO |
| 训练已占用 D | 提交另一个同型四卡作业，保存队列、Pod 事件和可行节点 | 能区分已入队、未准入和已准入但尚无可行节点 |
| 单节点退出服务 | 在独立集群模拟 A 的端点下线，保持流量和模型不变 | 观察端点收敛时间，收敛后可用副本 ≥ 4，60 请求/s 基准仍达标 |
| 发布尝试 | 按实际策略发出金丝雀，记录 held、Pending、Ready 与失败原因 | 无空闲槽位或指标低于目标时中止推广，旧版本保留足量可用副本 |
| 恢复与复测 | 清理试验作业，恢复端点和放置，重复同一负载 | 端点和训练状态恢复预期，故障期间的分配与用量可对账 |

第一轮可用 Python 模拟和纸面容量计算，控制流验证可在 kind 上按 CPU 等价槽位进行。真实 60 请求/s 承诺需要目标模型、GPU、网络路径和生产代表性负载验证。实验只对自建命名空间、临时服务或独立节点池操作。先观察数据再扩大范围，记录授权环境、版本、开始和结束时间。 [04 K8s 工作负载](./04_K8s_Workloads.md) · [05 K8s 网络](./05_K8s_Networking.md) · [16 AI 平台专项监控](./16_AI_Metrics.md)

### 简历项目交付

提交一张放置图、一张正常/故障/恢复的对照结果表和一份失败复盘。复盘要能回答何时需要加卡、何时应调整放置或限制准入、为何当前回退条件能保护正在运行的作业。任何数字都标明来自真实服务、CPU 模拟还是容量推算。

## 官方参考

- [Kubernetes 多租户](https://kubernetes.io/docs/concepts/security/multi-tenancy/)
- [Kubernetes Auditing](https://kubernetes.io/docs/tasks/debug/debug-cluster/audit/)
- [Kubernetes API Concepts](https://kubernetes.io/docs/reference/using-api/api-concepts/)
- [PostgreSQL 事务隔离](https://www.postgresql.org/docs/current/transaction-iso.html)
- [PostgreSQL SELECT 锁语义](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE)
- [FinOps FOCUS 规范](https://focus.finops.org/focus-specification/)
