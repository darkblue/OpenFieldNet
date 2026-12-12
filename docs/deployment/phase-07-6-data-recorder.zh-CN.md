# Phase 7.6 地面证据记录与导入

仅在获准的桌面或地面试验中使用。先停车完成静态基准。驾驶员只负责驾驶，乘员负责设备。单人试验只做静态部分。若板卡仍在跑 24/72 小时验收，保留服务、资源预算和数据目录，等验收结束再加负载。无需重刷系统。不要向车辆或飞控写入任何内容。可选飞控保持未解锁，无电机、电调、桨和车辆接口，仅接收由厂商工具提前导出的授权文件。

## 台架与配置

| 位置 | 本轮设备标识 | 工作 |
|---|---|---|
| 移动 Pi 4B-1 | pi4-mobile | Standard，资源记录，选配静态 GNSS 和独立摄像头 |
| 固定 Pi 4B-2 | pi4-fixed | Standard，私有 Broker、接收 A、SQLite 和资源记录 |
| Pi 3B | pi3-observer | Lite，接收 B、SQLite 和资源记录，不安装视频服务 |
| Windows | 操作席 | 保存原件和摘要，浏览器查看历史，人工复核 |
| 云端 | 隔离 Review | 经授权的分卷、主题分析、导出和回放 |

固定设备并检查散热、供电余量、USB 负荷及线缆走向，远离踏板、视线和气囊。用 [车载试验手册第 1 至 5 节](phase-07-5-ground-mobility-test.zh-CN.md)核对供电图、实验 CA、三份不同的身份、私有监听地址、网络接口、ACL 和启动次序。不要关闭 TLS 校验。移动与静态试验使用不同 UUID。A 与 B 共享路由器及 Broker，分别计数，不代表两条独立无线链路。

## 1. 三台 Pi 分别准备独立前缀

使用 Raspberry Pi OS Lite 64-bit 和独立 Python 3.12，按[首次安装手册](raspberry-pi-quickstart.zh-CN.md)准备解释器。从[本轮原生构建](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130967)选择 ARM64 离线包，确认工作流成功、提交与预期一致，解压到新目录，BUNDLE 指向含 SHA256SUMS 的目录。SHA-256 只核对完整性，候选包为 UNSIGNED。

~~~sh
umask 077
uname -m
cat /etc/os-release
python3.12 --version
ip -br link
df -h "$HOME"
export BUNDLE="$HOME/Downloads/ofn76-arm64"
export PREFIX="$HOME/.local/share/ofn76-edge"
(cd "$BUNDLE" && sha256sum -c SHA256SUMS) &&
python3.12 -B "$BUNDLE/scripts/edge_install.py" verify --bundle "$BUNDLE"
~~~

应为 aarch64，逐项 OK。核对清单中的构建号、提交和阶段，任何不符先停止。仅在本轮前缀尚未安装相同版本时运行安装。

~~~sh
python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" install --bundle "$BUNDLE" --features station
python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" status
export PY="$PREFIX/current/bin/python"
"$PY" -B "$BUNDLE/scripts/ground_recorder.py" --help
~~~

station 选择离线依赖，独立记录器不启动联网 Station Agent。后续升级用新包重复核验、安装和 status。有两个版本才可用相同前缀执行 rollback。保留本轮对应的脚本及安装收据，不混用版本。卸载参见首次安装手册，仅操作本轮独立前缀。

## 2. 建立同一实验的三个独立目录

在 Windows PowerShell 生成一次 UUID，复制到每块板的 RUN。每台使用表中相应 NODE。以下示例为移动板，固定板和轻量板分别替换为 pi4-fixed、pi3-observer。

~~~powershell
$run = [guid]::NewGuid().ToString()
$run
~~~

~~~sh
export RUN='替换成本轮UUID'
export NODE=pi4-mobile
export BASE="$HOME/.local/state/ofn76"
mkdir -p "$BASE"
export R="$BASE/$RUN-$NODE"
record_ground() { "$PY" -B "$BUNDLE/scripts/ground_recorder.py" "$R" "$@"; }
record_ground create "$RUN" "$NODE"
record_ground check
~~~

确认 journal_ok 为 true、unclean_exit 为 false、空间足够。设备枚举不代表有权限读取。已有同名目录会拒绝创建，请勿移走或覆盖。保存 NODE、RUN、脚本版本、系统型号、安装高度与条件。第二个终端需要重新设置环境变量和函数，跳过 create。

## 3. 记录与停止

三台先各跑一分钟软件检查。每次 start 使用新的采集目录。正式轮次另取 RUN 并重新创建。记录器默认仅采集本机资源、接口计数及诊断，不依赖中心。

~~~sh
record_ground start --seconds 60 --interval 1 --clock system
~~~

移动板若已有获准使用的独立 NMEA 字符设备，先确认没有其他进程占用。以下是替代上一条 start 的示例，仅在停车静态台架使用。路径按实际设备选择，不自动设置串口参数，不跟随符号链接。

~~~sh
ls -l /dev/ttyUSB0
test -r /dev/ttyUSB0 && record_ground start --seconds 300 --interval 0.25 --clock local --nmea /dev/ttyUSB0
~~~

