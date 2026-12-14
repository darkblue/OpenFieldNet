# Raspberry Pi 首次安装与验收
> [0.7.9 单包入口](edge-install-quickstart.zh-CN.md)。下文保留旧版路径与操作记录。不要对长测设备执行维护。

> 0.7.8 请先使用[统一发布索引](edge-release-management.zh-CN.md)和[本地安装更新手册](edge-update-client.zh-CN.md)。以下旧版本和制品名称只用于历史复核。不要中断进行中的实验。

本手册适用于 Raspberry Pi 3 Model B 1 GB 的 Lite 配置和 Raspberry Pi 4 Model B 8 GB 的 Standard 配置。首次只运行本地 Runtime。fixed-station 是本地角色，Phase 5.2 联网站点、MQTT broker 和媒体需要单独启用和验收。

## 1. 准备系统

1. 在电脑打开 Raspberry Pi Imager，选择设备和 **Raspberry Pi OS Lite (64-bit)**。仅选择准备重装的 SD 卡，确认无需保留其数据后，由你在 Imager 中写入。
2. 在自定义设置中把主机名设为 ofn-pi3 或 ofn-pi4，建立普通用户，开启 SSH 并优先使用公钥。可使用有线网。Wi-Fi 信息和私钥留在本地。
3. 启动板卡，在隔离台架网中用所建账号登录，例如 ssh 用户名@ofn-pi3.local。根据板卡本地信息核对 SSH 指纹，执行这些只读命令。

~~~sh
uname -m
getconf LONG_BIT
tr -d '\000' </proc/device-tree/model
cat /etc/os-release
free -m
df -h "$HOME"
~~~

架构应为 aarch64，位数为 64。核对型号和内存容量，记录安装的 Lite 镜像版本。只分享脱敏系统信息。

## 2. 准备用户级 Python 3.12

在联网准备期安装用户级 uv，再准备 3.12。已有独立 Python 3.12 时可将其绝对路径设为 PY。安装器在自己的发布目录建立 venv，系统 Python 仍由管理员管理。

如果 uv 尚未安装，可按官方用户级安装方式，先下载并查看脚本，再运行。[uv 安装文档](https://docs.astral.sh/uv/getting-started/installation/)

~~~sh
curl -fsSL https://astral.sh/uv/install.sh -o /tmp/ofn-uv-install.sh
less /tmp/ofn-uv-install.sh
sh /tmp/ofn-uv-install.sh
export PATH="$HOME/.local/bin:$PATH"
~~~

~~~sh
uv python install 3.12
PY="$(uv python find 3.12)"
"$PY" -V
~~~

## 3. 下载、校验并安装

在通过的 [Standalone Linux edge runtime 工作流](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) 下载 ofn-edge-arm64。解压并把整个 pi-arm64 目录复制到板卡。核对 Actions 的提交、运行号和产物摘要。软件版本为 0.1.0，项目阶段为 7.2，相同版本可有不同构建 ID。

~~~sh
cd /你的路径/pi-arm64
BUNDLE="$PWD"
sha256sum -c SHA256SUMS
"$PY" -B scripts/edge_install.py verify --bundle "$BUNDLE"
CFG="$HOME/.config/openfieldnet/edge.toml"
PREFIX="$HOME/.local/share/openfieldnet-edge"
PROGRAM="$PREFIX/current/bin/ofn-edge"
~~~

签名字段为 UNSIGNED。SHA-256 用于文件完整性校验。把报告和配置写到包目录之外。

在 Pi 3B 上执行。

~~~sh
STATE="$HOME/.local/state/ofn-pi3"
"$PY" -B scripts/edge_pi_config.py --preset lite --role fixed-station --id pi3-lab --state "$STATE" --output "$CFG"
~~~

在 Pi 4B 上执行。

~~~sh
STATE="$HOME/.local/state/ofn-pi4"
"$PY" -B scripts/edge_pi_config.py --preset standard --role fixed-station --id pi4-lab --state "$STATE" --output "$CFG"
~~~

在两台板上分别执行。

~~~sh
install -d -m 700 "$STATE"
"$PY" -B scripts/edge_install.py --config "$CFG" install --bundle "$BUNDLE" --features core
"$PY" -B scripts/edge_install.py --config "$CFG" preflight --bundle "$BUNDLE" --storage "$STATE" --program "$PROGRAM"
"$PROGRAM" --config "$CFG" validate
"$PROGRAM" --config "$CFG" run --samples 5
"$PROGRAM" --config "$CFG" check-store
~~~

候选、已装来源和配置应为 PASS。SQLite 的 sqlite_check 应为 ok。配置生成器保护已有文件。可使用安装器的 status 查看当前版本。

## 4. 运行用户服务

~~~sh
mkdir -p "$HOME/.config/systemd/user"
install -m 644 deployments/systemd/ofn-edge.service "$HOME/.config/systemd/user/ofn-edge.service"
systemctl --user daemon-reload
systemctl --user enable --now ofn-edge.service
systemctl --user status ofn-edge.service
journalctl --user -u ofn-edge.service -n 50 --no-pager
~~~

持续跑之前确认退出 SSH 后服务仍可运行。是否启用 linger 由管理员按本机策略决定。联网独立站点另用身份、证书、MQTT 和 SQLite；逐级命令见 [台架](phase-07-hardware-bench.md)。

## 5. 停止、升级、回滚和保留数据卸载

先结束采样。将 NEXT_BUNDLE 设为已独立校验的新候选路径，使用相同配置及前缀升级。

~~~sh
systemctl --user stop ofn-edge.service
"$PY" -B scripts/edge_install.py verify --bundle "$NEXT_BUNDLE"
"$PY" -B scripts/edge_install.py --config "$CFG" install --bundle "$NEXT_BUNDLE" --features core
systemctl --user start ofn-edge.service
"$PROGRAM" --config "$CFG" check-store
~~~

切回前一构建。

~~~sh
systemctl --user stop ofn-edge.service
"$PY" -B scripts/edge_install.py --config "$CFG" rollback
systemctl --user start ofn-edge.service
~~~

卸载发布目录和激活链接，配置、SQLite、WAL 和验收报告保留。

~~~sh
systemctl --user disable --now ofn-edge.service
"$PY" -B scripts/edge_install.py uninstall
~~~

若要移除用户单元，由你确认后删除刚安装的单元并执行 daemon-reload。

## 常见问题

| 现象 | 检查 |
| --- | --- |
| 架构或 Python 版本错误 | 确认系统为 64 位、安装包为 ARM64、PY 指向用户级 3.12。 |
| wheel 或收据不符 | 从同一 Actions 运行重新下载完整包，核对提交、构建 ID 和摘要。 |
| 用户 systemd 无法连接 | 以普通用户真实登录，检查用户 systemd 和 linger。 |
| 数据目录无权限或空间不足 | 核对 df 和目录属主，选择自己的可写状态目录。 |
| 串口或相机无权限 | 检查实际设备路径，由管理员显式授予最低读取权限。 |
| 验收 BLOCKED | 查 Markdown 的具体维度，检查来源、配置、所需数据库、进程身份和缺测间隔。修复后用新的文件名重跑。 |
