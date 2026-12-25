# 08 K8s 应用管理与权限

[学习计划](./AI_Infra_K8s_Plan.md) · [上一章](./07_K8s_Scheduling.md) · [下一章](./09_GPU_CUDA.md) · [零基础路线](./00_Start_Here.md) · [动手实验](#practice) · [资深实战](#review)

<details>
<summary>展开本章 8 个知识点</summary>

- [1. Namespace 多租户隔离](#topic-1)
- [2. RBAC 权限管理](#topic-2)
- [3. ServiceAccount](#topic-3)
- [4. Helm Chart 编写](#topic-4)
- [5. Kustomize](#topic-5)
- [6. Argo CD](#topic-6)
- [7. GitOps](#topic-7)
- [8. CI/CD 自动部署](#topic-8)

</details>

**先分开两个身份。** 你在终端运行 kubectl 时通常使用个人配置中的身份，平台程序运行在 Pod 内时通常使用服务账号。前者可以读日志并不能证明后者也能读。下面遇到 Role 就找它允许哪些操作，遇到 Binding 就找它把这些操作授予了谁，遇到 GitOps 就追踪目标配置保存在哪里、由哪个身份把它应用到集群。

**学习目标** 建立可验证的最小权限、环境差异管理和版本发布链路。

## 核心知识

**第 8 周从一个真实需求开始。** 让评测同学能在测试环境看任务进度和日志，同时限制他们修改部署、读取凭据或查看其他团队的数据。随后把第一课的同一份程序安全地从开发环境推广到预发布。前半部分解决“谁能做什么”，后半部分解决“哪份代码、哪份配置、怎样上线和撤回”。

| 阅读顺序 | 实验环境 | 先拿到什么结果 |
| --- | --- | --- |
| 第 1～3 节 | 03 的临时 kind 集群，Ubuntu Bash | 服务账号在本空间能读日志，跨空间或写操作被拒 |
| 第 5 节 | 只需本地 kubectl | 在 [starter](./starter/README.md) 目录执行 `kubectl kustomize .`，区分 Deployment 和 Service |
| 第 4、6～8 节 | Helm 与 Argo CD 可分开练 | 比较渲染差异，判断是否可发布，演练错误版本回退 |

正文中 `k` 为 `k() { kubectl --context kind-infra-lab "$@"; }`。`NS`、`NAME` 代表实际命名空间和资源名。先在纸上预判结果，再看下半章的完整实验。涉及权限只使用独立练习资源。

<a id="topic-1"></a>

### 1. Namespace 多租户隔离

租户指分享同一套平台的不同使用者，例如训练团队和推理团队。Namespace 让资源名在各自范围内唯一。开发和预发分别建 `team-dev`、`team-stage`，都可以有叫 `batch-demo` 的 Deployment。`k -n team-dev get deploy batch-demo` 只查询开发空间。两边同名的 Service 和 PVC 也分别存在，排错时少写一次 `-n` 就可能看到完全不同的对象。

先用 `k api-resources --namespaced=true` 和 `k api-resources --namespaced=false` 分辨资源范围。Pod、Service、Role 和 PVC 属于命名空间。Node、PV、StorageClass 和 ClusterRole 属于整个集群。给某空间加 CPU 配额限制的是团队总申请，底层机器和网络仍可能共享。

隔离方案要逐条验收。A 的账号只能查询 A 的任务，A 的客户端不能连接 B 的内部服务，A 的模型下载凭据不能读取 B 的对象，日志查询和监控面板也要检查用户所属团队。分别由 API 授权、网络策略、存储授权和平台接口负责。若团队运行不受信任的代码，或需独立升级和控制故障范围，再比较专用节点池、独立集群与共享方案的隔离强度、闲置成本和维护开销。

<a id="topic-2"></a>

### 2. RBAC 权限管理

RBAC 按角色授予权限。把一句需求拆成“什么身份，在什么范围，对哪类对象，执行什么动作”。Role 保存某空间内的规则，RoleBinding 把规则绑定给用户、组或服务账号。ClusterRole 能复用规则或描述集群资源。RoleBinding 引用 ClusterRole 时，授权仍限绑定所在空间内可授权的资源。ClusterRoleBinding 则在集群范围授予相应权限。

对照下方 reader.yaml 逐列阅读。核心 API 组用空字符串 `""`，Deployment 属于 `apps` 组。资源字段写 API 名称的复数形式。

| 需求 | resource / verb | 日志读取器的预期 |
| --- | --- | --- |
| 找到某个 Pod | pods / get | 允许 |
| 列出本空间 Pod | pods / list | 允许 |
| 持续订阅变化 | pods / watch | 未授予 |
| 读取容器日志 | pods/log / get | 允许，仅授予 pods 的 get 还不够 |
| 创建交互执行请求 | pods/exec / create | 未授予 |
| 删除 Deployment | deployments / delete | 未授予 |

[RBAC 规则按允许项叠加](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)。如果预期被拒的操作返回 yes，要同时查用户、组和服务账号在各层级获得的绑定。能创建 Pod 的身份还可能间接使用该空间内的服务账号与挂载资源，所以不能把任意创建工作负载视为普通只读权限。测试要同时记录主体、命名空间、资源、动作和结果。

<a id="topic-3"></a>

### 3. ServiceAccount

用户登录平台使用个人身份。运行在 Pod 内的程序如需访问 Kubernetes API，通常用命名空间里的 ServiceAccount（服务账号）。`system:serviceaccount:infra-s08:lab-log-reader` 依次表达账号种类、所属命名空间和名称。创建账号仅提供身份，实际能看哪些资源要看授权规则。Pod 通过 `spec.serviceAccountName` 选择账号，省略时通常使用本空间 default。

打开 [第一课清单](./starter/k8s.yaml) 找 `automountServiceAccountToken: false`。预测程序只需要接收 HTTP 请求并计算，没有访问 Kubernetes API 的业务需求，可以关闭自动注入凭据。这并不会让 `kubectl logs` 失效，操作者通过自己的身份向 API 请求日志。下方日志读取器实验也关闭自动挂载，使用模拟身份查询规则，因此不会依赖容器内的令牌。

真正的控制器需要凭据时，使用受限时长与目标受众的投射令牌，并确认客户端在令牌轮换后重新读取。令牌过期或受众错误优先看身份认证，已认证却被禁止访问再核对角色绑定。记录账号名和错误类型即可，无需打印令牌。若服务账号还映射到云平台身份，要独立验证对象存储和云资源权限。[服务账号令牌生命周期](https://kubernetes.io/docs/concepts/security/service-accounts/)

<a id="topic-4"></a>

### 4. Helm Chart 编写

若多个团队使用同一类模型服务，只是镜像、模型名、资源和副本数不同，复制多份 YAML 容易让探针修复遗漏某个团队。Helm 的 Chart 把通用清单组织为带参数的包。一次安装得到一个 release，后续升级会产生发布修订记录。Chart 包版本、应用镜像版本和 release 修订号各自独立。

对照下方 chart 目录。`Chart.yaml` 定义包名与版本，`values.yaml` 给出默认配置，`templates/` 下的文件读取这些值。以 release 名 deploy-lab 渲染，`{{ .Release.Name }}` 会变成 deploy-lab。`{{ .Values.replicas }}` 默认替换成整数 1，命令行使用 `--set replicas=2` 应得到 2。镜像和路径要保持字符串，模板可用 `quote`。用 [values.schema.json](https://helm.sh/docs/topics/charts/) 限定必填项、类型和数值范围，减少上线时才发现参数错误的情况。

先 lint 检查包，再 template 输出 YAML。重点对照选择器、Pod 标签、端口、资源和探针，随后在实验集群服务端试运行。升级后记录实际镜像摘要与请求结果。回退时查指定空间的历史修订号，确认对应的模型与数据库仍然兼容。不得把真实密钥明文放进 values 文件或公开的渲染产物。

<a id="topic-5"></a>

### 5. Kustomize

Kustomize 适合已有一套可读的 YAML，只需按环境改变少量字段的场景。base 保存公共资源，overlay 引用 base 并声明差异。比如开发用一个副本，预发用两个，镜像和健康检查应相同。调整公共探针只改 base；只调整预发容量就改预发 overlay。

打开 [第一课 kustomization.yaml](./starter/kustomization.yaml)，`resources` 只引用一个文件，但该文件中有两个对象。`kubectl kustomize .` 在本地把它们渲染为可审查清单。`kubectl apply -k .` 还会向当前目标集群写入，实际实验要加明确的 context 与命名空间。比较环境时观察最终 YAML，避免仅比较补丁就漏掉基础文件里的新变动。

下方晋级实验使用 `configMapGenerator`。数据从 v1 变为 v2，默认生成名称里的内容摘要随之改变。Kustomize 能更新它识别的 `configMapKeyRef.name`，因此 Pod 模板改变并触发新发布。若应用把名称写在自定义字符串里，则可能无法自动改写，需核对实际结果。普通 apply 不会自动清理旧摘要对象，清理前检查旧副本和回滚版本是否仍引用它们。[Kustomize 配置生成](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/)

<a id="topic-6"></a>

### 6. Argo CD

Argo CD 持续比较 Git 中声明的目标与集群实际对象。Application 说明“从哪个仓库、哪个分支或提交、哪个目录读取，部署到哪个集群和命名空间”。AppProject 再限制允许使用的来源、目标和资源类型。仓库服务负责生成清单，应用控制器比较和同步资源。执行同步前，先检查部署计划中是否包含意外删除或超出目标环境的资源。

| 观察结果 | 一个可能原因 | 下一步 |
| --- | --- | --- |
| OutOfSync，Healthy | Git 已发布新目标，集群还在跑健康旧版 | 核对提交、目录、diff 和审批状态 |
| Synced，Progressing | 新模板已写入，副本还在加载模型 | 查 Pod 事件、探针与冷启动预算 |
| Synced，Degraded | 实际配置与 Git 一致，但发布进入失败状态 | 查拉镜像、调度、错误路径与发布条件 |
| Synced，Healthy，用户仍报错 | 入口、依赖或业务语义未被健康检查覆盖 | 从客户端发送固定预测请求，查命中的版本 |

同步可以手动批准，也可自动执行。启用自动同步时，`selfHeal` 控制是否修复现场偏离，`prune` 控制是否自动删除从声明中移除的受管资源。分别用无状态实验对象验证两者。涉及 PVC 和共享资源时逐项审查删除范围与恢复计划。[Argo CD 自动同步行为](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/)

<a id="topic-7"></a>

### 7. GitOps

GitOps 用版本库维护部署意图，由控制器拉取并持续核对。一次可审查的模型发布可包含镜像摘要、模型清单版本、配置引用、目标环境和资源变化。提交审核能看见谁批准了哪些差异。控制器日志和集群事件回答何时实际写入，业务请求记录回答何时真正可用。

以错误探针为例。提交 A 使用 `/health`，提交 B 误改成 `/missing`。现场直接改回后，如果控制器会自动修复偏离，错误版本仍可能被重新应用。先按团队应急流程控制受影响环境的同步，再提交撤销 B 的变更，确认目标修订更新、旧版制品可取、实际路径恢复和错误率下降。记录临时操作的负责人和时间，最后恢复日常同步策略。

另一个典型冲突来自副本数。HPA 按负载从 2 调到 6，部署控制器又按 Git 固定成 2。先看 `metadata.managedFields`、Git 差异与扩缩记录，决定谁拥有这个字段。若交给 HPA，计划好移交顺序，避免移除字段的瞬间意外缩容。只对明确由其他控制器管理的字段设置精确差异规则，保留镜像和权限差异的检查。

<a id="topic-8"></a>

### 8. CI/CD 自动部署

CI 指持续集成，每次代码变化后自动运行检查并生成可追踪产物。CD 可指持续交付，即始终准备好可发布版本并保留人工批准，也可指持续部署，即验证通过后自动推广。对 AI 服务，还要记录模型和数据接口，防止镜像正确却加载了错误权重。

| 环节 | 用第一课做一次小型演练 | 放行条件 |
| --- | --- | --- |
| 代码测试 | 在 starter 运行 `python -B test_lab.py` | 合法、非法输入与未知路径都得到预期结果 |
| 构建制品 | 按第一课构建容器，记录代码提交与推送后的仓库摘要 | 测试与预发引用同一已批准制品 |
| 配置检查 | 渲染 YAML，检查镜像、选择器、资源、权限和探针 | 与审批范围一致，服务端校验通过 |
| 预发验收 | 等待新副本就绪，检查 `/health` 与 `/predict?batch=5` | 状态码 200 且预测为 11.0，错误输入仍返回 400 |
| 推广与回退 | 少量流量对照旧版，比较错误率和延迟 | 超过约定阈值暂停，恢复上一组兼容版本并复测 |

第一课用本地镜像标签与 Never 拉取策略，跨集群推广要改用目标节点可访问的仓库和已确认的摘要。CI 构建者只需要写制品，发布控制器按环境获得部署权限。测试阶段禁止将真实凭据输出到日志。让同一份验证脚本覆盖正常发布和回退，确保最终恢复的是用户可见行为。

## 分层自测

1. **入门。** 账号能列出 Pod 就一定能读日志吗？检查 `pods/log` 的 get。若还需跟踪对象变化，再看 watch。
2. **排障。** 预发更新了配置却没有新 Pod。查看渲染后的引用是否发生变化，配置是否通过环境变量读取，模板是否触发新 ReplicaSet，最后查进程实际加载的版本。
3. **设计。** 给两个团队各自发布模型的权限，如何控制风险？按命名空间与服务身份划分操作范围，分别限制仓库与部署目标，独立验证日志、网络和模型存储的跨租户拒绝。保留一个生产回退演练，核对审批人、制品来源与业务结果。

<a id="practice"></a>

## 实践与自测

首先查看自己在实验集群中的权限。把下列两条结果与后面模拟日志读取器时的结果对比，注意命令成功与授权结果 yes/no 的不同。

```bash
kubectl --context kind-infra-lab auth can-i get pods -n default
kubectl --context kind-infra-lab auth can-i delete deployments -n default
```

为只读用户写出预期权限表，验证读取 Pod 允许、删除 Deployment 拒绝。发布演练中修改镜像标签，再回退 Git 提交，检查实际运行的镜像摘要。

### 为日志读取器验证权限

先预测下方 reader.yaml 的结果。Role 只给 pods 的 get/list 与 pods/log 的 get。RoleBinding 指向 infra-s08 内创建的账号。它能否读取 default 的日志，能否删除本空间的 Deployment？完成下一节绑定后再查，避免把“角色还没创建”误判为策略正确。

### 发布检查表

| 环节 | 留存证据 |
| --- | --- |
| 配置生成 | Helm template 或 Kustomize 的渲染结果 |
| 准入 | 目标上下文与服务端 dry-run |
| 应用上线 | 同步状态、rollout、镜像摘要和 /health |
| 回退 | 回退提交、新的同步记录及访问结果 |

- [ ] 在两个测试环境渲染相同基础模板，用 diff 解释每处差异。
- [ ] 验证读日志与删除工作负载的授权结果。

## 实战 · 准入、发布与最小权限

### 准备命名空间与日志权限

在 03 的临时 `kind-infra-lab` 使用 Bash。装有 Helm 时继续后半段。如使用其他集群，显式修改所有上下文并确保为独立实验环境。先保存下列角色为 `reader.yaml`。

~~~yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: lab-log-reader
automountServiceAccountToken: false
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: lab-log-reader
rules:
  - apiGroups: [""]
    resources: ["pods"]
    verbs: ["get", "list"]
  - apiGroups: [""]
    resources: ["pods/log"]
    verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: lab-log-reader
subjects:
  - kind: ServiceAccount
    name: lab-log-reader
    namespace: infra-s08
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: lab-log-reader
~~~

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-s08
k -n infra-s08 apply -f reader.yaml
sa=system:serviceaccount:infra-s08:lab-log-reader
k auth can-i list pods -n infra-s08 --as="$sa"
k auth can-i get pods --subresource=log -n infra-s08 --as="$sa"
k auth can-i create pods --subresource=exec -n infra-s08 --as="$sa"
k auth can-i get secrets -n infra-s08 --as="$sa"
k auth can-i get pods --subresource=log -n default --as="$sa"
k auth can-i delete deployments -n infra-s08 --as="$sa"
~~~

预期依次为 yes、yes、no、no、no、no。测试账户需能模拟该服务账号。否则命令返回模拟权限错误，与角色对日志的授权判断不同。若只做权限实验，完成后执行 `k delete namespace infra-s08`。继续 Helm 实验则先保留该空间。

### 创建可渲染的最小 Chart

令 `chart/Chart.yaml`、`chart/values.yaml`、`chart/templates/deployment.yaml` 采用下面内容。镜像来自 02 已构建并由 03 加载的版本，使用 04 的探针路径。此处模板只供实验，真实服务需要按实际需求补 Service、资源和发布策略。

~~~yaml
# chart/Chart.yaml
apiVersion: v2
name: lab-api
version: 0.1.0
~~~

~~~yaml
# chart/values.yaml
replicas: 1
image: lab-api:v1
readinessPath: /health
~~~

~~~yaml
# chart/templates/deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}
spec:
  replicas: {{ .Values.replicas }}
  selector:
    matchLabels:
      app.kubernetes.io/instance: {{ .Release.Name }}
  template:
    metadata:
      labels:
        app.kubernetes.io/instance: {{ .Release.Name }}
    spec:
      automountServiceAccountToken: false
      containers:
        - name: api
          image: {{ .Values.image | quote }}
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: 8000
          readinessProbe:
            httpGet:
              path: {{ .Values.readinessPath | quote }}
              port: http
          resources:
            requests:
              cpu: 50m
              memory: 32Mi
~~~

~~~bash
helm lint ./chart
helm template deploy-lab ./chart -n infra-s08 > rendered.yaml
k -n infra-s08 apply --dry-run=server -f rendered.yaml
helm --kube-context kind-infra-lab upgrade --install deploy-lab ./chart \
  -n infra-s08 --wait --timeout 90s
k -n infra-s08 rollout status deployment/deploy-lab --timeout=90s
k -n infra-s08 get pod -l app.kubernetes.io/instance=deploy-lab -o wide
~~~

故意发布一个错误的就绪探针。下面按行执行，预计升级会超时。保留新 ReplicaSet 与旧副本的事件，检查历史后再回退。第一次在全新空间安装成功时，正常版本的修订号通常为 1。若历史不同，用实际已验证的修订号替换。[Helm 回退命令](https://helm.sh/docs/helm/helm_rollback/)

~~~bash
helm --kube-context kind-infra-lab upgrade deploy-lab ./chart -n infra-s08 \
  --set-string readinessPath=/missing --wait --timeout 60s
k -n infra-s08 get rs,pods
k -n infra-s08 get events --sort-by=.metadata.creationTimestamp
helm --kube-context kind-infra-lab history deploy-lab -n infra-s08
helm --kube-context kind-infra-lab rollback deploy-lab 1 -n infra-s08 --wait --timeout 90s
k -n infra-s08 rollout status deployment/deploy-lab --timeout=90s
k -n infra-s08 port-forward deployment/deploy-lab 18083:8000
~~~

在第二个终端执行 `curl -fsS http://127.0.0.1:18083/health` 验证 ready。在原窗口按 Ctrl+C 结束转发，再执行 `helm --kube-context kind-infra-lab uninstall deploy-lab -n infra-s08` 和 `k delete namespace infra-s08`。

### 比较 Kustomize 与 GitOps 流程

使用 04 的清单做 Kustomize base，开发和预发 overlay 各调整资源和副本，用 `kubectl kustomize PATH` 导出渲染结果，从输出确认每个覆盖点。Argo CD 环境还可把 base 与 overlay 提交到专用练习仓库。在安装好的测试 Argo CD 指定该仓库、文件路径、目标命名空间和允许的 AppProject。先手工同步，记录提交、diff、资源状态和健康请求，再演练错误探针提交及 Git 回滚。同步数据应包含目标提交、资源变化、健康时间和所用镜像 digest。独立测试 Helm 和 GitOps 时使用不同的 Deployment 名称，避免两个入口写同一对象。

测试 Argo CD 可以从以下 Application 开始。自行设置可访问的练习仓库、该仓库中的已存在分支及 overlay 路径。创建专用 AppProject，只允许该练习仓库和目标，然后创建目的命名空间。示例沿用同集群部署，执行前核对测试 Argo CD 使用的地址和名称空间。若复用后文的 staging 覆盖，先在专用仓库副本把其中的 namespace 改为 infra-staging，确保和 Application 目标一致，避免与手工实验管理同一组对象。

~~~yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: infra-lab-gitops
  namespace: argocd
spec:
  project: infra-lab
  source:
    repoURL: https://git.example.test/team/infra-lab.git
    targetRevision: main
    path: overlays/staging
  destination:
    server: https://kubernetes.default.svc
    namespace: infra-staging
~~~

手动同步后用 `kubectl -n argocd get application infra-lab-gitops -o yaml` 查 sync.revision、health 与 operationState。修改一次非敏感 Git 配置，核对渲染和集群 diff，再完成同步。故障后恢复 Git 提交，验收回到健康版本。若需要演练 prune 或 selfHeal，分别使用测试资源验证删除与漂移恢复，先确认作用对象。清理时根据 Application finalizer 和 Argo 删除策略决定关联测试资源的回收范围。

## 面试场景与验收

| 场景 | 预期回答 |
| --- | --- |
| 两团队共用 GPU 集群，需防止彼此查看日志 | 为租户定义命名空间、独立服务账号、日志授权、存储与网络边界。用实际主体测试同时验证允许访问本租户和拒绝跨租户 |
| Argo CD 显示 Synced，线上业务仍 503 | 读取 Healthy/Degraded、对应对象与事件，再从入口验证真实请求。记录部署和业务 SLO 的不同完成点 |
| 手动改副本后过几分钟又变回去 | 对照 Git、Argo、HPA 和字段管理者，确认副本控制权归属。若是应急扩容，评估控制器配置、提交修复和回滚 |
| 从开发切生产时相同 tag 实际镜像不同 | CI 保存 digest，发布选定同一 digest。对比渲染、Pod imageID 与注册表清单，重现旧版本。审计所有架构变体与版本引用 |

- [ ] 能读出身份、授权范围和子资源层级，并用测试证据确认跨租户隔离。
- [ ] 能从 Helm 或 GitOps 的版本记录定位一次坏发布，交付回滚与可用性证据。
- [ ] 能阐述凭据轮换、仓库访问、构建和部署间的权限与信任边界。

<a id="review"></a>

## 资深实战 · 验证环境晋级、字段冲突和变更回退

用 Kustomize 管理一份基础部署和两个环境覆盖，先在本地检查渲染，再在 03 临时 kind 验证服务端字段归属。使用已加载的 02 镜像 `lab-api:v1`。这是 Kubernetes Server-Side Apply 练习，Argo CD 的同步方式需按实际配置比较。目录放在独立实验路径。

~~~text
base/
  kustomization.yaml
  deploy.yaml
overlays/
  development/kustomization.yaml
  staging/kustomization.yaml
~~~

保存 `base/deploy.yaml`。

~~~yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: promotion-api
  annotations:
    infra.example.org/release-note: approved-v1
spec:
  replicas: 1
  selector:
    matchLabels:
      app: promotion-api
  template:
    metadata:
      labels:
        app: promotion-api
    spec:
      automountServiceAccountToken: false
      containers:
        - name: api
          image: lab-api:v1
          imagePullPolicy: Never
          env:
            - name: MODEL_VERSION
              valueFrom:
                configMapKeyRef:
                  name: model-settings
                  key: MODEL_VERSION
          readinessProbe:
            httpGet:
              path: /health
              port: 8000
~~~

保存 `base/kustomization.yaml`。

~~~yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [deploy.yaml]
configMapGenerator:
  - name: model-settings
    literals: [MODEL_VERSION=v1]
~~~

保存开发覆盖 `overlays/development/kustomization.yaml`。

~~~yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [../../base]
namespace: infra-dev08
~~~

保存预发布覆盖 `overlays/staging/kustomization.yaml`。

~~~yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [../../base]
namespace: infra-stage08
replicas:
  - name: promotion-api
    count: 2
~~~

分别用 `kubectl kustomize overlays/development` 和 `kubectl kustomize overlays/staging` 查看环境差异。两套渲染的镜像与模型版本应相同，副本和命名空间不同。ConfigMap 生成的名称带摘要，Deployment 对应的 configMapKeyRef 应使用同一个名称。正式环境使用已批准的仓库 digest 并核实 Pod imageID 和架构。

### 让现场修补与部署源冲突

~~~bash
k() { kubectl --context kind-infra-lab "$@"; }
k create namespace infra-stage08
kn() { k -n infra-stage08 "$@"; }
kn apply --server-side --field-manager=infra-gitops -k overlays/staging
kn rollout status deployment/promotion-api --timeout=90s
kn exec deploy/promotion-api -- printenv MODEL_VERSION

kn annotate deployment promotion-api infra.example.org/release-note=incident-note \
  --overwrite --field-manager=incident-hotfix
kn get deployment promotion-api -o yaml --show-managed-fields
kn apply --server-side --field-manager=infra-gitops --dry-run=server -k overlays/staging
~~~

服务端 dry-run 预期报告注解字段冲突。先读冲突描述和 managedFields 中该字段分别由谁写入，再判断是需要吸纳现场修补还是恢复批准状态。生产决策应有临时操作的负责人、变更记录与持久配置的后续改动。Pod 字段和标签先做 diff，再评估影响与验证。实验只改 Deployment 元数据注解，避免意外触发滚动。

用原现场操作的管理者移除实验注解，再由批准的配置重建字段。不要对真实集群出现的冲突逐字段照抄这个移除操作。

~~~bash
kn annotate deployment promotion-api infra.example.org/release-note- --field-manager=incident-hotfix
kn apply --server-side --field-manager=infra-gitops -k overlays/staging
kn get deployment promotion-api -o yaml --show-managed-fields
~~~

### 演练配置晋级与回退

把 base 的 ConfigMap 值改为 v2，重新渲染两环境。保存变更前后的渲染结果，并确认新摘要名称进入 Pod 模板。先在一个测试环境评估，再应用 staging 并验证 rollout。用 `kubectl exec ... -- printenv MODEL_VERSION` 记录实例当前配置，结合 /health 与业务样例确认。把文件恢复到 v1，再应用同一源，确认副本最终读取 v1。实践中让应用输出安全的模型标识，避免通过输出完整环境变量收集生产证据。

| 检查 | 应记录 |
| --- | --- |
| 晋级候选 | Git 提交、镜像摘要、模型版本、变更环境与允许的差异 |
| 漂移处置 | 现场修改者、字段、变更理由、如何恢复所有权与业务状态 |
| 回退 | 配置源内容、旧制品能否拉取、模型/数据兼容、回退后请求与延迟 |
| 垃圾回收 | 生成内容是否仍被现存 ReplicaSet 或受支持的旧版本引用 |

普通 `apply -k` 不会自动清理由于新摘要产生的旧 ConfigMap。启用 GitOps prune 前先审查预期删除范围和历史版本回退策略。HPA 等控制器拥有的字段要按实际责任模型处理，不要将整个对象加入 diff 忽略。结束后删除 `infra-stage08` 专用命名空间，保留脱敏后的渲染 diff、冲突和回退记录。

## 官方参考

- [Server-Side Apply 与字段归属管理](https://kubernetes.io/docs/reference/using-api/server-side-apply/)
- [Kustomize 管理与渲染对象](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/)
- [Argo CD 的差异与忽略规则](https://argo-cd.readthedocs.io/en/stable/user-guide/diffing/)

- [RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)
- [ServiceAccount](https://kubernetes.io/docs/concepts/security/service-accounts/)
- [Helm Chart](https://helm.sh/docs/topics/charts/)
- [Argo CD 概念](https://argo-cd.readthedocs.io/en/stable/core_concepts/)
