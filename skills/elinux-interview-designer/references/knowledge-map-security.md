# Linux 网络安全 / 信息安全 知识域与题目模板

> 所有题目场景默认限定授权环境。参考答案聚焦原理、检测与修复。

## 域 1 · Linux 系统与权限安全

考点：UID/GID/EUID/SUID/SGID/Sticky、`capabilities`（CAP_SYS_ADMIN/DAC_OVERRIDE/NET_RAW）、sudoers 误配、PATH 劫持、`LD_PRELOAD`/`/etc/ld.so.preload`、umask、ACL、`/proc` 信息泄露、cron/systemd timer 持久化、`authorized_keys`、PAM 模块链、文件属性 `chattr +i`、内核参数加固（`sysctl`）。

题目模板：
- `find / -perm -4000` 找到一个 SUID 的自研程序，你怎么判断它能否被提权利用？
- `cap_dac_read_search` 单独给一个二进制会有什么风险？和 root 的差距在哪？
- 只有一个低权 shell，列出你会依次检查的 8 个提权面（并说明各自成因）。
- sudoers 里 `ALL=(ALL) NOPASSWD: /usr/bin/find` 为什么等于给了 root？
- 如何设计一台"最小攻击面"的对外 Linux 跳板机？

## 域 2 · 内核与隔离机制

考点：namespace（pid/net/mnt/user/uts/ipc/cgroup）、cgroup v1/v2、seccomp-bpf、LSM（SELinux/AppArmor）策略模型、KASLR/SMEP/SMAP/KPTI/CFI、内核漏洞类型（UAF、race、越界、ref count）、`eBPF` 的安全边界与验证器、容器逃逸原理（特权容器、`/var/run/docker.sock`、`release_agent`、procfs 挂载、CVE-2019-5736、CVE-2022-0492）。

题目模板：
- namespace 和虚拟机的隔离强度差在哪？举两个 namespace 隔离不到的资源。
- seccomp 白名单会不会把 glibc 版本升级搞挂？怎么做兼容性验证？
- SELinux 报 AVC denied，你的处理流程是什么？为什么不建议 `setenforce 0`？
- 特权容器为什么能逃逸？除了 `--privileged`，还有哪三种常见错配同样致命？
- eBPF 程序能读任意内核内存吗？验证器拦住了什么、拦不住什么？

## 域 3 · 网络协议与攻防

考点：TCP 三次握手/状态机/RST 与 SYN flood、ARP 欺骗、DHCP、ICMP 隧道、DNS（递归、缓存投毒、DGA、DoH/DoT、隧道）、HTTP/1.1 vs 2 vs 3、TLS 握手与 SNI/ALPN/ECH、NAT 与端口转发、VPN（IPSec/WireGuard）、802.1X、扫描原理（SYN/FIN/UDP/空闲扫描）、MITM、内网横向（SMB/RDP/SSH 跳板、票据）、C2 隐蔽信道。

题目模板：
- `nmap -sS` 为什么比 `-sT` 隐蔽？现代防火墙还认这个区别吗？
- ARP 欺骗在交换机环境下如何实施？三种防御手段各自的代价？
- DNS 隧道的流量长什么样？你能给出三个可量化的检测特征吗？
- 一台机器出网只允许 443，攻击者还有哪些外联手段？分别怎么拦？
- TLS 握手中哪些字段可用于指纹识别？TLS 1.3 让哪些检测手段失效了？

## 域 4 · 边界防护与流量分析

考点：`iptables` 五表五链与规则顺序、`nftables`、conntrack 与状态防火墙、`tc`/XDP/eBPF 高速丢包、IDS/IPS（Suricata、Snort、Zeek）规则语法与性能、WAF 原理与绕过（编码、分块、参数污染）、DDoS 分层缓解、蜜罐、零信任与微隔离、代理与出网管控、日志采集链路（filebeat/fluentbit → Kafka → SIEM）。

题目模板：
- 写一条 iptables 规则集：只允许 22（限源）、80、443 入，其余丢弃，并保证已建立连接与 ICMP 必要类型可用。为什么顺序很重要？
- `DROP` 和 `REJECT` 对攻击者的信息量差别在哪？各适用什么场景？
- Suricata 在 10Gbps 下丢包，你的优化顺序是什么？（期望：AF_PACKET/DPDK、规则裁剪、多核绑定、offload）
- WAF 被 `%u` 编码绕过，根因是什么？规则层修 vs 应用层修怎么选？
- 内网检测横向移动，日志源优先接哪三个？为什么？

## 域 5 · Web 与应用安全

