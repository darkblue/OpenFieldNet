# USB 桌面摄像头与只读 Viewer OSD 人工验收

初始结论 NOT_RUN。仅用已有 UVC 摄像头对准获准的静态桌面，关闭音频，避开人员、屏幕、车牌和私有信息。必须在板卡长测完成后另选窗口。采集员明确选择设备，Dashboard 没有启停摄像头、写硬件或控制车辆的接口。

## 1. 检查与独立本地录像

在 Pi 4B-1 或直接接摄像头的 Linux 台架执行。不要使用 sudo 绕过权限。用稳定的 /dev/v4l/by-id 名称核对驱动和对应 video 节点，选择实际列出的格式。本例 640×480、15 fps，若设备不支持请替换。

~~~bash
umask 077
v4l2-ctl --list-devices
CAM=/dev/video0
test -r "$CAM"
v4l2-ctl -d "$CAM" --list-formats-ext
ffmpeg -version
df -h "$HOME"
export DESK="$HOME/desk-$RUN"
mkdir -m 700 "$DESK"
ffmpeg -nostdin -n -f v4l2 -framerate 15 -video_size 640x480 -i "$CAM" -t 60 -an -c:v libx264 -preset ultrafast -pix_fmt yuv420p "$DESK/desk-000.mp4"
ffprobe -v error -count_frames -show_entries stream=width,height,avg_frame_rate,nb_read_frames:format=start_time,duration,size -of json "$DESK/desk-000.mp4"
sha256sum "$DESK/desk-000.mp4"
~~~

确认 FFmpeg 正常退出、可解码，观察帧总数除以实际时长。保留 ffprobe 输出、丢帧日志、USB 拔插时刻和测量条件。长录像按容量分卷并保留原件，便于上传的副本单卷最多 64 MiB。转码副本另记来源、命令和摘要。不要将设定帧率当作测量值。桌面录像与直播依次测试，不要让两个进程争抢一个设备。

## 2. 独立 MediaMTX 和浏览器播放

在独立 Linux 开发主机的同版本代码目录运行，使用 Docker Compose、Node 22 及 Python。选择没有活动项目的工作副本和空闲端口。此配置与合成 media 配置互斥。浏览器与 Docker 主机需共享 localhost 和 UDP 8189，网页在 http://127.0.0.1:3000 。Windows 可通过受控的本地 Linux 桌面使用同机浏览器，或单独复核历史文件。仅转发 HTTP 不会转发 ICE 的 UDP。若网络不满足条件记录 BLOCKED，不放开公网端口。

~~~bash
make prepare
npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run build
python3 scripts/bootstrap_media.py --desktop
bench_media() { docker compose -p ofn77desk -f compose.yaml -f compose.review.yaml -f compose.desktop-media.yaml --profile media "$@"; }
bench_media build api web
bench_media up -d --no-build --wait --wait-timeout 180
bench_media ps
~~~

独立凭据保存在 .local/desktop-media。默认不启动采集容器，USB 不映射给容器。台架操作者在摄像头所在主机执行一次只读采集。若摄像头就在 Docker 主机，沿用上面的 CAM。

~~~bash
set -o pipefail
ffmpeg -nostdin -loglevel error -f v4l2 -framerate 15 -video_size 640x480 -i "$CAM" -t 120 -an -c:v mjpeg -threads 1 -f nut pipe:1 |
  bench_media run --rm --no-deps -T media-source
~~~

若摄像头在同一私有 LAN 的移动板，用已确认主机密钥的 SSH 传送二进制流。先确认 SSH 用户具备读取权限。把上面管道左端换为下行，使用实际主机别名和枚举结果。不要在会向标准输出插入欢迎信息的 shell 中使用。

~~~bash
ssh -T pi4-mobile 'ffmpeg -nostdin -loglevel error -f v4l2 -framerate 15 -video_size 640x480 -i /dev/video0 -t 120 -an -c:v mjpeg -threads 1 -f nut pipe:1' |
  bench_media run --rm --no-deps -T media-source
~~~

保留管道，不能直接向终端输出二进制。真实视频经操作者指定输入、独立 H.264 编码、私有 RTSP 和 WebRTC 展示。无合成回退。不要保存包含发布凭据的命令行日志。

## 3. 地面端检查

1. 用 make viewer 获取本机只读令牌，登录 Ground Test Monitor。浏览器选 Chrome 或 Edge，使用 localhost 或 HTTPS。选择已经授权的只读目录，只需可读取每个实验的 status.json，无需上传目录。文件系统不支持选择时切换到受支持的浏览器和本地只读挂载。
2. 选择观察站、节点及播放实时视频。应显示 USB 桌面、desktop_uvc、来源可用和持续变化的画面。记录分辨率、接收帧率、码率、丢包和呈现时间。选择任一录像文件只读观察大小，文件增长与解码帧完整性独立。无增长显示 UNKNOWN。
3. 勾选或取消 Viewer OSD，记录实验编号、记录器进度、节点状态、浏览器 UTC、独立时钟来源及同步状态。原文件 SHA-256 必须不变。视频和选中设备是并排观察，没有时间锚点不能证明帧对应同一次采样。
4. 正常结束视频源或在授权窗口拔出摄像头。预期播放器显示流已中断且不保留最后一帧冒充直播，记录器和遥测服务独立运行。重新枚举设备、核对身份、重启上面的输入管道并点重新连接视频。停止更新状态文件后，超过三个采样周期且至少 3 秒应标为陈旧。切换采集会话后需再次观察到计数增加。
5. 同期分别记录空载、采集、编码和播放负载。Pi 保存记录器状态和本地温度，开发主机执行 docker stats --no-stream 并记录容器名称和采样时刻。浏览器用任务管理器记录解码资源。不要用单机 CPU 替代整个管道成本。
6. 用操作员在 Flight Review 导入授权 MP4/WebM，填实验、设备、来源、实测分辨率、时长、帧率。同一录像分组共用 UUID，从 0 连续编号，原媒体时间单独填写。核对缺卷和中断。未设置锚点只能独立观看。凭独立依据填写主轨相对秒、录像秒、误差、半径及来源，检查有效区间内播放，区间外停止关联。分别下载原始视频、元数据及有效锚点的 VTT 字幕。字幕描述时间映射，未烧录到原件。
7. 保留原始录像和测试记录。为每项保存运行版本、时间、证据摘要和失败原因。按[验收手册](phase-07-7-hardware-acceptance.zh-CN.md)导入 camera 签核记录。停止本轮输入管道后执行 bench_media stop，不删除卷。
