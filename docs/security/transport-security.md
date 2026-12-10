# 传输与媒体安全

- 业务 MQTT、实验 Zenoh 与媒体拥有各自的信任边界和凭据。Zenoh 使用 mTLS、证书 CN、默认拒绝和实验键空间 ACL。路由器 Docker profile 无宿主端口映射。单播 UDP/TCP 参考仅在回环运行。
- MediaMTX 分离路径发布和读取身份。中心以 viewer cookie 鉴权，代理限制为 固定 WHEP 地址、来源检查、32 KiB 信令、受限等待和独立线程配额。删除资源需要创建它的查看会话。认证凭据和 RTSP URL 只在私有服务内交换。
- 媒体浏览器流使用 WebRTC DTLS-SRTP。默认仅回环 ICE 端口有宿主映射。MediaMTX 的 RTSP 和控制 API 在独立媒体网络内。真实视频源、曝露公网和跨主机部署需要单独配置与审查。
- 仿真设备与地面站身份已经分别分配。历史读取不进入实时投影或操作发信。GCS 保持单向，媒体模块无 MAVLink 控制路由。
- Compose 中的开发证书、查看令牌和媒体密码置于 Git 忽略的本地目录。已有生产部署应通过 secret store 注入并轮换服务及发布者凭据。

[实际 ACL 与身份测试](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966379) · [媒体匿名拒绝实测](https://github.com/darkblue/OpenFieldNet/actions/runs/48482061396)
