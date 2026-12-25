# 01 Linux 基础

[返回 AI Infra 学习计划](./AI_Infra_K8s_Plan.md) · [下一章 Docker 与容器技术](./02_Docker.md) · [零基础路线](./00_Start_Here.md) · 适用环境为 Ubuntu / WSL2，示例使用 Bash · [动手实验](#topic-9) · [资深岗位实战](#review)

<details>
<summary>展开本章 9 个知识点</summary>

- [1. Linux 常用命令与 Shell 脚本](#topic-1)
- [2. 用户、权限与文件系统](#topic-2)
- [3. 进程管理与 systemd](#topic-3)
- [4. CPU、内存、磁盘资源管理](#topic-4)
- [5. Linux Namespace 隔离机制](#topic-5)
- [6. Cgroups 资源限制机制](#topic-6)
- [7. Linux 网络与路由](#topic-7)
- [8. DNS、TCP/IP、HTTP、负载均衡](#topic-8)
- [9. 系统性能分析与故障排查](#topic-9)

</details>

**先认出命令和输出。** 本章出现的 `bash` 表示用 Ubuntu 终端解释这段命令。`$HOME` 是你的 Linux 主目录，`/` 是目录树的根。UID 是用户编号，PID 是运行中的进程编号。一个用户可以启动多个进程，所以同一 UID 下可以有很多 PID。看日志前，先记下自己在哪个终端、哪台机器、哪个目录。

## 开始之前 · 一次预测请求要用到哪些 Linux 能力

先做 [00 的本机预测实验](./starter/README.md)。接下来在 Ubuntu 里运行同一个程序。Linux 内核负责安排程序使用 CPU，分配内存，通过文件系统读写数据，并将网络请求交给对应的程序。终端是输入命令的窗口，Bash 是解释命令的程序。切换终端不会自动切换另一边的目录或变量。

```text
curl 客户端 → 连接监听端口 → Python 进程 → 计算预测 → 返回 JSON
                                  ├─ 读取模型文件时涉及用户和挂载
                                  ├─ 调度线程时涉及 CPU 和控制组
                                  └─ 将日志写到终端或文件
```

第一遍先学 1、2、3、7、8，再做 9 的实验。第二遍用 4～6 解释同一个服务进入容器后为什么会变慢。最后做节流对照实验。当前示例默认使用 Bash。00 的模型监听 18090，本章第 9 节另起的静态服务监听 8000，做记录时写上终端和端口。

**学习目标**：当模型 API 无法访问或响应变慢时，能找到对应进程，检查权限、资源限制和网络路径，并用观测结果解释原因。

先在 WSL2 的 Linux 主目录中练习。遇到工具缺失时，用 `command -v 工具名` 检查。以下命令观察的是当前 Linux 环境，Windows 宿主机、WSL2、kind 节点和 Pod 的视角可能不同。

<a id="topic-1"></a>

## 1. Linux 常用命令与 Shell 脚本

### 从一行命令读到一段脚本

把 `ls -lah /tmp` 分成三段。`ls` 是程序名，`-lah` 组合了长格式、包含隐藏文件和易读的容量单位，`/tmp` 是要查看的目录。以 `/` 开头的是绝对路径，相对路径从 `pwd` 显示的位置出发。`.` 是当前目录，`..` 是上一层，`~` 在命令开头等位置可展开为个人主目录。路径有空格时加引号。输入命令时不要复制示例中的终端提示符。

**第一份日志。** 以下命令在系统生成的独立临时目录中练习。逐行执行，先看原始内容，再过滤，最后计数。

```bash
study_dir=$(mktemp -d) && cd "$study_dir"
pwd
printf '%s\n' '200 /health' '400 /predict' '200 /predict' > app.log
cat app.log
grep '/predict' app.log
awk '$1 == 200 {print $2}' app.log
grep -c '^400 ' app.log
echo "$?"
```

`$(...)` 把命令的输出保存为变量，`&&` 表示前一个命令成功才继续。`grep` 选中含 predict 的两行，`awk` 用空白分列，打印状态码为 200 的两条路径。`grep -c` 的 1 表示匹配一行，紧随其后的 0 表示命令成功。将 400 换成 503，计数变成 0，退出码变成 1。监控脚本要能区分“没找到错误”和“文件打不开”。`$?` 会被下一条命令改写。

### 读懂下方健康检查

`$1` 是调用脚本传来的第一个参数，`:-` 在参数缺失或为空时使用默认值。循环最多发三次请求，`curl` 用 `-o` 丢弃响应正文、`-w` 打印状态码。`[[ ... ]]` 的 `2??` 匹配以 2 开头的三个字符。收到 404 时 curl 本身仍可能正常退出，所以脚本还会核对 HTTP 状态。把下面脚本复制到文本编辑器中，保存为当前目录的 check.sh，选用 Linux 的 LF 换行。用 `bash -n check.sh` 可先检查语法。

| 任务 | 命令示例 | 读懂结果 |
| --- | --- | --- |
| 确认环境 | `pwd`、`ls -lah`、`uname -a` | 当前路径、隐藏文件、内核 |
| 找文件 | `find . -type f -name '*.yaml'` | 单引号让 find 处理通配符 |
| 读日志 | `less app.log`、`tail -F app.log` | 分页查看、跟踪日志轮转 |
| 筛选统计 | `grep -i error app.log`、`awk '{print $1}' app.log` | 按内容选行、按字段取值 |
| 检查命令 | `type curl`、`man ps`、`echo "$?"` | 命令来源、帮助、上一条命令退出码 |

文件描述符 0、1、2 依次代表标准输入、标准输出、标准错误。管道 `|` 默认只传递标准输出。`>` 覆盖文件，`>>` 追加，`命令 >>app.log 2>&1` 将两种输出追加到同一日志。变量展开通常加双引号，避免空格把路径拆成多个参数。

**练习**：把下面保存为 `check.sh`，用 `bash check.sh http://127.0.0.1:8000/` 运行。第 9 节提供本地服务。

```bash
#!/usr/bin/env bash
set -u
url=${1:-http://127.0.0.1:8000/}
for attempt in 1 2 3; do
  if code=$(curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "$url") &&
     [[ "$code" == 2?? ]]; then
    printf 'OK HTTP %s\n' "$code"
    exit 0
  fi
  printf 'attempt=%s HTTP=%s\n' "$attempt" "$code" >&2
  if (( attempt < 3 )); then sleep 1; fi
done
exit 1
```

脚本只把 2xx 视为成功。退出码 0 表示成功，1 表示三次尝试均失败。curl 显示 000 时没有收到有效 HTTP 状态码，先看标准错误。

<a id="topic-2"></a>

## 2. 用户、权限与文件系统

### 程序到底以谁的身份读文件

同一台机器上，你在终端启动的程序通常继承你的用户身份，后台服务可能使用专用用户。内核判断权限时看进程的身份、路径和文件的权限信息。在常见的本地文件系统中，目录保存名称与 inode 的关联，inode 保存文件类型、属主和权限等元数据。文件名可以改变，已打开的文件描述符仍能指向原文件。

以普通用户读取 `/srv/models/v1.bin` 为例，先检查能否穿过 `/`、`srv` 和 `models`，再检查文件读取权限。忽略扩展 ACL 等机制时，匹配属主就使用属主位，否则看是否匹配文件组，再看其他人权限。假设进程 UID 为 1001、附加组有 2000，文件属主 3000、属组 2000、模式 640，进程可以通过组权限读文件。若 models 的权限为 700 且属主是 3000，仍然无法打开它。

**动手判断。** 对下文临时文件执行 `ls -li "$lab/model.txt"` 看 inode 号，用 `findmnt -T "$lab/model.txt"` 看实际文件系统。WSL 中 Windows 盘和 Linux 主目录可能采用不同的权限映射，优先在 Linux 临时目录复现。处理生产权限问题时，先确认服务实际需要只读权重还是写入缓存，再决定授权给哪个组，分开只读模型目录和可写缓存目录。

- 用 `id` 查看 UID、主组和附加组。用 `ls -ln` 对照文件的数字 UID/GID，尤其适合排查容器挂载目录。
- 权限分为属主、属组、其他人三组。读、写、执行分别计 4、2、1。`640` 表示属主可读写、属组可读、其他人无权限。
- 对目录，r 允许列出名称，x 允许穿过目录，w 配合 x 允许创建或删除目录项。读取模型文件需要沿途目录都有搜索权限。
- `/etc` 存配置，`/var/log` 存日志，`/proc` 暴露进程和内核信息，`/sys` 暴露设备与内核接口。`findmnt -T .` 查看当前路径所属挂载点和挂载选项。

```bash
lab=$(mktemp -d)
printf 'demo\n' > "$lab/model.txt"
chmod 640 "$lab/model.txt"
stat -c '%A %a %u:%g %n' "$lab/model.txt"
namei -l "$lab/model.txt"
```

预期权限为 `-rw-r-----`。即使文件允许组读，私有临时目录也可能阻止同组用户进入。Pod 出现 Permission denied 时，依次核对运行身份、父目录、文件权限和只读挂载，避免直接放开全部权限。

<a id="topic-3"></a>

## 3. 进程管理与 systemd

### 从运行的 Python 找到它的管理者

程序文件保存在磁盘，进程是它的一次运行。用两个不同端口启动同一个 server.py 会得到两个独立 PID。一个进程内可以有多个线程并发处理请求。多个线程共用模型参数，也需要协调对同一份可变数据的写入。进程退出时，内存里的缓存随之消失。

在 00 的服务运行期间，用 `ss -lntp 'sport = :18090'` 找到 `pid=` 后面的数字。假设为 4321，用 `ps -p 4321 -o pid,ppid,user,nlwp,etime,cmd` 查看父进程、用户、线程数、已运行时长和启动参数。PID 会被复用，每次都核对命令行与启动时间。下面的 sleep 实验中，`&` 把任务放到后台，`$!` 取刚启动的后台进程编号，`wait` 取回结束状态。被 TERM 终止后 Bash 中常见退出状态为 143，可在 wait 后立刻执行 `echo "$?"`。

### 为什么终端能启动，交给 systemd 却失败

systemd 可以按服务单元启动进程、记录退出原因并根据策略重试。假设 Interactive Shell 位于 `/home/student/demo`，代码用相对路径打开 model.bin。服务单元改为 `User=predict` 并把工作目录设为 `/srv/app` 后，程序查找的是另一条路径。先看 `systemctl cat 服务名` 中的配置，再查最近一次退出日志。路径正确后还需确认用户权限和环境变量。`Restart=on-failure` 会让一部分失败自动重试，配置错误也可能反复触发启动，直到触发频率限制。[systemd 服务与重启条件](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)

PID 标识进程，PPID 指向父进程。线程共享进程地址空间。常见状态有 R（运行或等待 CPU）、S（可中断睡眠）、D（不可中断等待，常见于 I/O）、Z（已退出，等待父进程回收）。

```bash
ps -p 1 -o pid,comm,args
ps -eo pid,ppid,user,stat,%cpu,rss,comm --sort=-rss | head
sleep 120 &
demo_pid=$!
ps -p "$demo_pid" -o pid,ppid,stat,etime,cmd
kill -TERM "$demo_pid"
wait "$demo_pid"
```

只向刚启动的练习进程发送信号。TERM 允许程序清理资源，KILL 无法被捕获。理解这个区别有助于排查 Pod 终止时请求中断的问题。

若 PID 1 为 systemd，可执行以下只读检查。服务名换成实际存在的单元。

```bash
systemctl list-units --type=service --state=running
systemctl --failed
systemctl status systemd-journald --no-pager
journalctl -u systemd-journald -b -n 30 --no-pager
```

`start` 控制本次启动，`enable` 配置后续自动启动。读 unit 文件时重点看 User、ExecStart、WorkingDirectory 和 Restart。若 WSL2 的 PID 1 不是 systemd，先用 ps 和应用日志完成练习。

<a id="topic-4"></a>

## 4. CPU、内存、磁盘资源管理

### 怎样把“电脑很卡”改写成可以验证的猜测

CPU 执行指令，内存保存正在使用的数据，磁盘持久保存文件。推理服务启动时可能先读权重，分配内存，再由 CPU 解码和初始化。每个阶段的瓶颈可能不同。先记录时间段和请求量，再看这段时间内哪种资源持续有工作排队。

- **CPU。** 假设可用 4 个逻辑 CPU，连续几次看到 `vmstat` 的 r 在 10 左右、id 接近 0，先查运行队列中有哪些线程。若 r 很小、b 却升高，进一步看 I/O。一个多线程程序在常见 top 计数方式下可超过 100%。
- **内存。** 8 GiB 内存只剩 200 MiB 完全空闲，但 available 仍有 3 GiB，说明系统估计能回收一部分缓存。比较工作集增长、换入换出和进程上限。一次模型启动期间短暂上涨与每轮请求后都不释放，需要不同的排查方法。
- **磁盘。** 100 万个小样本可能先用尽 inode，`df -h` 仍有容量。若 `df` 用量很大而 `du` 找不到相应文件，还应考虑被删除但仍由进程持有的日志。装有 lsof 时可用 `lsof +L1` 查可见的这类文件，先确认所属服务和日志轮转机制。

**算一遍。** 读取 6 GiB 权重，顺序读有效带宽 1.5 GiB/s，单纯读取的理想耗时约 4 秒。若实测启动用 28 秒，分别计时下载、读盘、解压和初始化，不能直接把多出的 24 秒归给磁盘。

| 资源 | 观察命令 | 如何判断 |
| --- | --- | --- |
| CPU | `nproc`、`uptime`、`vmstat 1 5` | 负载均值覆盖 1、5、15 分钟，包含可运行任务和不可中断等待任务。结合运行队列 r、阻塞任务 b 和空闲比例 id 判断 |
| 内存 | `free -h`、`vmstat 1 5` | 先看 available，再观察 si/so 是否持续发生交换。缓存可以部分回收 |
| 进程内存 | `ps -eo pid,rss,vsz,comm --sort=-rss` | RSS 是驻留物理内存，VSZ 是虚拟地址空间。共享页可能被重复统计 |
| 磁盘容量 | `df -hT .`、`df -i .`、`du -h --max-depth=1 .` | 分别看文件系统容量、inode 和目录占用 |
| 磁盘性能 | `iostat -xz 1 5` | 观察请求延迟 await、队列和吞吐变化，需要 sysstat 工具包 |

vmstat 的第一行通常包含开机以来的平均值，重点比较后续采样。模型加载慢时，分别记录首次加载和再次加载耗时，结合磁盘读取、内存和缓存判断。

<a id="topic-5"></a>

## 5. Linux Namespace 隔离机制

### 为什么两个容器都能监听 8000

假设进程甲绑定当前网络命名空间的 `0.0.0.0:8000`。同一网络命名空间里另一个普通 TCP 服务再绑定这个地址和端口，通常会收到 Address already in use。换一个独立的网络命名空间后，两个进程各自有一套端口和路由。由此可以推断，两个独立 Pod 通常都能在各自内部用 8000，同一个 Pod 中的两个容器通常要约定不同端口。

**先观察，再推断。** 下方 `$$` 是当前 Bash 的 PID，`/proc/1` 对应当前 PID 视图里的第一个进程。`readlink` 输出类似 `net:[4026531992]`，数字由系统分配。把 net 换成 mnt 和 pid 再比较。两进程网络相同只说明网络视图共享，文件系统、用户和资源上限仍需分别检查。若读不了其他进程的信息，记录权限条件即可。

进入容器后仍共享底层 Linux 内核。隔离文件视图、限制可用 CPU、限制可执行的特权操作分别依赖不同机制。面试时用“两个进程能否看见彼此的文件、能否占用同一端口、能否用满整机 CPU”三问检查自己的解释。[Linux 命名空间手册](https://man7.org/linux/man-pages/man7/namespaces.7.html)

Namespace 决定进程能看到的资源范围。容器通常组合使用多种 Namespace。

| 类型 | 隔离内容 | 容器中的例子 |
| --- | --- | --- |
| PID | 进程编号与可见性 | 容器内的 PID 1 |
| Mount | 挂载视图 | 相同路径可指向不同文件 |
| Network | 网卡、端口、路由 | 同一 Pod 的容器通常共享 localhost 和端口 |
| UTS | 主机名与域名 | 容器看到的 hostname |
| IPC | System V IPC、POSIX 消息队列 | 进程间通信对象的可见范围 |
| User | UID/GID 映射 | 容器身份与宿主身份可不同 |
| Cgroup | 控制组路径视图 | 进程看到的控制组根目录 |

```bash
ls -l /proc/$$/ns
readlink /proc/$$/ns/net
readlink /proc/1/ns/net
```

同一内核上，两个存活进程的同类 Namespace 标识相同，表示共享该命名空间。权限不足时可能无法读取。Kubernetes Namespace 用于组织 API 对象，与这里的内核机制分属不同层次。

<a id="topic-6"></a>

## 6. Cgroups 资源限制机制

### 同样的程序为什么放进容器就慢了

把多个进程放进同一个控制组，内核就能累计它们的资源消耗并执行限制。控制组像目录一样形成层级，子组还受祖先组约束。先用 `cat /proc/进程号/cgroup` 确认目标服务所在组。下方脚本读的是执行检查的那组进程，只有和目标服务在同一组时才能直接代替服务读数。

举例，给一个任务每 100 毫秒 50 毫秒 CPU 时间。假设有两个可并行运行的线程且各占一颗逻辑 CPU，它们约 25 毫秒就可能用完这一周期的总预算，接下来要等新预算。即使宿主机还有很多空闲 CPU，用户看到的请求仍会间歇性变慢。`cpu.weight` 主要影响同级组发生竞争时的相对分配，`cpu.max` 约束可消耗的 CPU 时间，两者要分开看。

**读两次计数器。** 相隔 10 秒，若 nr_periods 从 1000 到 1100，nr_throttled 从 40 到 65，这段时间有 25/100 的计费周期发生过节流。它不能直接换算为损失了 25% 的算力，也不能表示四分之一请求超时。还要对齐节流时长、吞吐与请求延迟。若组重建导致计数清零，要重新选择采样窗口。

Cgroups 按进程组统计和控制资源。先确认版本，再读取当前进程所在组。以下示例适用于 cgroup v2 挂载在标准路径的环境。

```bash
stat -fc %T /sys/fs/cgroup
cat /proc/self/cgroup
if [[ $(stat -fc %T /sys/fs/cgroup) == cgroup2fs ]]; then
  rel=$(awk -F: '$1=="0" {print $3}' /proc/self/cgroup)
  group="/sys/fs/cgroup$rel"
  for f in cpu.max cpu.stat memory.current memory.max memory.events pids.max; do
    if [[ -r "$group/$f" ]]; then
      echo "[$f]"
      cat "$group/$f"
    fi
  done
fi
```

- `cpu.max` 为 `50000 100000` 时，每 100 毫秒最多使用 50 毫秒 CPU 时间，平均约为半个逻辑 CPU。观察 `cpu.stat` 中 nr_throttled 的增量判断限流。
- `memory.current` 表示当前内存用量，`memory.max` 表示硬上限，单位为字节。检查 `memory.events` 中 oom_kill 是否增加。
- `max` 表示本层没有设置对应上限，父组仍可能施加限制。文件缺失时检查挂载路径和控制器是否启用。
- K8s 调度时会考虑 requests。CPU limit 可能导致限流，内存超过限制且无法回收时可能触发 OOM。节点有空闲资源时也要检查容器本身的限制。

<a id="topic-7"></a>

## 7. Linux 网络与路由

### 一台主机怎样把数据送到另一台主机

网卡是收发数据的接口。IP 地址标识网络中的地址，端口帮助内核把连接交给具体服务。发起连接时，内核先根据目的地址和路由规则决定出口、本机源地址以及下一跳。目标在本地直连的以太网段内时，通常要找目标的链路层地址。目标在其他网络时，通常先找网关的链路层地址。

假设一台机器拥有下面三条路由，暂不考虑策略路由。`/24` 表示前 24 个二进制位是网络前缀，长度越大，匹配范围越小。

```text
10.2.3.0/24 dev eth1
10.2.0.0/16 via 192.168.1.2 dev eth0
default via 192.168.1.1 dev eth0
```

发往 10.2.3.9 的包优先选择 eth1，发往 10.2.8.9 的包交给 192.168.1.2，其余无更具体匹配的目的地址走默认网关。自己执行下方命令时关注 `dev`、`src` 和 `via`。查得到出口后仍需验证回程路径与目标是否监听。`ss -lntp` 依次要求显示监听套接字、数字地址与端口、TCP 和进程信息。普通用户可能只能看见部分进程。

```bash
ip -br addr
ip route
ip route get 1.1.1.1
ip neigh
ss -lntp
```

按顺序查看接口地址、路由表、指定目的地址的选路、邻居表和 TCP 监听端口。`ip route get` 查询内核选路，不会向目标发起连接。路由通常优先选择最长匹配前缀，default 是兜底路由。

- `127.0.0.1` 指当前网络命名空间的回环地址。Pod 内只监听该地址的服务，其他 Pod 通常无法通过 Pod IP 访问。
- `0.0.0.0:8000` 表示监听当前命名空间内所有本地 IPv4 地址的 8000 端口。实际可达性还取决于路由、防火墙和网络策略。
- 学习容器网络时，画出请求从进程经过虚拟网卡、网桥或路由到达目标的路径，标出地址转换发生的位置。

<a id="topic-8"></a>

## 8. DNS、TCP/IP、HTTP、负载均衡

### 从浏览器地址读懂四层不同的问题

假设访问 `http://predict.local:8000/health`。客户端先用系统解析器查地址，结果可能来自 hosts、缓存或 DNS。DNS 的 A 记录通常给出 IPv4 地址，AAAA 记录给出 IPv6 地址。接着客户端向某个地址的 8000 端口建立 TCP 连接。握手之后才会发送 HTTP 方法、路径、请求头和可选正文。HTTPS 还需要验证 TLS 连接。域名、IP、端口和路径四者任何一项出错都会影响访问。

**用同一后端做对照。** 第 9 节服务运行时，执行下面两条请求。第二条仅对本次 curl 指定主机名到地址的映射，保留 HTTP 中的主机名。它能帮你单独测试名称解析以外的步骤。

```bash
curl --noproxy '*' -i http://127.0.0.1:8000/health
curl --noproxy '*' --resolve predict.test:8000:127.0.0.1 -i http://predict.test:8000/health
```

若两者都成功，能确认这两条请求到达服务。它们都没有证明常规 DNS 查询能成功。真实网关还可能按 Host 选择后端。即使 IP 相同，域名不同也可能返回不同结果。长连接复用时，先按连接统计后端流量，再看请求数和每个请求的计算量。

把一次请求拆成四步，逐层确认是否成功。

| 层次 | 检查方式 | 关键问题 |
| --- | --- | --- |
| 名称解析 | `getent hosts localhost`、`cat /etc/resolv.conf` | 系统是否返回预期地址？getent 也可能命中 hosts 文件 |
| IP 与 TCP | `ip route get 127.0.0.1`、`ss -nt` | 如何选路？SYN、SYN-ACK、ACK 三次握手能否完成？ |
| HTTP | `curl -v --max-time 3 http://127.0.0.1:8000/` | 方法、路径、响应头和状态码是否符合预期？ |
| 负载均衡 | 比较多个后端的响应标识与日志 | 哪些后端就绪？请求是否集中在某个实例？ |

四层负载均衡通常按连接选择后端，七层代理可根据域名、路径等 HTTP 信息路由。长连接可能让多次请求命中同一后端。检查 K8s Service 时，对照 selector、EndpointSlice、targetPort 和实际监听端口。

<a id="topic-9"></a>

## 9. 系统性能分析与故障排查

### 用同一把尺子比较成功和失败

第一步确定症状，写清哪些调用变慢、从什么时候开始、是否只影响一个副本。第二步在相同输入、并发和时间窗口下保存一次正常数据。第三步找出差异最大的那一段，提出一个可以被反例推翻的猜测。最后只修改一个条件，按原样重放请求。下方静态服务用来排除模型计算的干扰，之后可以换回 [第一课](./starter/README.md) 的预测路径。

假设一次本机 HTTP 请求打印 `connect=0.002 first_byte=0.302 total=0.310`。连接用时约 2 毫秒，从连接建立到收到首字节约 300 毫秒，剩下的响应传输约 8 毫秒。中间还可能包含发送、代理、排队和应用执行。给应用入口和开始计算的位置各加一个时间戳，才有依据继续拆分。对 HTTPS 或重定向还需单独计入握手与跳转。[curl 各计时字段](https://curl.se/docs/manpage.html)

**复用第 1 节脚本。** 在保存 check.sh 的目录用 `bash check.sh http://127.0.0.1:8000/health` 检查，再将路径换成 missing。每次运行后立刻看 `echo "$?"`。停止服务器后再试，一共会看到成功、HTTP 错误和连接失败三类输出。只对可以安全重试的请求采用这种重试方式。

**双终端实验**：用临时目录模拟模型服务，只监听本机回环地址。两个终端进入同一个 WSL2 发行版。

终端 A 启动服务，保持运行。

```bash
demo_dir=$(mktemp -d)
printf 'ready\n' > "$demo_dir/health"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$demo_dir"
```

终端 B 验证监听、正常请求、错误路径和耗时。

```bash
ss -lntp 'sport = :8000'
curl -i http://127.0.0.1:8000/health
curl -i http://127.0.0.1:8000/missing
curl -sS -o /dev/null -w 'connect=%{time_connect} first_byte=%{time_starttransfer} total=%{time_total}\n' http://127.0.0.1:8000/health
```

预期先收到 200 和 ready，再收到 404。回到终端 A 按 Ctrl+C，重复终端 B 的前两条命令，此时应看不到监听，并出现连接失败。三个耗时值均以请求开始为起点，单位为秒。

| 现象 | 优先检查 | 如何缩小范围 |
| --- | --- | --- |
| 域名无法解析 | getent、解析配置 | 对比域名和目标 IP 的解析结果 |
| Connection refused | ss、进程日志 | 确认地址和端口，检查是否主动拒绝 |
| 请求超时 | 路由、网络策略、curl 分段耗时 | 区分连接超时与连接建立后等待响应 |
| HTTP 404 或 503 | 请求路径、代理日志、后端就绪状态 | 判断响应来自代理还是应用 |
| CPU 使用高或响应慢 | top、vmstat、cpu.stat | 对照忙碌进程、等待队列和限流增量 |
| 进程突然退出 | 退出状态、应用日志、memory.events | 退出码 137 需结合 OOM 记录判断 |
| 磁盘写入失败 | df、df -i、findmnt | 分辨容量、inode、只读挂载和权限问题 |

### 分层验收与参考思路

| 难度 | 先自己作答 | 再核对 |
| --- | --- | --- |
| 入门 | 日志显示上一分钟有 200，现在访问却被拒绝，先查什么？ | 先在服务所在网络命名空间用 ss 查此刻的监听，核对 PID、地址与端口 |
| 独立排障 | 进程用户能读取文件，服务仍报错，怎样区分原因？ | 核对实际工作目录、完整路径、挂载内容和所有父目录，确认日志是本次启动产生的 |
| 设计评审 | 增大 CPU 限额后延迟降低，该不该给所有副本都增大？ | 固定流量做对照，同时看节点剩余容量、其他服务延迟和成本，先小范围验证并写回退条件 |

### 自测与复盘

- [ ] 用脚本复现 HTTP 200、404 和连接失败，解释退出码与 HTTP 状态码的区别。
- [ ] 从监听端口定位 PID，查出运行用户、父进程、网络命名空间和控制组。
- [ ] 解释为什么有文件读权限仍可能无法加载权重。
- [ ] 举例说明 CPU 限流、内存不足和磁盘等待分别需要哪些证据。
- [ ] 将本节的静态服务替换为模型 API，记录一次故障的现象、假设、证据、修复和复测结果。

<a id="review"></a>

## 资深岗位实战 · 从服务变慢定位到内核资源约束

线上推理响应时间由接入、排队、计算与返回组成。先把异常窗口与正常窗口对齐，并保持测试请求的输入长度和并发一致。以一次延迟升高为例，在扩容前检查模型进程在哪个节点、哪个 PID 和控制组里，是否遇到下列几种情况。

| 推测 | 最有区分度的证据 | 容易误判的单项指标 |
| --- | --- | --- |
| CPU 节流 | 去掉空闲窗口后，cpu.stat 的 nr_throttled 和 throttled_usec 与延迟一起上升 | 节点平均 CPU 百分比 |
| 内存回收与 OOM | memory.events 的 high、oom、oom_kill 增量，结合应用日志与节点内核日志 | 单次 free 输出或退出码 137 |
| 存储 I/O 等待 | 模型加载阶段耗时、进程 D 状态、设备 await 和排队指标随异常共同变化 | df 的容量百分比 |
| 连接或服务队列 | curl 的连接与首字节分段，ss 监听队列，应用排队时间 | 仅检查能否 ping 通 |
| 已打开文件限制 | 应用出现 EMFILE，/proc/PID/limits 与 fd 数量接近 | 机器整体可用文件描述符数 |

如果本机使用支持用户级 systemd 的 cgroup v2，且当前用户管理器已获准控制 CPU，以下练习创建 30 秒受限的纯 CPU 进程。它在临时用户 unit 中运行，不需要修改全局配置。若 `systemctl --user status` 失败，记录环境条件，可用 02 的 Docker CPU 配额实验观测相同的 cgroup 节流现象。

~~~bash
systemd-run --user --unit=ai-infra-cpu-lab --property=CPUQuota=50%   python3 -c 'import time
end = time.monotonic() + 30
while time.monotonic() < end:
    pass'
unit_group=$(systemctl --user show ai-infra-cpu-lab.service   --property=ControlGroup --value)
if [[ -n "$unit_group" ]]; then
  cat "/sys/fs/cgroup$unit_group/cpu.max"
  cat "/sys/fs/cgroup$unit_group/cpu.stat"
  sleep 4
  cat "/sys/fs/cgroup$unit_group/cpu.stat"
fi
~~~

预期 `cpu.max` 的配额与周期比值接近 0.5，繁忙运行时第二次采样的节流计数会提高。若取样时进程已运行完，检查控制组路径是否已回收。可另起一个不同 unit 名的同样任务，省略 CPUQuota 做对照，观察本组和父组限制。完成后进程自行退出。若要提前结束，只停止刚创建的实验 unit。

面试案例：两副本推理服务只有一个副本 P95 飙升，节点 CPU 均值 35%。先调查慢副本独有的节点、配置、进程与控制组，测分段耗时，比较同型号节点上的正常副本。若节流与异常时间重合，用固定负载短时调整一个实验副本的 CPU 上限后重复测量。若节流减少但延迟未降，再查请求分布、队列、I/O 和依赖。报告保留时间窗口、单变量变更、前后测量及回退。

### 官方参考

- [Linux 内核 cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)
- [systemd 资源控制](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html)
