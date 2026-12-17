# 0.8.0 标准部署

[安装及维护入口](edge-install-quickstart.zh-CN.md) · [旧版迁移](edge-legacy-migration.zh-CN.md)

从 `ofn-edge bench --level 0` 开始，逐级到 3。长测需要 `ofn-edge bench --level 4 --confirm-long`。通过 `ofn-edge bench report` 查看 dashboard.json，保留原始 JSONL 及 result.json。非参考板、云端和中断均不能作为通过证据。

---

以下仅供旧版历史复核，不适用于新安装。

# Phase 7.2 只读台架验收

先完成 [中文首次安装手册](raspberry-pi-quickstart.zh-CN.md)。Pi 3B 1 GB 选 Lite，Pi 4B 8 GB 选 Standard，Extended 留给后续可选负载。两台运行 Raspberry Pi OS Lite 64-bit 和同一 ARM64 候选。首轮先验证本地 Runtime、SQLite 和 systemd 用户服务，所有真实操作由项目负责人在隔离桌面台架执行。

| 级别 | 证据 |
| --- | --- |
| 0 | 参考板型号、可见和可用内存、系统、架构、权限、构建收据、候选摘要和配置。 |
| 1 | 已启动的实际进程、配置绑定、每个要求的 SQLite 库完整性。systemd 运行用 --unit。 |
| 2 | 明确请求的 USB 串口、普通 GNSS、UVC、USB SSD 或媒体源。可选设备按台架所有权选用。 |
| 3 | 300 秒短试。预检、全部必需库、写入进展、进程身份、重启、资源、采样完整性和所请求外设均进入总判定。 |
| 4 | Pi 3B 连续 24 小时、Pi 4B 连续 72 小时。和 Level 3 使用相同验收门槛，单独记录负载。 |

## 两台板的本地首次台架

保持首次安装时的 PY、BUNDLE、CFG、PROGRAM、STATE。Pi 3B 执行以下命令。

~~~sh
REF=3B
OUT="$HOME/ofn-results/pi3-lite-baseline"
mkdir -p "$OUT"
cd "$BUNDLE"
bench() {
  "$PY" -B scripts/edge_pi_bench.py --reference "$REF" --bundle "$BUNDLE" \
    --config "$CFG" --program "$PROGRAM" --storage "$STATE" "$@"
}
bench --level 0 --output "$OUT/l0.jsonl"
bench --level 1 --unit edge=ofn-edge.service --output "$OUT/l1.jsonl"
bench --level 2 --output "$OUT/l2-no-peripherals.jsonl"
bench --level 3 --unit edge=ofn-edge.service --interval 15 --output "$OUT/l3-300s.jsonl"
bench --level 4 --unit edge=ofn-edge.service --interval 60 --output "$OUT/l4-24h.jsonl"
~~~

Pi 4B 执行以下命令。

~~~sh
REF=4B
OUT="$HOME/ofn-results/pi4-standard-baseline"
mkdir -p "$OUT"
cd "$BUNDLE"
bench() {
  "$PY" -B scripts/edge_pi_bench.py --reference "$REF" --bundle "$BUNDLE" \
    --config "$CFG" --program "$PROGRAM" --storage "$STATE" "$@"
}
bench --level 0 --output "$OUT/l0.jsonl"
bench --level 1 --unit edge=ofn-edge.service --output "$OUT/l1.jsonl"
bench --level 2 --output "$OUT/l2-no-peripherals.jsonl"
bench --level 3 --unit edge=ofn-edge.service --interval 15 --output "$OUT/l3-300s.jsonl"
bench --level 4 --unit edge=ofn-edge.service --interval 60 --output "$OUT/l4-72h.jsonl"
~~~

Level 4 前先审阅 Level 0、1、3 的 Markdown。请在可保持的本地会话运行长期采样，防止 SSH 退出中断记录。缺测、时间不足、服务变更、必需数据库异常和预检失败都会阻止通过。没有外设时 Level 2 为 NOT_APPLICABLE。报告默认不会覆盖现有文件。通过之前，任何失败或中断均使用新文件名保留证据并重跑。

