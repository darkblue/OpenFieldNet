# 0.8.0 标准部署

[安装及维护入口](edge-install-quickstart.zh-CN.md) · [旧版迁移](edge-legacy-migration.zh-CN.md)

日常查询使用 `ofn-edge update status` 和 `ofn-edge update history`。维护窗口内在已核验新套件中运行 `bash install.sh upgrade --dry-run --unsigned-index "$PIN"`，核对清单再追加审批。保留原节点、功能集和路径。

---

以下仅供旧版历史复核，不适用于新安装。

# Edge 0.7.8 本地维护
> [0.8.0 单包入口](edge-install-quickstart.zh-CN.md)。下文保留旧版路径与操作记录。不要对长测设备执行维护。

统一入口为[候选和正式索引](edge-release-management.zh-CN.md)。所有历史制品链接只用于溯源。普通用户、Linux 64 位、独立 Python 3.12、OpenSSL 3。不要重刷系统或更改系统 Python。仅在设备无采集、录像、长测、数据库写入时安排维护。操作者负责核实外部采集器和其他用户进程，工具只能检查部分本机活动。

## 1. 准备

三块板用同一个 arm64 包。4B-1 设 NODE=pi4-mobile、standard、vehicle-station，4B-2 设 pi4-fixed、standard、fixed-station，3B 设 pi3-observer、lite、fixed-station。3B 无需安装媒体、中心或常驻更新服务。独立接收工具选 station 功能集，仅本地记录可选 core。Windows 负责核对 Actions 运行和收集历史 JSON，不发送操作。

从同一个成功的 Standalone Linux edge runtime 运行下载候选集合及对应架构原生制品，分别解压到新目录。在 Windows 用 Get-FileHash 核对外层制品与可信 Actions 页面 SHA-256。检查原生制品的 pi-arm64/SHA256SUMS。不要从未核实的 ZIP 执行任何脚本。以下路径按实际替换。

~~~bash
umask 077
NODE=pi4-mobile
P="$HOME/.local/share/ofn77-$NODE"
CFG="$HOME/.config/openfieldnet/$NODE.toml"
B="$HOME/Downloads/native/pi-arm64"
D="$HOME/Downloads/candidate"
I="$D/release-index.json"
(cd "$B" && sha256sum -c SHA256SUMS)
(cd "$D" && sha256sum -c SHA256SUMS)
python3.12 -B "$B/scripts/edge_install.py" verify --bundle "$B"
up() { python3.12 -I -B "$B/scripts/edge_update.py" "$@" --prefix "$P"; }
up status
~~~

已安装 0.1.0 或 0.7.7 的设备必须选择其原始前缀、原始 CFG 和实际 unit 路径。先核对 current 和 previous。无收据单 wheel 安装显示 UNKNOWN，保留原前缀，另建新前缀及独立配置，不做原地切换。首次安装才生成配置，示例为 4B-1。

~~~bash
mkdir -p "$(dirname "$CFG")"
test ! -e "$CFG" && python3.12 -B "$B/scripts/edge_pi_config.py" --id "$NODE" --preset standard --role vehicle-station --state "$HOME/.local/state/$NODE" --output "$CFG"
~~~

## 2. 离线候选和旧版本升级

先保存原始证据并结束试验，确认用户服务已停止。正在长测时可手工创建 "$P/PROTECTED" 标志，维护工具不会自动移除它。只在受控开发环境接受未签名包。检查已有 update.toml，以下写入拒绝覆盖。若已有策略，需人工复核后修改。PIN 由可信 Actions 制品内核对过的索引给出，单独从未知文件计算摘要不能认证来源。

~~~bash
( set -C; printf '[update]\nchannel="candidate"\nrequire_signature=false\n' > "$P/update.toml" )
PIN=$(sha256sum "$I" | cut -d' ' -f1)
offline() { up "$@" --index "$I" --unsigned-index "$PIN"; }
offline check
offline verify
TARGET=$(python3.12 -c 'import json,sys;print(json.load(open(sys.argv[1]))["assets"]["arm64"]["manifest_sha256"])' "$I")
printf '%s\n' "$TARGET"
~~~

核对目标版本、构建、配置和审批摘要。首次无服务可执行第一条，已有用户服务执行第二条，二选一。旧版本沿用原功能集。不要在测试运行中执行。

~~~bash
offline install --config "$CFG" --features station --approve "$TARGET"
offline install --unit "$HOME/.config/systemd/user/ofn77-$NODE.service" --config "$CFG" --approve "$TARGET"
~~~

COMPLETED 表示离线隔离检查通过。真实服务仍需人工启动。健康检查失败会尝试一次程序回退。首次安装失败无前版，按[恢复手册](edge-update-recovery.zh-CN.md)处理。

## 3. 正式联网渠道

目前无正式发布。正式发布后，先从独立可信渠道核对 Ed25519 公钥指纹并放至 "$P/publisher.pem"。人工设置 "$P/update.toml" 的 [update] 为 channel="stable" 和 require_signature=true。严禁跳过 TLS。以下用已安装程序。

~~~bash
E="$P/current/bin/ofn-edge"
"$E" update check
"$E" update download
"$E" update verify
"$E" update status
~~~

核准后使用实际摘要替换 TARGET，命令为 "$E" update install --config "$CFG" --unit "$HOME/.config/systemd/user/ofn77-$NODE.service" --approve "$TARGET"。索引已变化时重新核准。断网时将已核对的 release-index.json、release-index.sig 和对应 ZIP 同目录保存，使用 up verify --index "$I" 及 up install --index "$I" 并附同样参数。自动模式仅在配置 auto_check=true 时执行检查，可加 auto_download=true。用户可用定时器调用 "$E" update auto。默认关闭，禁止 auto_install。未实现断点续传，失败会重新下载。缓存满时人工归档旧文件。

## 4. 确认实际运行

~~~bash
up status
"$P/current/bin/ofn-edge" --build-info
up history > "$HOME/updates-$(date +%s).json"
~~~

在批准窗口手动启动本机对应服务，检查 systemctl --user status 和 journalctl --user -u 的重启次数、认证 /v1/inventory、实际数据增长及存储。比较配置 SHA、进程启动时间、running_package 和 installed_package。新 CLI 不能证明旧服务已重启。重新创建实验编号，按三机手册逐台短测，再考虑长测。Ground Test Monitor 中导入脱敏 inventory、历史和发布索引，下载本地计划。导入文件不授权安装。