考点：OWASP Top 10、SQLi（联合/布尔/时间/二阶）与预编译、XSS（存储/反射/DOM）与 CSP、CSRF 与 SameSite、SSRF 与云元数据（169.254.169.254）、文件上传与解析漏洞、路径穿越、反序列化（Java/Python pickle/PHP）、XXE、模板注入 SSTI、命令注入、JWT 误用（alg=none、密钥混淆）、会话与认证逻辑、越权（水平/垂直 IDOR）、业务逻辑漏洞（并发扣款、验证码、短信轰炸）、HTTP 请求走私。

题目模板：
- 参数化查询能防住所有 SQLi 吗？举一个防不住的场景。
- SSRF 打云元数据的完整链路是什么？IMDSv2 修了哪一环、没修哪一环？
- 只允许改一处代码来阻断存储型 XSS，你改输入过滤还是输出编码？为什么？
- JWT 无状态的代价是什么？如何实现"立即注销"？
- 用户越权访问他人订单，怎么在框架层做一次性根治而不是逐接口打补丁？
- 秒杀接口被并发刷出负库存，从数据库到应用层给三层修复方案。

## 域 6 · 二进制与漏洞利用

考点：ELF 结构与加载、栈帧与调用约定、栈溢出/格式化字符串/整数溢出/堆溢出/UAF/Double Free、glibc 堆管理（tcache/bins）、缓解机制（Canary、NX、PIE、ASLR、RELRO、FORTIFY、CFI）与绕过思路、ROP/ret2libc/GOT 劫持、Fuzzing（AFL++/libFuzzer、覆盖率、语料）、Sanitizer（ASan/UBSan/MSan）、静态分析与符号执行、CVE 复现与补丁分析、逆向（IDA/Ghidra/gdb-pwndbg）。

> 出题时只到"触发条件 + 缓解机制影响 + 修复方式"层面，不写完整 exploit。

题目模板：
- 这段代码有什么问题？开了哪些缓解还能不能利用？（给 10 行含 `strcpy` 的代码）
- Canary 能防栈溢出的哪一类？防不住哪一类？
- Full RELRO 让哪种利用手法失效？
- 你 fuzz 出的 crash 怎么判断可利用性？给三个判定维度。
- 拿到一个 CVE 补丁 diff，如何反推漏洞成因并写出 PoC 触发条件？
- ASan 为什么不能上生产？生产环境的替代方案？

## 域 7 · 密码学工程

考点：对称（AES-GCM/CBC、IV/nonce 复用）、非对称（RSA/ECC、签名 vs 加密）、哈希与碰撞、HMAC vs 裸哈希、口令存储（bcrypt/argon2/scrypt、盐与迭代）、KDF、随机数（`/dev/urandom` vs `rand()`）、TLS/PKI（证书链、CRL/OCSP、双向认证、证书固定）、密钥管理（KMS/HSM、轮换、硬编码）、常见误用（ECB、CBC padding oracle、时序攻击、自研加密）。

题目模板：
- 为什么用户口令不能 MD5 加盐就完事？argon2 的三个参数怎么定？
- AES-CBC 和 AES-GCM 在工程上你选哪个？CBC 的两个经典坑是什么？
- 同一个 nonce 在 GCM 下重用会发生什么？后果有多严重？
- 加密 ≠ 编码 ≠ 哈希 ≠ 签名，用一句话各自说清用途和不可替代性。
- 项目里密钥曾经硬编码在代码里，你如何设计迁移方案（含历史数据）？
- 客户端证书固定（pinning）会带来什么运维风险？怎么留逃生通道？

## 域 8 · 身份认证与授权

考点：认证 vs 授权 vs 审计、PAM 栈、SSH 密钥与证书、Kerberos（TGT/ST、黄金/白银票据原理）、LDAP/AD、OAuth2 四种授权模式与常见误用、OIDC、SAML、MFA（TOTP/U2F）、RBAC/ABAC、最小权限、堡垒机与特权账号管理（PAM/PIM）、密钥与凭据泄漏（git 历史、CI 变量）。

题目模板：
- OAuth2 隐式模式为什么被废弃？PKCE 解决了什么？
- 单点登录退出为什么难做？给一个可落地方案。
- 服务间调用用什么做身份？（期望：mTLS / SPIFFE / 短期令牌，而非固定 AK/SK）
- CI 里的密钥怎么管？发现已泄漏到 git 历史怎么处置？

## 域 9 · 检测、响应与取证

