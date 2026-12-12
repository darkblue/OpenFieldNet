# Phase 7.5 车载地面观测试验

Phase 7.6 新试验请同时使用[只读记录手册](phase-07-6-data-recorder.zh-CN.md)。使用独立前缀和新目录，不切换长测中的服务。多语句 GNSS 文件使用 nmea 命令分卷。

本手册面向乘员和台架管理员。先在获准场地停车完成静态基准，再决定是否移动。驾驶员只负责驾驶，乘员操作记录设备。驾驶员独自出行时只做静态试验。车内走线避开安全气囊、视线、踏板和活动件，设备牢固固定并留散热空间。电源、接线或固定异常时先安全停车。摄像头仅记录获准的普通场景，避免人脸、车牌和无关位置。全程不接车辆总线、任何执行器或控制设备。可选飞控保持未解锁、无电机、无电调、无桨，仅使用已有导出文件。

## 1. 台架和供电

~~~text
车内独立稳压电源 ── Pi 4B-1 / Standard / publisher
                   ├─ 可选独立 GNSS 记录器或已导出 NMEA
                   └─ 可选 UVC / 本地录像及 USB SSD
                         │ 合成温度，经隔离 Wi-Fi
实验路由器 ──────────────┼───────── Windows 观察席
                         │
固定独立电源 ───── Pi 4B-2 / Standard / Mosquitto + receiver-a + SQLite
                         │ 同一 Broker
另一独立电源 ───── Pi 3B / Lite / receiver-b + SQLite

脱敏文件 → Windows 工作区 → 经认证的云端 Review → 统计及导出
~~~

用符合各板厂商要求的电源和线材，核实 USB 总负荷；若使用独立供电集线器，检查无反向供电。不要带电拔掉系统盘。两份接收账本具有独立会话，路由器与 Broker 是共同故障点。Pi 4B-2 本机接收可能经回环，配置接口流量也包含其他进程。不能据此认定两条物理链路。

## 2. 先做软件预演

在云端检出本分支，按 [导出指南](history-export.zh-CN.md) 运行 make review。使用操作员登录，选择 Flight Review → Ground Test Review → 载入两组合成轨迹。点击 9 秒处轨迹，选择 31 秒无位置事件，确认位置点消失。勾选第二次试验，检查对照表逐台列出。先用合成数据练习导出与摘要核查。

## 3. 准备本轮身份

保留已有长测及其服务、端口、数据目录和安装前缀。若同一板卡正在验收资源预算，等待其完成后再上负载。无需重刷系统。树莓派系统为 Raspberry Pi OS Lite 64-bit。按[综合台架安装和证书说明第 1、2 节](phase-07-5-integrated-bench.zh-CN.md)校验离线包、安装 station 功能、生成实验 CA、三份客户端身份并设置 Broker ACL。现有安装收据与离线包一致时跳过安装。配置模板从本分支检出，放在包目录以外，避免破坏包清单。

在 Windows 仓库根目录用 PowerShell 准备本轮副本。记录输出的 UUID。默认模板为发布 120 秒、接收 240 秒、10 Hz。先静态运行一轮，移动试验另取 UUID。

~~~powershell
$run = [guid]::NewGuid().ToString()
$dir = Join-Path $HOME "ofn-ground/$run"
New-Item -ItemType Directory -Path $dir
$run
(Get-Content configs/bench/ground-lan.toml -Raw).Replace('00000000-0000-0000-0000-000000000000',$run) | Set-Content -Encoding ascii "$dir/plan.toml"
foreach ($role in 'publisher','receiver-a','receiver-b','gga') {
  (Get-Content configs/bench/ground-setup.json -Raw).Replace('00000000-0000-0000-0000-000000000000',$run) | Set-Content -Encoding ascii "$dir/$role-setup.json"
}
~~~

在三台 Pi 分别运行以下命令，替换 RUN。确认型号、架构 aarch64、存储余量、时钟、供电及实际接口名。没有 vcgencmd 时记录不可用。检查 ofn-lab.lan 只解析到本次私网地址。修改 Windows 的 plan.toml 中各自的 interface 和端口，地址必须与服务证书一致。若本机已有服务占用 8883，用独立端口。只分发本机证书和本轮计划，切勿分发整个证书目录。

