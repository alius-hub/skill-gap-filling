# 05 K8s 网络

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./04_K8s_Workloads.md) · [下一章](./06_K8s_Storage.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. Kubernetes 网络模型](#topic-1)
- [2. Service](#topic-2)
- [3. ClusterIP / NodePort / LoadBalancer](#topic-3)
- [4. Ingress / Gateway API](#topic-4)
- [5. CoreDNS](#topic-5)
- [6. CNI 网络插件](#topic-6)
- [7. Calico / Cilium](#topic-7)
- [8. NetworkPolicy](#topic-8)
- [9. Pod 跨节点通信原理](#topic-9)

</details>

**同一条请求有三个不同的名字。** 客户端用服务名寻找入口，DNS 把名字解析成地址，端点记录给出实际后端的地址和端口。下文的 10.x 地址都是示意值。自己实验时用 `get svc` 读服务入口，用 `get pods -o wide` 找实例地址。画箭头时也写上端口，很多故障来自地址正确但端口错误。

**学习目标** 能追踪客户 Pod 到模型实例的 DNS、Service 与 Pod IP 路径，定位网络策略、端口和跨节点问题。

## 核心知识

**先画出第一课的一次访问。** 在本机，`127.0.0.1:18090` 直接找到 Python 进程。在集群里，请求要送到两个随时会重建的副本之一。下面使用 [第一课清单](./starter/k8s.yaml) 的资源名，IP 都是教学假设。先学 1、2、5 并完成同一客户端三次请求，再学外部入口 3、4 与节点网络 6～9。

~~~text
客户端 Pod 先问 DNS，“batch-demo 在哪里？”    → 10.96.1.20
客户端连接 10.96.1.20:80，发送 /predict?batch=5
             ↓ 节点上的 Service 转发规则选择一个端点
             ├─ 10.244.1.7:8000  Pod A
             └─ 10.244.2.9:8000  Pod B
命中的 Python 进程计算结束，沿已建立的连接返回 11.0
~~~

DNS 负责回答地址，TCP 建立连接，HTTP 约定请求路径、参数与响应，应用执行计算。这几步都需要时间。本章实验使用 Ubuntu Bash 和 `k() { kubectl --context kind-infra-lab "$@"; }`。正文中的 NAME 等占位词替换为真实名称。下半章沿用 04 的 `default/lab-api` 静态服务，它的 `/health` 返回 ready。

<a id="topic-1"></a>

### 1. Kubernetes 网络模型

先确定“我”在哪里。普通 Pod 有自己的网络命名空间，可以理解成一组独立的网卡、地址、端口和路由表。同一 Pod 的主容器与辅助容器共享这套网络，`127.0.0.1` 指向这个 Pod 自己。若两者都想独占监听 `0.0.0.0:8000`，后启动的进程可能报端口占用。不同 Pod 通常可以各自监听 8000。启用 `hostNetwork` 的 Pod 使用节点网络，要另行分析端口冲突。

假设客户端 Pod A 要访问 Pod B。A 访问 `localhost:8000` 只会找本地进程。A 应使用 B 的 IP 或 Service 名。B 的进程若只绑定回环地址，B 自己访问会成功，A 仍连不上。打开 [Dockerfile](./starter/Dockerfile) 看 `LAB_HOST=0.0.0.0`，它让进程监听容器所在网络空间内的所有 IPv4 接口。客户端仍需填写可到达的目标 IP。

普通 Pod 按设计能在集群网络中直接按 Pod IP 互通，策略可以进一步限制。首先用 `k get pods -A -o wide` 找到客户端和服务端的 IP 与节点，再从真实客户端测试。若能收到该应用返回的 400，说明该次请求已走到应用层，应优先核对参数。若根本建不了 TCP 连接，才优先检查地址、端口、网络策略与路由。

<a id="topic-2"></a>

### 2. Service

每次更新都可能换掉 Pod IP。Service 给客户端提供稳定的名字和入口。对于带选择器的普通 ClusterIP Service，控制器按同一命名空间内的 Pod 标签找候选后端，把地址、端口、所属 Pod 和状态写进 EndpointSlice。kube-proxy 或替代实现根据这些信息配置转发。请求经过节点的数据面，不需要逐次查询控制面。

对照第一课清单，依次找出 `selector.app=batch-demo`、`port: 80`、`targetPort: http` 和容器中 `name: http` 对应的 `containerPort: 8000`。命名端口允许不同版本用相同名称指向各自的数字端口。清单声明端口并不会启动进程，仍要核对服务实际监听地址。

用 `k -n batch-study get endpointslices -l kubernetes.io/service-name=batch-demo -o yaml` 核对所有分片。没有地址时先查选择器和标签。地址存在但 `conditions.ready=false` 时先查探针、终止状态。地址就绪但 `ports[].port` 与进程实际端口不符时，直接请求 Pod IP 做对照。修复后等待控制器和节点都更新。长连接通常复用已选端点，新增副本就绪后，要用多个新连接并对照每个副本的请求数和 token 量检查分布。

<a id="topic-3"></a>

### 3. ClusterIP / NodePort / LoadBalancer

选入口前先确定请求从哪里发起。假定应用监听 8000，Service 入口为 80，示例节点端口为 31080，实际值用 `k get svc -o wide` 查看。

| 类型 | 客户端连接哪里 | 新增依赖与典型失败 |
| --- | --- | --- |
| ClusterIP | 集群内服务名或虚拟地址的 80 端口 | 依赖 Service 转发与健康端点，外部电脑通常没有到虚拟地址的路由 |
| NodePort | 可达的节点地址加 31080 | 还依赖节点地址范围、路由和防火墙，转发可跨节点 |
| LoadBalancer | 平台分配的 IP 或域名及入口端口 | 需要云控制器或本地负载均衡实现，后端可能走节点端口，也可能直接到 Pod |

若 LoadBalancer 的 EXTERNAL-IP 长时间是 Pending，先查 `k describe svc NAME` 的事件、控制器能力、地址池和云端权限。kind 节点本身是容器，Windows 主机能访问哪一个节点端口还取决于端口映射与网络。`port-forward` 可用于调试应用，验证 NodePort 或负载均衡还得从入口实际访问。

`externalTrafficPolicy: Local` 要求外部流量在接入节点使用本地后端。只有两台机器运行服务却把入口流量送到三台，会有节点无本地后端。检查外部健康检查、后端摘除、源地址保留和流量倾斜。若实例集中在一个节点，预期每台节点平均分流也可能导致单个实例过载。

<a id="topic-4"></a>

### 4. Ingress / Gateway API

假设同一域名 `ai.example.test` 的 `/predict` 应去推理服务，`/jobs` 应去任务平台。传统四层转发主要看 IP、端口和协议，按 HTTP 域名与路径选择后端需要七层网关。Ingress 用规则声明主机名、路径匹配方式和目标 Service 端口。先查 `k get ingressclass` 和实际控制器，仅创建规则不会自动产生一个能接请求的进程。

Gateway API 可以把职责分开。平台组用 GatewayClass 确定实现，用 Gateway 配监听器、证书与哪些命名空间能挂接路由。应用组的 HTTPRoute 用 `parentRefs` 指向网关、`matches` 选择请求、`backendRefs` 指向 Service 的 **80** 端口。跨命名空间挂接关注 `allowedRoutes`，路由跨空间引用后端还要由目标空间用 [ReferenceGrant](https://gateway-api.sigs.k8s.io/reference/api-types/referencegrant/) 授权。

先在目标集群运行 `k api-resources --api-group=gateway.networking.k8s.io` 确认已安装所需资源。排错依次查 Gateway 的 Programmed、HTTPRoute 对应父级的 Accepted 与 ResolvedRefs。若入口能响应却返回 404，比较请求 Host、路径和改写规则。HTTPS 还会在握手时发送用于选择证书的主机名 SNI。用真实入口地址代替 IP 占位值，`curl --resolve ai.example.test:443:IP https://ai.example.test/health` 可在保留域名和证书校验的同时指定目标地址。

<a id="topic-5"></a>

### 5. CoreDNS

DNS 把名字转换为地址。集群里常由 CoreDNS 根据 Kubernetes 的 Service 信息回答问题。假定集群域是 `cluster.local`，同一命名空间的客户端可直接使用 `lab-api`。位于另一命名空间的客户端应使用 `lab-api.default` 或完整域名 `lab-api.default.svc.cluster.local.`。普通 ClusterIP Service 一般解析到虚拟地址，即使后端暂时为空仍可能有 DNS 结果。无头服务常直接返回符合条件的端点地址。

用下方已创建的 net-debug 执行 `k exec net-debug -- cat /etc/resolv.conf`。`nameserver` 是客户端尝试联系的解析器，可能是节点缓存。`search` 给短名补上候选后缀。若 `ndots:5`，常见解析器会先为少于 5 个点的名字尝试搜索域。完整域名末尾的点表示从根开始的绝对名称，可减少无效补全。频繁短连接和失败重试会放大查询负担。

比较服务名、完整域名和直接 IP 三种请求。NXDOMAIN 表示该查询名不存在，先查拼写和命名空间。超时时检查客户端是否能连接解析器的 UDP 和 TCP 53 端口。SERVFAIL 表示解析器处理失败，结合 CoreDNS 就绪状态、日志和上游排查。只有某台节点失败时，对比该节点的缓存与到 DNS 服务的路径。

<a id="topic-6"></a>

### 6. CNI 网络插件

CNI 规定运行时如何调用插件，把一个网络命名空间接入网络。Pod 沙箱为其中的容器提供共享网络环境。常见 Linux 实现创建一对虚拟接口，一端位于 Pod，另一端连接节点。地址管理组件 IPAM 分配可用 IP，插件配置路由。具体实现还可能使用其他接口或云平台网卡。运行时通过 ADD 请求接入，通过 DEL 清理接口和地址等资源。[CNI 接口规范](https://www.cni.dev/docs/spec/)

假设新副本已绑定节点却没有 Pod IP，应用日志也为空。执行 `k describe pod NAME` 看事件。若有 `FailedCreatePodSandBox`，继续读其后原文。只有消息指向网络插件、地址池等证据，才进入 CNI 排查。若出现 IP 分配失败，比较同节点其他新 Pod 能否获得地址、地址池余量和旧沙箱释放情况。已有 Pod 继续工作不代表还能创建新 Pod。

创建成功后仍需验证网络。沙箱接入、本机服务转发、跨节点路由和策略执行可能分属不同组件。记录节点、Pod 网段、插件名与配置版本，先比较健康节点再处理异常节点。地址不足时简单重建应用会制造更多失败请求，应先定位泄漏、分配上限或网段容量。

<a id="topic-7"></a>

### 7. Calico / Cilium

两者都能提供 Pod 网络和策略能力。选择前先问底层网络能否识别 Pod 网段，谁转发 Service，谁记录拒绝流量。用 `k get daemonsets -A` 与 `k get pods -A -o wide` 找代理和控制器，再查实际配置。一个默认 kind 集群可能两者都没有，不要凭产品名称假定功能已启用。

- **Calico** 可通过路由传播让节点知道目标 Pod 网段的下一跳。采用 BGP 时需检查对等连接和实际路由。底层不认识 Pod 网段时，可按环境选择 IP-in-IP 或 VXLAN 封装，把原始包放在以节点地址为目标的外层包里。也可仅跨子网封装。[Calico 路由和封装](https://docs.tigera.io/calico/latest/networking/configuring/vxlan-ipip)
- **Cilium** 可使用 Linux 内核的 eBPF 程序执行转发和策略，路由既可走原生路径也可封装。替代 kube-proxy 需要明确配置。若启用 Hubble，可按源、目标和允许或丢弃的判定查流量，再对照策略。[Cilium 路由方式](https://docs.cilium.io/en/stable/network/concepts/routing/)

在独立测试网络中固定节点、报文大小、并发和策略条数，比较跨节点延迟、CPU、策略生效时间和排障可见性。迁移前演练节点替换、旧规则清理、连接中断与回退，避免直接在已有集群叠装第二套默认网络。

<a id="topic-8"></a>

### 8. NetworkPolicy

假设只允许标有 `access=allow` 的客户端访问预测服务。策略首先用自身的 `spec.podSelector` 选出“要保护谁”，再用 ingress 的 from 指定“谁可以来”，用 ports 指定“允许到哪个端口”。本章例子保护 `app=lab-api`，目标进程监听 TCP 8000。`podSelector: {}` 在策略所属命名空间中匹配全部 Pod。

入站和出站独立计算。没有相应隔离策略时，该方向默认允许。一旦某方向被策略选中，就按照该方向全部适用策略允许的**并集**判断。连接要同时满足源的出站条件与目标的入站条件，允许连接的应答流量可返回。若客户端出站也默认拒绝，别忘记放行实际 DNS 路径。

| 同一个 from 列表里如何写 | 允许哪些客户端 |
| --- | --- |
| 一个列表项中同时包含 namespaceSelector 和 podSelector | 满足命名空间条件并且标签匹配的 Pod |
| 分成两个列表项，一个选命名空间，另一个只选 Pod | 前者选中空间中的所有 Pod，以及策略所在空间里标签匹配的 Pod |

集群能保存策略对象还需有执行策略的实现。先验证两组客户端都能通，再应用策略、等待收敛、分别新建连接。一个允许、一个拒绝，给后者补标签后恢复，才能证明隔离条件符合预期。共享环境也要限制谁能给自己修改标签。

<a id="topic-9"></a>

### 9. Pod 跨节点通信原理

假设 A 节点上 Pod 的地址是 `10.244.1.7`，B 节点目标是 `10.244.2.9`。先直接访问目标 Pod IP 排除 DNS 和 Service 的影响。常见路径如下。

~~~text
源 Pod → 源节点接口与策略 → 查找目标网段
     → 直接按路由转发，或封装后按节点地址转发
     → 目标节点接收并按需解封装 → 目标 Pod → 应答沿可用回程路径返回
~~~

先固定同一个客户端，选一份同节点副本和一份跨节点副本，使用相同版本和端口。用 `k get pods -o wide` 记录真实放置。若两个副本在同一节点，只能验证同节点路径。再交换源和目的，区分单方向、单节点和全局错误。只有跨节点失败时查底层路由、隧道协议是否被允许、策略和回程路径。

MTU 表示接口能传送的最大网络层报文大小。假定底层 MTU 为 1500、外层 IPv4 VXLAN 相关开销为 50 字节，内部可用 MTU 约为 1450。多层隧道还需继续扣减。若小请求正常、大响应或 TLS 握手偶发卡住，检查重传、丢包、路径 MTU 探测与应用超时。大文件通常会分段发送，仅凭“大文件慢”无法确定 MTU。调整前记录旧配置，在隔离节点复测双向大流量。

## 分层自测

1. **入门。** 输入 `http://batch-demo/predict?batch=5` 时为何客户端写不写 8000 都不一样？HTTP 默认连 80，Service 才把 80 映射到 8000。直接连 Service 的 8000 需要它另行暴露该端口。
2. **排障。** 直连 Pod 正常、ClusterIP 正常、短名失败。用同一客户端核对完整域名、搜索域、命名空间、DNS 出站和解析错误。下一步优先查解析链路。
3. **设计。** 从两个副本扩到四个后新副本依然空闲。先验证端点是否就绪，再比较新建连接、已有连接、每个连接的请求量和 token 量。若流量复用少数长连接，评估连接轮换或按请求调度，同时测量流式中断。

<a id="practice"></a>

## 实践与自测

沿用 04，在实验上下文执行。

```bash
k() { kubectl --context kind-infra-lab -n default "$@"; }
k expose deployment lab-api --port=80 --target-port=8000
k get endpointslice -l kubernetes.io/service-name=lab-api -o wide
k run lab-client --image=lab-api:v1 --restart=Never --rm -i --command -- python -c "import urllib.request; print(urllib.request.urlopen('http://lab-api/health').read())"
```

预期返回 ready。若无端点，先对照 Service selector 与 Pod labels。用 port-forward 只能验证转发到选定后端的路径，不能代替集群内 DNS 与 Service 测试。

### 比较 DNS、Service 和后端

~~~bash
k() { kubectl --context kind-infra-lab -n default "$@"; }
k get svc lab-api -o wide
k get endpointslice -l kubernetes.io/service-name=lab-api -o yaml
k get pod -l app=lab-api -o wide
~~~

从实验客户端按顺序请求 `http://POD_IP:8000/health`、`http://CLUSTER_IP/health` 和 `http://lab-api/health`。用 Python 的 socket.getaddrinfo 检查服务名。记录三个请求的结果，保持客户端与后端命名空间一致。

| 最后成功的路径 | 优先检查 |
| --- | --- |
| Pod IP 正常，ClusterIP 失败 | Service 端口、EndpointSlice、数据面 |
| ClusterIP 正常，服务名失败 | CoreDNS、搜索域、DNS 出站 |
| 同节点正常，跨节点失败 | CNI、节点选路、底层网络和 MTU |
| 集群内正常，外部失败 | 入口控制器、监听器、Host、证书 |

- [ ] 使用两项独立证据定位一次错误 targetPort，修复后分别验证三条路径。
- [ ] 在支持 NetworkPolicy 的实验集群记录允许、阻断、重新允许的结果。

## 实战 · 固定请求超时并验证网络边界

前提是 04 已部署 lab-api，03 已把 `lab-api:v1` 加载到各节点。如果 default 名字空间已存在 lab-api Service，先读其当前配置。使用 Python 标准库发起请求，避免 CN 环境额外拉取工具镜像。

~~~bash
k() { kubectl --context kind-infra-lab -n default "$@"; }
k get svc lab-api -o wide
k get endpointslice -l kubernetes.io/service-name=lab-api -o yaml
k run net-debug --labels=access=allow --image=lab-api:v1 --restart=Never --command -- python -c 'import time; time.sleep(900)'
k wait --for=condition=Ready pod/net-debug --timeout=60s
k exec net-debug -- python -c "import socket; print(socket.getaddrinfo('lab-api', 80))"
k exec net-debug -- python -c "import urllib.request; print(urllib.request.urlopen('http://lab-api/health', timeout=3).read())"
~~~

记录三条路径的基线。以下假设 IPv4，先用 `k get pod -l app=lab-api -o wide` 确认发布完成、候选 Pod 已就绪。选择一个实际副本，分别从 net-debug 连接它的 8000 端口、Service 的 80 端口和域名。每一行都应得到 ready。

~~~bash
pod_ip=$(k get pods -l app=lab-api -o jsonpath='{.items[0].status.podIP}')
svc_ip=$(k get svc lab-api -o jsonpath='{.spec.clusterIP}')
for address in "$pod_ip:8000" "$svc_ip:80" "lab-api:80"; do
  printf '%s\n' "$address"
  k exec net-debug -- python -c "from urllib.request import urlopen; print(urlopen('http://$address/health', timeout=3).read())"
done
~~~

故障注入优先在新建的 Service 上操作，保留正常入口作对照。

~~~bash
k expose deployment lab-api --name=lab-api-wrong --port=80 --target-port=8001
k get endpointslice -l kubernetes.io/service-name=lab-api-wrong -o yaml
k exec net-debug -- python -c "import socket; print(socket.getaddrinfo('lab-api-wrong', 80))"
k exec net-debug -- python -c "import urllib.request; print(urllib.request.urlopen('http://lab-api-wrong/health', timeout=3).read())"
k patch service lab-api-wrong --type=json -p='[{"op":"replace","path":"/spec/ports/0/targetPort","value":8000}]'
k get endpointslice -l kubernetes.io/service-name=lab-api-wrong -o yaml
k exec net-debug -- python -c "import urllib.request; print(urllib.request.urlopen('http://lab-api-wrong/health', timeout=3).read())"
k delete svc lab-api-wrong
~~~

预期异常请求拒绝或超时，DNS 能返回 Service 地址，EndpointSlice 指到 8001。逐行运行，补丁后等待分片变成 8000，再用相同名称重新连接，应恢复 ready。原先的 lab-api 应持续正常。若暂不做网络策略实验，执行 `k delete pod net-debug` 清理客户端。

### 在已支持策略的测试集群验证隔离

确认测试集群的 CNI 支持 NetworkPolicy。若当前 kind 不支持或未启用策略实施，使用已配置合适插件的专用测试集群，并把 kubectl 的目标 context 换成该集群；需同时部署同名实验 API、Service 和镜像。以下策略可保存为 `allow-api.yaml`。

~~~yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-lab-api-from-labeled-client
spec:
  podSelector:
    matchLabels:
      app: lab-api
  policyTypes:
    - Ingress
  ingress:
    - from:
        - podSelector:
            matchLabels:
              access: allow
      ports:
        - protocol: TCP
          port: 8000
~~~

在有策略能力的独立环境确认 `default` 只用于你的实验，`k` 已指向正确的实验集群和该空间，`net-debug` 仍在运行并带 `access=allow`。若已超过 900 秒或更换了集群，在当前环境重新准备上面的客户端与服务。先执行 `k get networkpolicy` 核对现有策略，避免其他允许规则改变结果。然后创建一个不带该标签的对照客户端。

~~~bash
k run net-other --image=lab-api:v1 --restart=Never --command -- python -c 'import time; time.sleep(900)'
k wait --for=condition=Ready pod/net-other --timeout=60s
check_api_from() {
  k exec "$1" -- python -c "from urllib.request import urlopen; print(urlopen('http://lab-api/health',timeout=3).read())"
}
check_api_from net-debug
check_api_from net-other
k apply -f allow-api.yaml
k describe networkpolicy allow-lab-api-from-labeled-client
~~~

先确认两组基线都返回 ready。等待策略收敛后逐行运行，第二个请求应失败。给实验客户端添加匹配标签后再建新连接，应恢复 ready。若仍然都能连接，先确认插件确实实施策略、目标和源标签匹配，且没有其他策略放行。若两组都失败，先查基线、客户端是否已退出以及 DNS 路径。

~~~bash
check_api_from net-debug
check_api_from net-other
k label pod net-other access=allow
check_api_from net-other
k delete -f allow-api.yaml
k delete pod net-debug net-other
~~~

记录结果后保留原有 lab-api 给后续章节。

## 面试与生产证据

| 场景 | 取证与方案 |
| --- | --- |
| 模型端平均延迟稳定，只有一个可用区出现尖峰 | 按 zone 拆分客户端与后端，记录入口连接时间、跨区 RTT、重传、跨区流量成本和负载，找出慢路径 |
| 扩容后新副本 Ready，流量仍集中老副本 | 分别查新端点收敛、长连接复用与 LB 策略。观察单 Pod 活跃请求、connection age 和 tokens/s，比较 connection draining 或网关请求调度 |
| 添加默认拒绝后 GPU 任务启动超时 | 对照 DNS、API、仓库与对象存储路径。拉取镜像由节点运行时完成，任务获取权重由 Pod 内进程执行，应从实际主体和方向检查 |
| 入口返回 503，服务内调用正常 | 核对 Host/SNI、路径重写、 Gateway/Ingress 接纳状态、后端端口与 TLS 协议，记录 503 是哪一层生成 |

- [ ] 能从同一客户端分别测 Pod IP、ClusterIP、DNS 名和外部入口。
- [ ] 能用故障与修复证据说明 targetPort 和监听端口的关联。
- [ ] 能解释跨节点测试的实际源、目的节点和报文方向。

<a id="review"></a>

## 资深实战 · 定位 DNS、无可用端点与应用响应超时

用同一个探测脚本为每个请求记录 DNS、TCP 与首字节阶段。再制造两种都表现为客户端失败的情况，区分无后端与处理过慢。前提是 03 的 kind 可用，且已把 02 的 `lab-pid1:v1` 加入节点。只操作专用实验命名空间。脚本走 IPv4 明文 HTTP，并使用新连接。

保存为 `net_probe.py`。

~~~python
from argparse import ArgumentParser
from socket import AF_INET, SOCK_STREAM, getaddrinfo, socket
from time import perf_counter


parser = ArgumentParser()
parser.add_argument("host")
parser.add_argument("port", type=int)
parser.add_argument("path")
parser.add_argument("--timeout", type=float, default=2.0)
args = parser.parse_args()
phase = "dns"
started = perf_counter()
try:
    address = getaddrinfo(args.host, args.port, AF_INET, SOCK_STREAM)[0][4]
    resolved = perf_counter()
    print(f"dns_ms={(resolved - started)*1000:.1f} address={address[0]}", flush=True)
    phase = "tcp"
    with socket(AF_INET, SOCK_STREAM) as connection:
        connection.settimeout(args.timeout)
        connection.connect(address)
        connected = perf_counter()
        print(f"tcp_ms={(connected - resolved)*1000:.1f}", flush=True)
        phase = "send"
        request = f"GET {args.path} HTTP/1.1\r\nHost: {args.host}\r\nConnection: close\r\n\r\n"
        connection.sendall(request.encode("ascii"))
        sent = perf_counter()
        phase = "first_byte"
        first_byte = connection.recv(1)
        if not first_byte:
            raise OSError("EOF before HTTP response")
        print(f"ttfb_after_send_ms={(perf_counter() - sent)*1000:.1f}", flush=True)
        phase = "http_status"
        with connection.makefile("rb") as stream:
            status = first_byte + stream.readline(1024)
        print(status.decode("ascii", errors="replace").strip())
except OSError as error:
    print(f"failure_phase={phase} detail={error}", flush=True)
    raise SystemExit(1)
~~~

`--timeout` 约束 socket 后续操作，DNS 超时受客户端 resolver 影响。需限制总耗时时可在 Bash 外层用 `timeout 12s` 包裹一次完整探测。这里的 TTFB 从本次发送结束算起，跨 TLS、网关和流式 token 的场景还需记录握手与解析口径。

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-net05
kn() { k -n infra-net05 "$@"; }
kn create deployment timed-api --image=lab-pid1:v1 --replicas=2
kn rollout status deployment/timed-api --timeout=90s
kn expose deployment timed-api --port=80 --target-port=8000
kn run timed-client --image=lab-pid1:v1 --image-pull-policy=Never \
  --restart=Never --command -- python -c 'import time; time.sleep(900)'
kn wait --for=condition=Ready pod/timed-client --timeout=60s
kn exec -i timed-client -- python - timed-api 80 /health < net_probe.py
kn exec -i timed-client -- python - timed-api 80 /work --timeout 2 < net_probe.py
kn exec -i timed-client -- python - timed-api 80 /work --timeout 8 < net_probe.py
~~~

预期 /health 返回 200，/work 用 2 秒上限在首字节阶段失败，将上限设为 8 秒得到 200。应用容器可能已处理了超时客户端所发的请求；可比对 Pod 日志与客户端错误后再设计重试。

~~~bash
kn get svc timed-api -o yaml
kn patch svc timed-api --type=merge -p '{"spec":{"selector":{"app":"no-such-backend"}}}'
kn get endpointslice -l kubernetes.io/service-name=timed-api -o yaml
kn exec -i timed-client -- python - timed-api 80 /health < net_probe.py
pod_ip=$(kn get pod -l app=timed-api -o jsonpath='{.items[0].status.podIP}')
kn exec -i timed-client -- python - "$pod_ip" 8000 /health < net_probe.py
kn patch svc timed-api --type=merge -p '{"spec":{"selector":{"app":"timed-api"}}}'
kn exec -i timed-client -- python - timed-api 80 /health < net_probe.py
~~~

策略和 data plane 模式不同，Service 无端点时连接错误可以是拒绝、超时或断开。以 selector、EndpointSlice 和 Pod IP 对照为准。修复后等端点与数据面更新，并连续做多个新连接验证。另用 `no-such-service` 当主机名验证 resolver 错误，再从同一客户端和其他节点交叉排查。留存每个阶段耗时后删除实验命名空间。

| 生产决策 | 要先证实的条件 |
| --- | --- |
| 拉长网关超时 | 后端确实持续工作，排队与请求耗时可控，并有明确的 idempotency 及取消策略 |
| 修正流量规则或回退发布 | 错误在版本或入口切换时出现，路由对象、后端端点和业务端到端都能证明修复 |
| 限制并发或回退模型版本 | 应用响应阶段升高，入口与链路正常，已看到请求长度、负载和模型处理曲线变化 |

## 官方参考

- [EndpointSlice 控制器与端点状态](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)

- [Service](https://kubernetes.io/docs/concepts/services-networking/service/)
- [Pod 和 Service 的 DNS](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/)
- [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [Gateway API](https://gateway-api.sigs.k8s.io/)
