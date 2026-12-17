# 0.8.0 标准部署

[安装及维护入口](edge-install-quickstart.zh-CN.md) · [旧版迁移](edge-legacy-migration.zh-CN.md)

运行 `ofn-edge bench status`、`ofn-edge bench report` 和 `ofn-edge bench export`，在验收中心复核 dashboard.json。保留本地原件，核对设备、时间和构建。

---

以下仅供旧版历史复核，不适用于新安装。

# Phase 7.7 三节点静态台架与验收
> [0.8.0 单包入口](edge-install-quickstart.zh-CN.md)。下文保留旧版路径与操作记录。不要对长测设备执行维护。

> 0.7.8 请先使用[统一发布索引](edge-release-management.zh-CN.md)和[本地安装更新手册](edge-update-client.zh-CN.md)。以下旧版本和制品名称只用于历史复核。不要中断进行中的实验。

仅使用获准的桌面台架。三块板正在跑旧版长测时不要升级、重启服务或追加负载。等本轮结束并保全原始证据，再安排独立窗口。已有 Raspberry Pi OS Lite 64-bit 无需重刷。没有 GNSS 或飞控也可以完成基础轮。禁止接入车辆控制、执行器或下发任务。

## 1. 准备独立目录

Windows 操作员先用 PowerShell 执行 [guid]::NewGuid().ToString()，为三台板和本轮 Windows 记录分配同一个 RUN。另一次试验或更换构建请换编号。每台板运行命令前核对主机。不要复制另一台的目录、证书或服务收据。

| 机器 | 本机执行的变量赋值 | 用途 |
|---|---|---|
| Pi 4B-1 | NODE=pi4-mobile PRESET=standard ROLE=vehicle-station REF=4B | 资源、可选静态 GNSS、桌面摄像头 |
| Pi 4B-2 | NODE=pi4-fixed PRESET=standard ROLE=fixed-station REF=4B | 固定主机、实验 Broker、接收 A |
| Pi 3B | NODE=pi3-observer PRESET=lite ROLE=fixed-station REF=3B | 独立接收 B、轻量存储 |
| Windows | 浏览器、独立原件库 | 清单、第三方历史复核、Xbox 手柄 |
| 独立中心 | Python API 和 Dashboard | 只读回放、跨卷统计和导出 |

接收 A、B 各有独立进程及 SQLite，共用路由器和 Broker。接收数不证明有两条物理链路。先记录板型、系统、供电、安装高度、磁盘余量和网卡名称。每台保留原设备和旧服务。

从本轮 Standalone Linux edge runtime 成功执行页下载 ofn-edge-arm64，解压到新的目录。只取其中 pi-arm64 子目录，不能选整个制品根目录。AMD64 选对应 pi-amd64，仅用于 Linux 软件检查。核对 [研发记录](../reviews/phase-07-7-review.md) 中的提交和外层制品摘要。Windows 可用 Get-FileHash .\ofn-edge-arm64.zip -Algorithm SHA256。再按[首次安装](raspberry-pi-quickstart.zh-CN.md)准备普通用户独立 Python 3.12。不要修改系统 Python。

以下命令使用 Bash，先执行表中本机那一行赋值，再逐段运行，任何失败先停止。

~~~bash
umask 077
export RUN='替换为实际共同UUID'
export BUNDLE="$HOME/Downloads/ofn-edge-arm64/pi-arm64"
export BASE="$HOME/.local/state/ofn77/$RUN-$NODE"
export PREFIX="$HOME/.local/share/ofn77-$NODE"
export STATE="$BASE/runtime" CFG="$BASE/profile.toml" R="$BASE/capture"
export PROGRAM="$PREFIX/current/bin/ofn-edge" PY="$PREFIX/current/bin/python"
export UNIT="ofn77-$NODE.service"
uname -m
tr -d '\0' </proc/device-tree/model
python3.12 --version
df -h "$HOME"
ip -br link
test ! -e "$BASE" && mkdir -p "$BASE"
(cd "$BUNDLE" && sha256sum -c SHA256SUMS)
install77() { python3.12 -B "$BUNDLE/scripts/edge_install.py" --prefix "$PREFIX" "$@"; }
install77 verify --bundle "$BUNDLE"
~~~

预期 aarch64、所有文件 OK、stage 7.7、Git 与 CI 一致、UNSIGNED。SHA-256 不证明签发者身份。若已安装此候选，只核对 status，跳过 install。

~~~bash
python3.12 -B "$BUNDLE/scripts/edge_pi_config.py" --preset "$PRESET" --role "$ROLE" --id "$NODE" --state "$STATE" --output "$CFG"
install77 --config "$CFG" install --bundle "$BUNDLE" --features station
install77 status
install77 --config "$CFG" preflight --bundle "$BUNDLE" --program "$PROGRAM" --storage "$STATE"
"$PROGRAM" --config "$CFG" validate
"$PROGRAM" --config "$CFG" run --samples 2
~~~