Pi 3B 的 Agent RSS 采样峰值目标为 150 MB，采样时所有被测核心服务的独立 cgroup 合计目标为 350 MB。检查 CPU、温度、磁盘增长、进程退出和 SQLite。预算是采集点峰值，采样间的尖峰可能遗漏。Pi 4B 暂以记录 RSS、CPU、温度和各数据库增长为主，分开保存基础、外设和媒体三轮数据。

## Pi 4B 可选外设、媒体和站点轮次

外设由管理员预先配置最低读取权限。按配置中的实际设备路径启用只读串口、static GNSS、UVC 和回环诊断。使用诊断令牌路径，报告不会包含令牌。挂载 USB SSD 后将 STATE 指向其实际状态目录，配置中的 storage.directory 也要匹配。在只读测试源准备好后运行以下示例。仅传入本轮实际启用的设备选项。

~~~sh
DIAG=http://127.0.0.1:8765
TOKEN_FILE="$HOME/.config/openfieldnet/diagnostics-token"
bench --level 2 --require-peripheral serial --require-peripheral gnss \
  --require-peripheral camera --diagnostics-url "$DIAG" --token-file "$TOKEN_FILE" \
  --output "$OUT/l2-usb-gnss-uvc.jsonl"
bench --level 2 --require-peripheral ssd --ssd /dev/sda1 --output "$OUT/l2-usb-ssd.jsonl"
~~~

先记录连接、无数据、有效数据、断开、重接。GNSS GGA 保留原有效性、卫星和 MSL，完整日期允许未知。RMC、GSA、GST 尚未接入。测试视频使用已知本地测试片或独立回环流，分别标记录制、RTSP 和模拟来源。要求媒体轮次时，指定被监测媒体进程及独立的应用层探测，后续仍需人工核对实际画面与视频时序。

~~~sh
bench --level 3 --unit edge=ofn-edge.service --container video=ofn-media --media video \
  --require-peripheral media --diagnostics-url "$DIAG" --token-file "$TOKEN_FILE" \
  --output "$OUT/l3-media.jsonl"
bench --level 4 --unit edge=ofn-edge.service --container video=ofn-media --media video \
  --require-peripheral media --diagnostics-url "$DIAG" --token-file "$TOKEN_FILE" \
  --output "$OUT/l4-72h-media.jsonl"
~~~

仅当 Phase 5.2 独立站已按部署文档注册、使用同一已核对安装的 Python 并在运行时，才增加 --unit station=ofn-edge-station.service --station station --database station=/实际站点状态目录/station.db。本站的网络和应用层注册另验。若实际有 Broker，可添加 --unit mqtt=对应用户单元 --broker mqtt，或用 --container 指向该容器。默认本地 Runtime 所带的 SQLite 会加入数据库要求；单独运行 Station 时只自动要求站点库。每个 --database 均为本轮必需项。使用任意其他本地 SQLite 库会因 schema 不符而失败。

## 报告导入

JSONL schema 2 保存候选版本、Git 提交、构建 ID、架构、Python、摘要、板型、配置摘要、服务角色、样本与维度。拷走 JSONL 和可选 Markdown，另行整理脱敏的日志和系统信息。导入需要同一候选目录及原配置摘要，可以在板上本地导入，避免传输含个人信息的配置。

~~~sh
"$PY" -B scripts/edge_pi_bench.py --reference "$REF" --bundle "$BUNDLE" --config "$CFG" \
  --import-report "$OUT/l3-300s.jsonl" --attachment summary="$OUT/l3-300s.md" \
  --output "$OUT/l3-reviewed.json"
~~~

可重复添加 --attachment，例如脱敏 systemd 日志、系统信息、外设记录。导入重算判定，校验板型、配置摘要、候选来源、服务重启、缺测、时长和各库状态。附属材料仅保留 SHA-256 与字节数，人工审阅内容。不要上传真实凭据、私钥、Wi-Fi 密码、GNSS 原始坐标或不必要的网络信息。基础 72 小时报告不能作为视频业务验收。

[安装手册](raspberry-pi-quickstart.zh-CN.md) · [报告和结果目录](../benchmarks/phase-07-2/README.md)
