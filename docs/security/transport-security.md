# 传输与媒体安全

- 业务 MQTT、实验 Zenoh 与媒体拥有各自的信任边界和凭据。Zenoh 使用 mTLS、证书 CN、默认拒绝和实验键空间 ACL。路由器 Docker profile 无宿主端口映射。单播 UDP/TCP 参考仅在回环运行。
- MediaMTX 分离路径发布和读取身份。中心以 viewer cookie 鉴权，代理限制为 固定 WHEP 地址、来源检查、32 KiB 信令、受限等待和独立线程配额。删除资源需要创建它的查看会话。认证凭据和 RTSP URL 只在私有服务内交换。
- 媒体浏览器流使用 WebRTC DTLS-SRTP。默认仅回环 ICE 端口有宿主映射。MediaMTX 的 RTSP 和控制 API 在独立媒体网络内。真实视频源、曝露公网和跨主机部署需要单独配置与审查。
- 仿真设备与地面站身份已经分别分配。历史读取不进入实时投影或操作发信。GCS 保持单向，媒体模块无 MAVLink 控制路由。
- Compose 中的开发证书、查看令牌和媒体密码置于 Git 忽略的本地目录。已有生产部署应通过 secret store 注入并轮换服务及发布者凭据。

[实际 ACL 与身份测试](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966379) · [媒体匿名拒绝实测](https://github.com/darkblue/OpenFieldNet/actions/runs/48482061396)

## Phase 8.5 链路边界与凭据维护

| 观测链路 | 传输保护 | 身份和授权实际依据 |
|---|---|---|
| Wi-Fi、以太网、蜂窝 | 取决于实际网络。现场核对 WPA3 或受支持的 WPA2 | 局域网接入身份与 MQTT 节点身份分开。此轮物理配置 NOT_RUN |
| Edge 和 Center 到业务 Broker | MQTT 5 over TLS 1.2 或 1.3，服务端 CA、主机名校验及客户端证书 | 节点证书 CN、主题 ACL、上报体身份以及中心独立校验。认证不能确认测量真实性 |
| 浏览器到 API、WebSocket、WHEP | 私有本机测试，跨主机部署采用配置好的 HTTPS/WSS 入口 | 现有会话认证、角色和来源校验。默认保持内部端口隔离 |
| 媒体发布、私有 RTSP 或 SRT | 每一段分别验证。私有 RTSP 无传输加密，SRT 加密取决于部署 | 发布、观看与管理凭据相互独立 |
| MediaMTX 到浏览器 | WebRTC DTLS-SRTP | 授权 WHEP 会话，媒体发布端保护独立 |
| CRSF、MAVLink、Remote ID | 本地只读输入或授权被动广播。CRC 是传输检查。MAVLink 2 已保存签名字段的验证状态保留 UNVERIFIED | 接收机真实性和无线链路机密性依赖现场证据。MAVLink 2 签名本身仅提供认证能力 |

给每台节点签发独立证书，登记节点名及证书指纹，将私钥保存在仅属主可读的文件。先运行 `ofn-edge bench plan` 核对当前链、主题身份对应的 CN、有效期及私钥权限。文件诊断成功后另外验证实际握手与 ACL。诊断中的已协商版本来自客户端会话。证书诊断读取当前文件，握手失败的细分类须结合获准的服务日志，证据不足时保持 UNKNOWN。

换证前备份配置与收据，使用同一合法节点身份签发新凭据并从隔离客户端验证服务端 CA、主机名及现有权限。撤销时先在受管入口隔离遗失设备，检查现存 Broker 会话处置，然后重新检查旧凭据不能建立连接及其他节点权限不受影响。当前默认 Broker 配置未部署生产 CRL。默认部署的即时单证书吊销能力为 BLOCKED。OpenSSL CRL 回归只验证已配置 CRL 的新握手，现存会话须通过批准的运维措施结束。没有可用凭据时保持本地采集并记录告警，等待恢复验证。

[Phase 8.5 验收矩阵](../reviews/phase-08-5-review.md) · [NIST TLS 指南](https://csrc.nist.gov/pubs/sp/800/52/r2/final) · [MAVLink 签名说明](https://mavsdk.mavlink.io/main/en/cpp/guide/message_signing.html)