配置验证通过，检查安装收据、设备身份、磁盘和内存。安装 station 依赖不会启动联网 Station Agent。诊断端口如已占用，不要停旧服务，重新安排实验。下列命令仅在独立、无空格的标准家目录中生成新用户单元，禁止覆盖已有同名单元。

~~~bash
mkdir -p "$HOME/.config/systemd/user"
unit_file="$HOME/.config/systemd/user/$UNIT"
( set -C
  sed -e "s|%h/.local/share/openfieldnet-edge|$PREFIX|g" -e "s|%h/.config/openfieldnet/edge.toml|$CFG|g" "$BUNDLE/deployments/systemd/ofn-edge.service" > "$unit_file"
) && systemctl --user daemon-reload && systemctl --user start "$UNIT"
systemctl --user status "$UNIT"
journalctl --user -u "$UNIT" -n 30
~~~

应为 active，未反复重启。保持用户登录与供电，确认退出 SSH 的影响后再开始长测。若同名文件存在先人工复核其配置路径，禁止继续套用旧配置。

## 2. 先静态记录，再联网

各板分别运行。先在空闲板上做短试，正式轮换新 RUN 和目录。若保持同一服务用于下一轮，仍使用已经验证的 CFG 和 STATE，不重新生成同名单元。

~~~bash
record_ground() { "$PY" -B "$BUNDLE/scripts/ground_recorder.py" "$R" "$@"; }
record_ground create "$RUN" "$NODE"
record_ground check
record_ground start --seconds 185 --interval 1 --segment-samples 60 --clock system
~~~

正常有 185 个采样、4 卷。计划按本机单调时间推进。诊断命令不可用时记录 UNKNOWN 或 UNAVAILABLE。CPU 为记录器进程，RSS 为峰值，温度取实际传感器。读取出现错误、漏槽或中止要保留原因。另一个终端按需重新定义变量和函数，用 record_ground note '静态检查' 记事件、record_ground stop 提前结束本轮，不能据此证明足时。时钟 T1–T6 与 Windows 命令见[固定台架](time-reference-bench.zh-CN.md)。保留 UTC、原始时钟、启动会话、偏差和测量误差。没有可信依据不得将误差填零。

- 4B-1 选配独占只读串口。在新目录用 start 的 --nmea /dev/ttyUSB0 参数替代上面的普通轮次，仅在确认设备路径和权限后执行。每轮最多读取 4096 字节，不保证连续采集。完整原件使用独立记录器。摄像头按[桌面手册](phase-07-7-camera.zh-CN.md)另测。
- 4B-2 先启私有 TLS Broker 和 receiver-a。3B 再启动 receiver-b。两份 ready 就绪后 4B-1 再启动 publisher。严格按[三机 LAN 手册](phase-07-5-integrated-bench.zh-CN.md)逐台准备实验 CA、ACL、私有地址、接口名和身份，使用本轮 BUNDLE、RUN。另设 LAN 状态目录，勿与运行库共用。网络报告在 Communication Quality 分别导入，合成载荷标记 PHYSICAL_LAN_SYNTHETIC_PAYLOAD。缺任一报告不判完整。
- 保证静态测试成功后才考虑授权车载试验，驾驶员独立驾驶，乘员操作设备。软件不修改任何授时设置，不向硬件发控制消息。

## 3. 封存与历史导入

确认 start 进程已退出。中断时保留整个目录包括 WAL、SHM、部分卷及 pending 文件。先 check，确认未运行才 seal。封存拒绝或摘要不符时另存调查副本，禁止删标志强行续写。缺测及异常尾卷不算成功。容量上限为 72 小时、29 万计划槽、30 万事件、512 卷和 2 GiB 证据。给工作副本、SQLite、导出和 ZIP 分别预留空间。

~~~bash
record_ground check
# 可选，文件已停止写入且获授权后才执行，例如 record_ground attach camera.webm /实际路径/desk.webm
record_ground seal && record_ground verify
( set -C; record_ground inspect > "$BASE/inspect.json" )
record_ground pack "$BASE/source.zip"
"$PY" -B "$BUNDLE/scripts/ground_recorder.py" "$BASE/source.zip" verify
sha256sum "$BASE/source.zip"
SETUP="$BASE/setup.json"
cp -n "$BUNDLE/configs/bench/ground-setup.json" "$SETUP"
~~~