每轮读取最多 4096 字节，不能保证高频无丢失。需完整连续原件时优先使用厂商支持的独立记录器，结束后用 attach。录像与资源采集独立运行，先核实 v4l2-ctl 枚举及格式，再按车载手册第 5 节保存本地授权短片。仅在停车时操作设备。文件应在 R 外，保留录像原始时钟。联网试验在其他终端沿用车载手册的 PLAN、STATE、CERTS 和相同 RUN，PY 和 BUNDLE 使用本轮版本。依次启动固定 Broker、receiver-a、receiver-b，两个 ready 文件出现后启动 publisher。每份 report.json 独立核对，接口累计字节包括后台流量。

在另一终端可追加简短公开标注或提前结束当前记录。正常运行至指定时长也会停止。不要停止系统服务。

~~~sh
record_ground note '停车检查'
record_ground stop
~~~

等待 start 进程退出，再执行 check。异常退出时先保存整个目录，包括 WAL 和 SHM。只有在确认进程已退出后检查。unclean_exit 为 true 时封存会记录异常，不能据此证明连续运行。出现 partial_files、完整性失败或未完成封存时保留目录和原件，另开新目录重新整理，禁止删除标志后续写。每目录最多 30 万条事件，计划采样不超过 29 万次且不超过 72 小时。目录证据上限 2 GiB，另预留事件导出、压包副本及至少 64 MiB 空间。

## 4. 附件、封存与校验

附件仅选已有文件，逐条执行。直接采集了 nmea.txt 不再重复附加。可用名为 nmea.txt、flight.bin、flight.ulg、flight.tlog、camera.webm、camera.mp4、bench.json。长录像按独立媒体策略保留，超过配额不塞入 ZIP。

~~~sh
record_ground check
record_ground attach nmea.txt "$HOME/authorized/receiver.nmea"
record_ground attach flight.bin "$HOME/authorized/flight.bin"
record_ground attach camera.webm "$HOME/authorized/desk.webm"
record_ground attach bench.json "$STATE/$RUN/receiver-a/report.json"
~~~

最后一行仅用于固定接收 A，其余板替换角色名。无附件也可封存。

~~~sh
record_ground seal && record_ground verify &&
record_ground pack "$R.zip" &&
"$PY" -B "$BUNDLE/scripts/ground_recorder.py" "$R.zip" verify
sha256sum "$R.zip"
~~~

封存后以 manifest.json 校验 events.jsonl、experiment.json 和附件。ZIP 仅用于移交，不含在线数据库。核对接收端 Get-FileHash 与原始 SHA-256，保留原件，切勿将含位置、人脸、令牌、私钥或设备隐私的内容提交到 Git。只向授权位置移交。校验不证明记录来自真实设备。

## 5. 转换与查看

转换器读取已验证的封存目录，不能把 ZIP 直接交给 Dashboard。可直接在 Pi 执行，或在受信 Linux 工作区复制封存目录并重新 verify。使用包内模板，每个节点一份。

~~~sh
export SETUP="$BASE/$RUN-$NODE-setup.json"
cp -n "$BUNDLE/configs/bench/ground-setup.json" "$SETUP"
~~~

用 UTF-8 编辑 SETUP。填 experiment、hardware、environment、mounting、observation_height_m、git_commit、build_id、带时区的 started_at 与 ended_at。固定板选 STATIC_BENCH，移动选 GROUND_MOBILE_OBSERVATION。设备实际观测填 PHYSICAL_SENSOR_OBSERVATION，局域网合成载荷单独采用 PHYSICAL_LAN_SYNTHETIC_PAYLOAD。按实填写 network_interface，如 wlan0。GNSS 另记 gnss_id、band、vertical_datum，未提供的可选字段省略。只有历史文件且无法证实硬件时用 RECORDED_DATA，不编造缺失的元数据。

~~~sh
convert_ground() { "$PY" -B "$BUNDLE/scripts/ground_import.py" "$@"; }
convert_ground recorder "$SETUP" "$R" "$R-resources"
test ! -s "$R/nmea.txt" || convert_ground nmea "$SETUP" "$R/nmea.txt" "$R-gnss"
test ! -s "$R/bench.json" || convert_ground bench "$SETUP" "$R/bench.json" "$R-network.json"
~~~

保留 index.json、audit.jsonl、分卷和转换配置。原始输入变化、目录已存在、行过长或配额超限会中止，缺 index.json 的输出不能视为完整转换。分卷按批次保留，禁止将多个目录下同名索引互相覆盖。

在私有开发环境运行 make demo 和 make review，用 make operator 的本地操作员登录。经人工审查后在 Flight Review → Ground Test Review 选择同批 UUID 命名的 JSON 分卷和单独的网络记录。不要选配置文件、清单或 audit.jsonl。确认导入数、重复数、分卷和原件摘要。三个原始 LAN 报告另在 Communication Quality 核账。飞控原件在 Log Review 单独导入，再从 Ground Test Review 选择归档日志和独立主题。历史录像通过独立媒体目录关联。

检查起止记录、缺口和无定位事件，点选地图与时间轴，比较各节点曲线和单位。Clock Quality 展示时钟来源，未同步只独立浏览。不要按文件名对齐录像。按分卷导出并复核摘要，见[导出指南](history-export.zh-CN.md)。地面信号记录仅供历史分析。