~~~sh
export RUN=替换为本轮UUID
export BUNDLE="$HOME/Downloads/pi-arm64"
export PY="$HOME/.local/share/ofn-phase75-edge/current/bin/python"
export STATE="$HOME/.local/state/ofn-ground"
export CERTS="$HOME/.local/share/ofn-phase75-lab/certs"
export PLAN="$STATE/$RUN.toml"
umask 077
mkdir -p "$STATE"
uname -m
tr -d '\000' </proc/device-tree/model
ip -br link
df -h "$STATE"
date -u
getent ahostsv4 ofn-lab.lan
if command -v vcgencmd >/dev/null; then vcgencmd get_throttled; vcgencmd measure_temp; fi
"$PY" -B "$BUNDLE/scripts/edge_install.py" verify --bundle "$BUNDLE"
~~~

在 Windows 将本轮计划复制到三台主机。示例主机名需替换为已核实的 SSH 别名。每份 ACL 的实验键必须包含此次 UUID。若角色与旧实验共用 MQTT 客户端身份，禁止同时连接同一 Broker。

~~~powershell
foreach ($node in 'pi4-mobile','pi4-fixed','pi3-observer') {
  scp "$dir/plan.toml" "${node}:.local/state/ofn-ground/$run.toml"
}
~~~

## 4. 按角色启动

在固定 Pi 4B-2 独立终端使用综合手册准备的本轮配置，核实监听地址为私网、证书和 ACL 路径为绝对路径。启动后保留该终端。

~~~sh
mosquitto -c "$HOME/.local/share/ofn-phase75-lab/mosquitto.conf" -v
~~~

在三台 Pi 设置上述变量后分别定义同一个函数。只读验证失败先排查，不关闭 TLS。preflight 成功应显示 PASS，run 使用独立目录，已存在会拒绝覆盖。

~~~sh
run_ground_role() {
  ROLE="$1"
  "$PY" -B "$BUNDLE/scripts/phase75_bench.py" preflight --plan "$PLAN" \
    --role "$ROLE" --bundle "$BUNDLE" --certs "$CERTS" --state "$STATE" --physical-lan || return 1
  "$PY" -B "$BUNDLE/scripts/phase75_bench.py" run --plan "$PLAN" \
    --role "$ROLE" --bundle "$BUNDLE" --certs "$CERTS" --state "$STATE" \
    --physical-lan --tcp-diagnostic || return 1
  "$PY" -B "$BUNDLE/scripts/phase75_bench.py" validate --report "$STATE/$RUN/$ROLE/report.json"
}
~~~

| 时序 | 位置 | 执行命令 | 检查 |
|---|---|---|---|
| 1 | Pi 4B-2 固定站，新终端 | run_ground_role receiver-a | 另一个终端确认本轮 receiver-a/ready |
| 2 | Pi 3B 观测站 | run_ground_role receiver-b | 确认 receiver-b/ready |
| 3 | Pi 4B-1 车内 | run_ground_role publisher | 两站就绪后在预留时间内启动，等待报告落盘 |
| 4 | 两个接收站 | 等待进程自然结束 | 校验结果、report.json 和 receipts.sqlite |

例如在另一终端重新设置 STATE、RUN 后执行 test -f "$STATE/$RUN/receiver-a/ready"。报告状态 OBSERVED 表示取得记录，接收完整性仍需三方核账。TCP 建连诊断不等同于消息 RTT。手工中断仅停止本轮前台进程，保留 SQLite 和不完整报告。不要重启整板、清库或停止长测。

## 5. 移动试验与记录

1. G01 静止记录安装方式、接收器 ID、频段、距地高度（米）、环境、开始结束 UTC 与本地时钟状态。独立记录器保留带校验和的原始 NMEA。没有 GNSS 则只保留通信证据，不填模拟位置。
2. G02–G06 由乘员启动观察，先确认供电和固定，再由驾驶员独立驾驶。保留设备实际提供的速度、高度基准、定位质量和网络计数。GGA 本身不提供地速、C/N0 或完整日期。需要这些字段时用授权的其他日志或统一 JSON。每个设备、频段或安装条件变化均新建会话。
3. G07 仅在安全停车时进行，可暂时退出专用测试订阅进程，记录人工起止、受影响的会话和退出原因，恢复时新建 UUID。此操作仅验证观测服务不可用。若测试实际网络中断，使用隔离台架、非远程管理接口，人工记录停用及恢复时间，不改公共路由或干扰长测。没有中断证据时保持未知。
4. G08–G10 摄像头可选。先停稳，检查 v4l2-ctl --list-devices 和 v4l2-ctl --device=/dev/video0 --list-formats-ext，核实设备路径和权限。用已有独立媒体服务或下例记录本地短片，按实际支持的格式调整。同步记录 CPU、温度、文件增长及录像原始时钟。未核实时不要给视频添加跨源锚点。