编辑 SETUP，静态选 STATIC_BENCH，真实资源观测选 PHYSICAL_SENSOR_OBSERVATION。按实填写 experiment、hardware、environment、mounting、observation_height_m、git_commit、build_id、带时区的 started_at 和 ended_at。具体 GNSS、接口和飞控日志要求见[采集手册第 5 节](phase-07-6-data-recorder.zh-CN.md)。不要上传私钥、令牌、未脱敏位置或人像。

~~~bash
"$PY" -B "$BUNDLE/scripts/ground_import.py" recorder "$SETUP" "$R" "$BASE/volumes"
~~~

在独立中心代码目录执行 make demo 后 make review，或按摄像头手册组合部署。操作员登录 Flight Review → Ground Test Review，分批选 volumes 中以 UUID 命名的 JSON 文件，不选 index.json。核对重复数、缺卷、来源和样本数。在回放来源选 Series，测试跨卷播放、间断、分页、区间和 ZIP 内 SHA256SUMS。按设备及重启会话独立查看。原始 ZIP 不直接上传。视频单独导入。

## 4. 板卡长测与硬件验收中心

各板按 [Level 0–4](phase-07-hardware-bench.md)执行。先确认候选、所有必需数据库和当前服务均为本轮实例，保持自己的参数。时长不达标、异常退出或缺测要保留原始结果。

~~~bash
bench77() { "$PY" -B "$BUNDLE/scripts/edge_pi_bench.py" --reference "$REF" --bundle "$BUNDLE" --config "$CFG" --program "$PROGRAM" --storage "$STATE" "$@"; }
bench77 --level 0 --output "$BASE/l0.jsonl"
bench77 --level 1 --unit edge="$UNIT" --output "$BASE/l1.jsonl"
bench77 --level 3 --unit edge="$UNIT" --interval 15 --output "$BASE/l3.jsonl"
# 以下命令只在已批准且无人占用的独立长测窗口执行
bench77 --level 4 --unit edge="$UNIT" --interval 60 --output "$BASE/l4.jsonl"
"$PY" -B "$BUNDLE/scripts/edge_pi_bench.py" --reference "$REF" --bundle "$BUNDLE" --config "$CFG" --import-report "$BASE/l4.jsonl" --output "$BASE/reviewed.json"
~~~

3B 要求 24 小时、150 MB Agent RSS 和 350 MB 独立核心 cgroup 合计上限。4B 要求 72 小时。未启用额外服务时没有媒体、Broker 或独立站点负载结论。不要将旧候选报告绑定到新轮次。

Windows 在 Ground Test Monitor 输入 RUN，在 Hardware Acceptance Center 选择对应角色，分别导入 PREFIX/current/openfieldnet-build.json、inspect.json 和 reviewed.json。摄像头、各机时钟、Xbox USB、蓝牙及第三方软件另交人工复核 JSON。下载实验清单，核对报告 SHA-256、缺项和状态。每个角色每类只接收一份不可变证据，正式提交前先检查实验和角色。收据和长测摘要的角色绑定由操作员确认。保留原件和人工签核记录。

~~~json
{"experiment":"替换为同轮UUID","device":"windows","kind":"xbox-usb","scope":"PHYSICAL_MANUAL","method":"win11-chrome","source_sha256":"替换为独立原件64位小写摘要","status":"NOT_RUN"}
~~~

每项单独生成原件，kind 还可为 xbox-bluetooth、mission-planner、qgroundcontrol、camera（pi4-mobile）及 clock（四台分别提交）。clock 只有独立测量证据可填 uncertainty_s 秒，缺少误差上界时即便服务报告同步仍受阻。方法字段用短英文编号，原件记录有效区间、来源、偏差、环境和复核者。Windows 历史软件按[人工验收](phase-07-6-windows-review.zh-CN.md)，[Xbox 1708](xbox-1708-acceptance.zh-CN.md) 用 Micro USB 数据线和蓝牙分别测试两摇杆、扳机、失焦清空与重连。不能用模拟输入代替。报告 FAIL 优先，缺证据保持 NOT_RUN 或 PARTIAL。哈希仅证明字节一致。

## 5. 停止和版本管理

结束本轮后收齐三台报告，再停止本轮单元。升级仅在维护窗口，将 NEXT 指向已核验的新候选目录。先保存原配置、Python 收据和数据库备份。升级后重复预检和短测，若失败退回上一个已安装版本。卸载仅在确定不再需要本轮程序时执行 install77 uninstall，保留状态和证据，勿删除其他服务或数据。

~~~bash
systemctl --user stop "$UNIT"
install77 verify --bundle "$NEXT"
install77 --config "$CFG" install --bundle "$NEXT" --features station
install77 status
# 仅需退回且有上一版本时，手动执行下一行去掉注释
# install77 --config "$CFG" rollback
systemctl --user start "$UNIT"
~~~
