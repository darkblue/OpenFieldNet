# 独立媒体通道

```mermaid
flowchart LR
  P[FFmpeg 合成 H264] -->|认证 RTSP TCP| M[MediaMTX]
  V[浏览器] <-->|Viewer HTTPS / WHEP SDP| C[中心认证]
  C <-->|仅控制与状态 HTTP| M
  M -->|WebRTC DTLS-SRTP| V
  T[虚拟设备与站点] -->|MQTT 5 mTLS 遥测| A[中心遥测投影]
  A --> V
```

```sh
make media
make viewer
```

在能访问该 Linux 主机回环的浏览器打开 3000，登录后进入 **Live Video** 并点击播放。阅览器使用单独认证的 WHEP 信令。RTSP、控制 API 和源入口留在媒体网络内。WebRTC 的唯一 Compose 映射为 `127.0.0.1:8189/udp`。允许同一主机或适当配置私有 ICE 路径的客户端接收媒体。现有只转发 HTTP 的云预览可以传送信令；UDP 媒体需要独立可达的 ICE 路径。可在明确的专用部署中让 MediaMTX 公布私网候选地址，或者接入受信任的 STUN/TURN。需要 TURN 中继时另行配置凭据和费用审批。

FFmpeg 向 MediaMTX 发布模拟的 640×360 H.264 Baseline 图样，目标 15 fps。浏览器从入站 RTP 实际读取分辨率、帧率、码率和丢包，最近呈现时间用于检测中断。MediaMTX 路径状态轮询有单独的观测时间。浏览器收到的可选帧采集、接收及呈现时间以各自时钟字段标注；测试源没有可验证的端到端采集时间，页面保持未知。现有 Operations 中的合成 WebM 保留为历史素材，时间仍是既有的场景关联锚点。

FFmpeg 是初始发布器。GStreamer 可作为后续虚拟设备或 QGroundControl 侧的处理组件。VideoSource 接口保留录制、Gazebo 虚拟摄像头和未来边缘源的来源标识。默认输入使用模拟 FFmpeg RTSP，另可用 `make media-srt` 启用服务器私网内的加密 SRT 输入；两者都通过内部 RTSP 及浏览器 WebRTC 验收。HLS 与 ARM 摄像头源仍待接入。内部 RTSP 由 FFprobe 实测 H.264 启播及匿名 401，QGroundControl 5.1.5 在同一隔离媒体网络实际解码 H.264 RTSP 并报告 640×360；第四阶段的 MAVLink 发现证据独立有效。[QGroundControl 实测](https://github.com/darkblue/OpenFieldNet/actions/runs/48485466530)

`docker compose -f compose.yaml -f compose.media.yaml --profile media stop media-source media-server` 可停止媒体服务并保留现有卷。中心与 MQTT 持续运行，API 继续服务状态。媒体配置和密钥只生成在本机 `.local/media/` 路径。

[媒体安全](../security/transport-security.md) · [阶段 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48482061396)
