# Phase 7.5 三节点局域网台架

| 设备 | 负载 | 台架身份 |
| --- | --- | --- |
| Pi 4B-1 | Standard Edge、本地温度合成发布、可选 UVC 诊断 | publisher / bench-pub |
| Pi 4B-2 | Standard Edge、独立实验 Mosquitto、接收账本 A | receiver-a / station-fixed-01 |
| Pi 3B | Lite Edge、接收账本 B | receiver-b / station-fixed-02 |
| Windows 11 | Dashboard、导入报告、Xbox 1708、只读日志检查 | 实验操作者 |
| 云端 | Center、PostgreSQL、历史归档、回放与可选 SITL | 隔离部署 |

Pi 4B-1 → 私有局域网 → Pi 4B-2 的实验 Broker → 接收账本 A（同机）、接收账本 B（通过局域网）。两个接收会话独立，各留一份账本。Broker、路由器和部分网络链路是共同故障点。合成温度样本来自实验脚本。另行运行 Edge，可选加载其摄像头或系统监测功能。

## 1. 检查并安装候选包

保留运行中的 Phase 7.2 服务、目录和采样文件。候选包使用独立安装前缀。无需重刷已正常工作的 64 位 Raspberry Pi OS Lite。每台板执行以下检查，预期架构为 aarch64，Pi 3B 和 Pi 4B 的型号分别与角色匹配。

~~~sh
uname -m
tr -d '\000' </proc/device-tree/model
cat /etc/os-release
ip -br link
df -h "$HOME"
python3.12 --version
~~~

从 GitHub Actions **Standalone Linux edge runtime** 的同一运行下载 ARM64 离线包。用 Edge 安装器核对 Git 提交、构建号和 SHA-256，并通过独立 Python 3.12 安装。校验清单中的签名状态为 UNSIGNED。

~~~sh
export BUNDLE="$HOME/Downloads/pi-arm64"
export PREFIX="$HOME/.local/share/ofn-phase75-edge"
export STATE="$HOME/.local/state/ofn-phase75"
umask 077
mkdir -p "$STATE"
(cd "$BUNDLE" && sha256sum -c SHA256SUMS)
python3.12 -B "$BUNDLE/scripts/edge_install.py" verify --bundle "$BUNDLE"
python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" install \
  --bundle "$BUNDLE" --features station
export PY="$PREFIX/current/bin/python"
"$PREFIX/current/bin/ofn-edge" --version
~~~

需要 Zenoh 时，用同一安装命令选择 zenoh 功能并另开实验 UUID。Pi 3B 无需安装 React、中心 API、PostgreSQL 或完整开发环境。若系统没有独立 Python 3.12，参考 [树莓派中文快速入门](raspberry-pi-quickstart.zh-CN.md)。

## 2. 准备实验身份和 Broker

由实验管理员在开发工作站生成本轮 UUID、实验 CA 和三份独立 mTLS 身份。从工作站 git 检出与构建清单一致的提交，执行：

~~~sh
umask 077
export LAB="$HOME/.local/share/ofn-phase75-lab"
mkdir -p "$LAB"
python3 -c 'from uuid import uuid4; print(uuid4())'
python3 -c 'from pathlib import Path; import sys; from scripts.bootstrap import provision; provision(Path(sys.argv[1]), "ofn-lab.lan", ["bench-pub", "station-fixed-01", "station-fixed-02"])' "$LAB/certs"
~~~

在路由器的私有 DNS 配置中，将 ofn-lab.lan 指向 Pi 4B-2 的私有 IPv4 地址。将本轮 CA 公钥及对应客户端的证书和私钥分发给各节点。每台节点可用独立 CERTS 目录，包含 ca.crt 与单个身份子目录中的 tls.crt、tls.key。由属主设置私钥权限为 0600。Broker 只需要 CA 公钥和服务端证书与私钥。此生成工具使用临时 CA 私钥。需要重新发证时，请准备独立的新实验身份。

在 Pi 4B-2 安装可用的 Mosquitto 可执行程序。使用普通用户和未占用的端口运行本轮实例。以下模板中的目录、私有 IPv4 和 UUID 需要替换。ACL 只允许实验键的发布与接收。

~~~text
listener 8883 PRIVATE_LAN_IPV4
allow_anonymous false
require_certificate true
use_identity_as_username true
cafile /absolute/path/certs/ca.crt
certfile /absolute/path/certs/ofn-lab.lan/tls.crt
keyfile /absolute/path/certs/ofn-lab.lan/tls.key
acl_file /absolute/path/phase75.acl
persistence false
~~~

~~~text
user bench-pub
topic write ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
user station-fixed-01
topic read ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
user station-fixed-02
topic read ofn/lab/phase05/phase74/RUN_UUID/synthetic-temperature
~~~

~~~sh
mosquitto -c "$HOME/.local/share/ofn-phase75-lab/mosquitto.conf" -v
~~~

启动后预期日志显示监听配置中的私有地址和端口。如果端口被占用，为本轮选择未占用的端口并同步修改三份计划。证书失败时检查 DNS 名、CA、证书有效期及私钥权限。保持 TLS 校验。Zenoh 使用本轮独立 UUID、同一三角色和实验键范围，按 [Phase 7.4 Zenoh Router 配置](phase-07-4-network-bench.zh-CN.md) 准备 mTLS 和默认拒绝规则。