考点：日志体系（syslog、auditd 规则、journald、`wtmp/btmp`、bash history）、SIEM 关联规则与告警降噪、ATT&CK 映射、EDR 原理（内核 hook/eBPF/ETW）、失陷主机排查路径、rootkit（用户态 hook vs LKM vs eBPF）检测、内存取证（LiME/Volatility）、磁盘取证与时间线、IOC 与威胁情报、应急响应流程（准备/发现/遏制/根除/恢复/复盘）、勒索与挖矿处置、护网/攻防演练。

题目模板：
- 一台 Web 服务器 CPU 100%，怀疑挖矿。给出你从登录到出报告的完整命令序列与判断依据。
- 进程列表里看不到可疑进程，但流量在外联，可能是什么？怎么验证？
- 只保留三类日志用于入侵检测，你选哪三类？为什么？
- 遏制阶段是否该立刻断网/重启？各自代价是什么？
- 攻击者清了 `bash_history` 和 `wtmp`，你还有哪些残留可用？
- 写一条 auditd 规则监控 `/etc/passwd` 修改，并说明它的绕过方式。

## 域 10 · 安全开发与供应链

考点：SDL/DevSecOps 流程、威胁建模（STRIDE/DFD）、SAST/DAST/IAST/SCA 定位与误报治理、依赖漏洞与 SBOM、构建可信与签名验签（Sigstore、包签名）、镜像扫描与准入、Secret 扫描、代码审计方法论（污点分析、危险函数清单）、安全测试用例、漏洞管理生命周期与 SLA、开源合规。

题目模板：
- 你怎么让 SAST 在 CI 里不被开发绕过又不阻塞发布？（期望：分级门禁、增量扫描、误报闭环）
- 依赖里报了一个 CVSS 9.8 的漏洞但项目没走到那条路径，怎么定优先级？
- xz-utils 那类供应链投毒，技术上有哪些环节能拦？
- 做一次代码审计，给出你的入口点清单与污点跟踪思路。
- 威胁建模对一个"手机 APP + 网关 + 设备"系统怎么做？画出 DFD 并列 5 个威胁。

## 域 11 · 云原生与云安全

考点：容器镜像与最小化、K8s RBAC/ServiceAccount/Pod Security、NetworkPolicy、Secret 管理、admission webhook、Sidecar 与服务网格 mTLS、IaC 扫描、云 IAM 越权与信任策略、元数据服务、对象存储权限、日志与审计（CloudTrail/K8s audit log）、多租户隔离。

题目模板：
- K8s 里一个 Pod 拿到了 SA token，最坏能做什么？怎么限制？
- 默认 K8s 网络是全通的，怎么落地最小化 NetworkPolicy 且不搞挂业务？
- 云上 IAM 角色被跨账号信任配错，攻击链是怎样的？
- 容器镜像里怎么做到"没有 shell"？带来的排障问题怎么解？

## 域 12 · 合规、治理与职业伦理

考点：等保 2.0 定级与测评流程、ISO 27001/27701、GDPR/个人信息保护法、数据分级分类与脱敏、跨境传输、日志留存期限、漏洞披露伦理（负责任披露、CVD）、渗透测试授权与范围、红队交战规则（RoE）、内部违规发现处置。

题目模板：
- 等保三级对日志留存与身份鉴别有什么硬性要求？你在项目里怎么落地的？
- 客户口头让你"顺便测一下这个不在范围里的系统"，你怎么处理？
- 挖到某厂商 0day，对方不响应，你的披露时间线怎么定？
- 生产数据要给测试环境用，你的脱敏方案是什么？如何验证脱敏有效性？
- 发现同事在生产库上做未授权查询，你怎么做？

---

## 简历稀薄时的通用锚点包（安全轨）

| 岗位画像 | 默认锚点 |
|---|---|
| 校招/CTF 背景 | Linux 权限 + TCP/HTTP 基础 + 一个纵深方向（Web 或 Pwn）+ 一道编码题 + 伦理题 |
| 渗透测试 | 信息收集方法论 + Web Top5 漏洞原理 + 内网横向 + 报告与修复建议 + 授权边界 |
| 安全运营 / SOC | 日志源 + 告警降噪 + 一次完整应急 + iptables/IDS 实操 + MTTD 指标 |
| 安全开发 | SDL 流程 + SAST/SCA 落地 + 密码学误用 + 认证授权设计 + 代码审计 |
| 安全研究 / 漏洞挖掘 | 缓解机制 + Fuzzing 工程 + CVE 复现 + 补丁分析 + 披露伦理 |
| 合规 / 测评 | 等保条款 + 数据分级 + 差距分析 + 整改推动 + 技术底座认知 |