~~~sh
ffmpeg -nostdin -n -f v4l2 -i /dev/video0 -t 30 -an -c:v libvpx "$STATE/$RUN.webm"
sha256sum "$STATE/$RUN.webm"
~~~

5. G11–G14 用以下导入步骤验证地图、统计、文件和第三方历史记录。G15 长时间试验另按 [硬件验收](phase-07-hardware-bench.md)执行。当前 LAN 工具每轮接收最多 300 秒，长测应分卷保留，不能把短轮次拼成连续运行证明。

## 6. 收集、转换与复核

在 Windows 原 PowerShell 会话运行。先导入三份原始 report.json 到 Communication Quality 的物理台架归档，核对总数、会话、重复和缺失。保留原件及文件哈希。转换只摘取连接变化和末次账本计数，不能虚构每个包的时间、温度或位置。

~~~powershell
scp "pi4-mobile:.local/state/ofn-ground/$run/publisher/report.json" "$dir/publisher.json"
scp "pi4-fixed:.local/state/ofn-ground/$run/receiver-a/report.json" "$dir/receiver-a.json"
scp "pi3-observer:.local/state/ofn-ground/$run/receiver-b/report.json" "$dir/receiver-b.json"
Get-FileHash "$dir/*.json" -Algorithm SHA256
~~~

用 UTF-8 无 BOM 编辑各角色 setup.json。固定两站 kind 改为 STATIC_BENCH，车内选 GROUND_MOBILE_OBSERVATION。逐份填 environment、mounting、observation_height_m，文本用简短无个人信息的标签。bench 命令从报告取硬件、时间、版本和证据类别。gga 副本须另填 hardware、git_commit、build_id、带偏移的 started_at 和 ended_at 以及 evidence_scope（实机只读传感器填 PHYSICAL_SENSOR_OBSERVATION）。可填 gnss_id、band、vertical_datum。不要猜测缺失的测量条件。资料不足时选择 RECORDED_DATA 并保留缺失，不能认定实机通过。

可在云端 Linux 工作区或 Windows 的 WSL 检出同一提交。将本轮只读文件放入独立目录，安装 uv 和 Python 3.12，使用以下命令。若使用 WSL，将 E 指向对应的 /mnt/c/Users/.../ofn-ground/UUID。原始录像与信号记录按授权分别保存。

~~~sh
export E="$HOME/ofn-ground/替换为本轮UUID"
for role in publisher receiver-a receiver-b; do
  uv run --locked --all-packages python scripts/ground_import.py bench \
    "$E/$role-setup.json" "$E/$role.json" "$E/$role-review.json"
done
# 可选，仅在拥有原始记录时运行
uv run --locked --all-packages python scripts/ground_import.py gga \
  "$E/gga-setup.json" "$E/receiver.nmea" "$E/gga-review.json"
~~~

成功时输出实验 UUID、会话 UUID、行数及输出 SHA-256。文件已存在会拒绝覆盖。GGA 遇校验错误或无时间会拒绝转换，跨午夜、重启或超过配额请在原件副本上按连续时段分卷，保留原件和切分记录。将各 review.json 导入 Flight Review。按实验 UUID 筛选，主选 GNSS 会话，勾选接收站比较。未提供坐标的站点不会出现在地图，不同设备之间不自动对时。

## 7. 结束和故障排查

- 收齐文件后仅在本轮独立 Mosquitto 终端按 Ctrl+C。先关闭文件写入再正常关机。保留计划、收据、日志、原件和导出清单。系统有正在运行的其他验收任务时保持开机。
- 证书失败核对私有 DNS、时钟、证书期限、目录权限和当前 UUID 的 ACL。无 ready 时确认独立身份、网络接口、端口与发布顺序。重试必须用新 UUID。
- 409 表示会话内容冲突、档案配额或已有计划。422 检查来源、安装条件、时间顺序和位置有效性。413 按记录切分。429 等当前导出结束后再试。503 先确认 Review 配置已启用。
- 报告不包含密码、证书私钥、令牌、个人信息或无关场所。地理记录本身也敏感，分享前人工检查所有文字、位置、时间和图像。所有结论限本次桌面与地面观测。