## 3. 配置并启动三节点

每台 Pi 把包内 configs/bench/phase-07-5.toml 复制到独立实验目录。三份计划使用相同 UUID、协议、地址、端口、发布时长、接收时长和频率。每个角色的接口改为本机实际接口。先在 Pi 4B-2 和 Pi 3B 启动接收，确认各自的 ready 文件，再在 Pi 4B-1 启动发布。预留接收时长余量，默认发布 30 秒、接收 90 秒。首次从 10 Hz 开始。

~~~sh
export CERTS="$HOME/.local/share/ofn-phase75-lab/certs"
export PLAN="$STATE/phase-07-5.toml"
test ! -e "$PLAN" && cp "$BUNDLE/configs/bench/phase-07-5.toml" "$PLAN"
# 编辑 PLAN，将全零 UUID 替换为本轮 UUID 并核对本机网络接口。
# Pi 4B-1 使用 publisher；Pi 4B-2 使用 receiver-a；Pi 3B 使用 receiver-b。
export ROLE=receiver-b
"$PY" -B "$BUNDLE/scripts/phase75_bench.py" preflight --plan "$PLAN" \
  --role "$ROLE" --bundle "$BUNDLE" --certs "$CERTS" --state "$STATE" --physical-lan
"$PY" -B "$BUNDLE/scripts/phase75_bench.py" run --plan "$PLAN" \
  --role "$ROLE" --bundle "$BUNDLE" --certs "$CERTS" --state "$STATE" \
  --physical-lan --tcp-diagnostic
~~~

预检成功会返回 PASS、构建信息和角色。若出现安装收据不匹配，请确认 PY 指向同一候选包的独立前缀。若没有 ready 文件，核对计划 UUID、端口、Broker 日志和证书分发。TCP 连接诊断可采集三次本机单调时钟测得的连接耗时，包含地址解析和 TCP 握手。MQTT/Zenoh RTT 与跨节点单向时延保持 UNKNOWN。

如需后台运行，可用 systemd-run --user --unit="ofn75-$RUN-$ROLE" 执行同一条 run 命令，其中 RUN 是当前 UUID。用 journalctl --user -u "ofn75-$RUN-$ROLE" 查看日志。用 systemctl --user stop "ofn75-$RUN-$ROLE" 停止当前单元。发布和接收正常结束会生成报告；手动中断保留已写入的 SQLite，可能没有最终报告。避免复用已有实验目录，重做时生成新 UUID。

Edge Runtime 可按独立前缀和状态目录运行。Pi 3B 使用 Lite，Pi 4B 使用 Standard。其长测、配置生成及 systemd 用户服务沿用 [验收手册](phase-07-hardware-bench.md)。台架接收脚本和 Edge 联网 Station Service 分别计入验收。

## 4. 导出、导入和检查报告

每台节点保留 STATE / RUN / ROLE 下的 report.json、receipts.sqlite（接收节点）、ready 文件及本轮服务日志。向实验操作者提交三份 report.json。只在证据审查需要时提供脱敏日志和原始接收库。不要把证书、私钥或系统账户数据放入报表目录。

先在本机验证报告格式和原始文件摘要。

~~~sh
"$PY" -B "$BUNDLE/scripts/phase75_bench.py" validate --report "$STATE/$RUN/$ROLE/report.json"
~~~

在独立的云端中心部署执行 `make review`，启用持久化历史归档。用操作员身份打开 Communication Quality → 台架报告 → 导入报告，分别提交三份文件。以相同 UUID 选择实验、节点和「打开台架回放」。同一原始文件重复导入会显示已归档。相同角色或身份的异版报告会被拒绝。可用普通查看者检查已归档报告。未验证时钟的日志各保留本机时间，并在 Flight Review 显示为未同步。若关联为 UNKNOWN，检查采集窗口、发布会话、构建、协议和接收库完整性。已接受但账本未见表示应用层证据缺口。队列溢出、采集窗口和连接状态需要共同解释。

## 5. 外设与持续实验

在 Pi 4B 使用现有 UVC 检查工具和独立媒体通道，记录重新插拔前后的设备枚举、实际帧率、格式及录制摘要。没有摄像头报告时保持 NOT_RUN。Windows 上按 [Xbox 1708 操作说明](xbox-1708-acceptance.zh-CN.md) 分别记录 USB 和蓝牙人工操作结果。Mission Planner 使用已有的 [Windows 人工验收](mission-planner-acceptance.md)。

先审阅 30 秒报告及 SQLite 增量，再按 [24／72 小时验收](phase-07-hardware-bench.md) 独立安排持续运行。在资源报告中注明 MQTT、Edge、摄像头和媒体服务各自是否启用。原有 Phase 7.2 长测可继续运行。

## 6. 停止、升级和回滚

等待三个节点生成报告后停止实验 Broker 前台进程（Ctrl+C）或其本轮用户单元。升级时停止这个独立安装前缀关联的进程，使用同一 PREFIX 安装新候选包，确认 Edge 版本、构建和软件包摘要。回滚使用：

~~~sh
python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" status
python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" rollback
~~~

只在需要时对本轮独立前缀卸载。报告、证书及持久化数据独立保留。
