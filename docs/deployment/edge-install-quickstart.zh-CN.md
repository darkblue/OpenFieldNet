# 树莓派单包安装与升级指南 · 0.7.9

Phase 7.8.1 维护候选版。适用于 Raspberry Pi OS Lite 64-bit 和独立 Python 3.12。无需重刷正常系统。任何记录、录像、长测进行中，都只做状态查询。先保留报告，安排维护窗口。下面均用普通用户。Windows 下载和传输，命令在目标 Linux 主机上运行。

## 1. 系统、SSH 和 Python

新卡可在 Raspberry Pi Imager 选 Lite 64-bit，设置主机名、用户、公钥与 SSH。已有板卡沿用现有系统与用户。首次连接前在板卡控制台核对 SSH 指纹。在 Windows 终端运行 `ssh darkblue@ofn-pi4-2.local`，按实际用户名和主机名调整。

```bash
uname -m
cat /etc/os-release
cat /proc/device-tree/model
df -h "$HOME" /tmp
free -h
command -v python3.12 || command -v uv || ls "$HOME/.local/bin/uv"
```

期望 aarch64。至少留出配置阈值、临时解压、虚拟环境及整库备份所需空间。标准配置阈值 512 MiB，Lite 为 256 MiB。脚本按显式路径、当前 Python、PATH 中的 3.12、uv 顺序离线查找。若缺失，可从 [uv 官方版本页](https://github.com/astral-sh/uv/releases) 下载并核验 aarch64-unknown-linux-gnu 压缩包，解压后在该目录执行以下命令。第二条需要批准联网。已有 3.12 时跳过。

```bash
install -Dm755 uv "$HOME/.local/bin/uv"
"$HOME/.local/bin/uv" python install 3.12
"$HOME/.local/bin/uv" python find --offline 3.12
```

## 2. 只下载一个文件

从 [原生构建](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) 选择已审核提交、所有任务通过的运行。三台 Pi 只取 **ofn-install-0.7.9-arm64-…**。x86_64 取 amd64。不要取 ofn-edge 调试包。记录该制品外层 SHA-256 和运行 Summary 里的 Candidate index SHA-256。二者用途不同。当前未签名，仅限隔离测试。无法独立核对来源或摘要则停止。

Windows PowerShell 在下载目录执行，目录中只保留本次一个匹配包。

```powershell
$zip = @(Get-ChildItem ofn-install-0.7.9-arm64-*.zip)
if ($zip.Count -ne 1) { throw '请选择唯一制品' }
Get-FileHash $zip[0].FullName -Algorithm SHA256
scp $zip[0].FullName darkblue@ofn-pi4-2.local:ofn079-arm64.zip
```

先比对 Windows 与 Actions 外层摘要。Pi 上再次比对，通过后在新目录解压。每次进入实际解压目录再运行安装入口，Download、Downloads 或其他目录均可。含空格的下载目录需加引号，安装前缀和用户服务路径使用无空格英文路径。

```bash
umask 077
sha256sum "$HOME/ofn079-arm64.zip"
mkdir "$HOME/ofn079-kit" && cd "$HOME/ofn079-kit" && unzip -q "$HOME/ofn079-arm64.zip"
sha256sum -c SHA256SUMS
bash install.sh --help
```

如果提示目录已存在，请选新的空目录。任何校验失败均停止。SHA256SUMS 不能替代独立的 GitHub 摘要。不要运行未核实的安装脚本。

## 3. 首次安装

最短路径为 `bash install.sh`。选择 2，选择角色，默认路径直接回车。输入 core、station 或 zenoh。按需选择 YES 同意空状态目录 5 次实际配置采样。输入受信运行 Summary 中的索引摘要，核对版本、架构和计划后粘贴 approve 字段中的清单摘要。其他操作可选 1 检查、3 升级、4 迁移、5 验包、6 状态、7 回退。不要在设备仍运行时重复安装。

参数化方式，在同一 Bash 会话中执行。先选择对应的 NODE，三块板各执行一行。角色由操作者决定。

```bash
NODE=pi4-fixed       # 4B-2 standard / fixed-station
# NODE=pi4-mobile    # 4B-1 standard / vehicle-station
# NODE=pi3-observer  # 3B lite / fixed-station
read -rp 'GitHub 运行摘要中的 Candidate index SHA-256: ' PIN
bash install.sh verify --unsigned-index "$PIN"
read -rp '核对目标后输入输出中的 approve 摘要: ' TARGET
kit() { bash install.sh "$@" --node "$NODE" --unsigned-index "$PIN"; }
kit install --dry-run
kit install --approve "$TARGET" --smoke
```

默认功能集 core。独立站点工具加 `--features station`，需要 Zenoh 依赖选 zenoh。安装依赖不会启动站点、Broker 或联网。自定义节点示例为 `kit install --preset standard --role vehicle-station --dry-run`，先把 NODE 换成自定小写 ID。可用 --prefix、--config、--state-dir 指定互不重叠的新路径。已有配置不会被覆盖。显式解释器示例为 `bash install.sh --python "$HOME/.local/bin/python3.12" --help`，请替换为实际路径。

默认目录如下。旧安装务必改用原来的路径和单元名。

```bash
P="$HOME/.local/share/ofn79-$NODE"
CFG="$HOME/.config/openfieldnet/ofn79-$NODE.toml"
UNIT="ofn79-$NODE.service"
E="$P/current/bin/ofn-edge"
"$E" --build-info
"$E" --config "$CFG" validate
"$E" --config "$CFG" check-store
"$E" update status
```

预期 INSTALLATION_COMPLETED、ENVIRONMENT_READY、RUNTIME_SMOKE_PASSED、SQLite OK。未选短测时数据库可能尚未初始化。如确实是新空目录且同意实际写入，可在服务停止时执行 `"$E" --config "$CFG" run --samples 5`，再 check-store。SERVICE_PENDING 和 UNKNOWN 表示尚无服务健康证据。隔离检查只在暂存环境执行，真实文件系统另做临时 WAL 检查，不向原数据库写入测试行。

## 4. 无收据 0.1.0 迁移

先完成第 2 节和第 3 节的 NODE、PIN、TARGET、kit 函数准备，跳过首次安装命令。使用实际旧配置路径。示例保留 pi4-fixed 身份，先查旧配置中的 node.id。停止原服务须由负责人另行批准。

```bash
OLD="$HOME/.local/share/openfieldnet-edge"
OLD_CFG="$HOME/.config/openfieldnet/edge.toml"
bash install.sh inspect-legacy --prefix "$OLD" --config "$OLD_CFG" --json
kit migrate-legacy --legacy-prefix "$OLD" --legacy-config "$OLD_CFG" --dry-run
kit migrate-legacy --legacy-prefix "$OLD" --legacy-config "$OLD_CFG" --approve "$TARGET"
```

LEGACY_IDENTIFIED 只说明找到可辨认的软件元数据。未验证的安装不作为回滚目标。默认新建独立配置和空库，外设和网络配置需人工审阅，不继承密钥。若确定源库兼容、身份相同并需要复制历史，**在首次执行迁移命令时**追加 --copy-db，不能配合 --smoke。使用 SQLite backup 和完整性校验，历史原件留在原地。不要复制活跃 WAL 或把旧库当成新目录。确认原服务停止且不会重新自启，再切换新版。需要恢复时先停新版，再用原配置和原程序人工启动旧服务。

## 5. 已验证的 0.7.7 或 0.7.8

准备 PIN、TARGET、kit 函数。以下以 pi4-fixed 为例。请先确认原始前缀、配置和实际服务名。若无服务，不要创建虚假的旧单元。工具自动查找当前用户配置目录内唯一匹配的服务。

```bash
P="$HOME/.local/share/ofn78-$NODE"
CFG="$HOME/.config/openfieldnet/$NODE.toml"
E="$P/current/bin/ofn-edge"
kit status --prefix "$P" --config "$CFG" --json
kit upgrade --prefix "$P" --config "$CFG" --preflight-only
kit upgrade --prefix "$P" --config "$CFG" --approve "$TARGET"
"$E" update status
```

仅在 current 为 VERIFIED 且服务已停止后升级。原节点、原配置和功能集保留。已有策略要求签名时不能使用未签名候选。未配置策略时仅本次明确提供的索引摘要可批准候选，不写入永久放宽策略。若原路径由 0.7.7 手册创建，常见前缀为 ofn77-$NODE，按实际替换。

## 6. 权限、服务与日志

0775 或 0755 会被拒绝。确认 CFG 指向当前用户独占的 ~/.local/state/ofn… 目录后，停服务并授权只修该目录。禁止递归 chmod。非专用目录、其他用户、链接或未知内容应改用新路径。

```bash
bash install.sh repair --prefix "$P" --config "$CFG" --approve "$CFG"
```

新装先按第 3 节设置 P、CFG、UNIT、E。旧版沿用原 UNIT，跳过 install。每个变更命令单独审批，以下按需执行。

```bash
svc() { bash install.sh service "$@" --node "$NODE" --prefix "$P" --config "$CFG" --unit "$HOME/.config/systemd/user/$UNIT"; }
svc install --approve "$UNIT"
svc validate
svc start --approve "$UNIT"
svc status
svc logs
loginctl show-user "$USER" -p Linger
```

对照运行 PID、running.package 和当前收据，确认日志正常、数据库持续增长。SERVICE_RUNNING 只证明进程匹配，RESTART_REQUIRED 需安排维护。Linger=no 时 SSH 退出可能停止用户服务，长测前须解决会话保留问题。工具不会自动开 linger。经批准才执行 `svc enable --approve "$UNIT"`。需要停机或重启分别用 `svc stop --approve "$UNIT"` 或 `svc restart --approve "$UNIT"`。

## 7. 300 秒、24 小时与 72 小时

仅在用户服务已启动、数据库可读且当前包匹配时使用。4B 参考为 8 GB，3B 为 1 GB。不要与进行中的验收重叠。保持终端和会话持续有效，输出使用新文件名。

```bash
REF=4B # 3B 改为 REF=3B
bench() { kit bench --reference "$REF" --level "$1" --prefix "$P" --config "$CFG" --unit "$HOME/.config/systemd/user/$UNIT" --output "$HOME/$NODE-L$1-$(date +%s).jsonl"; }
bench 3
# 检查 JSONL 和同名 Markdown，通过后另行执行
# bench 4
```

Level 3 为 300 秒，Level 4 按型号分别为 24 或 72 小时。仅测本地 Runtime，不证明联网观测或媒体验收。已有 PROTECTED 标志时保持不动。

## 8. 故障恢复

磁盘不足请先备份并腾出空间。端口占用、外设权限、同名服务或旧进程冲突需检查实际配置。短测失败保留目录、日志和收据，先查看 status，禁止覆盖重装。中断后检查 `"$E" update history` 与 [恢复手册](edge-update-recovery.zh-CN.md)。程序回滚不会回写历史数据库。备份在原前缀 maintenance/事务编号 中，恢复数据前停服务并另存现场，先在新目录验证一致性。

```bash
kit rollback --prefix "$P" --config "$CFG" --dry-run
"$E" update status
read -rp '确认 previous.package.manifest_sha256: ' PREVIOUS
kit rollback --prefix "$P" --config "$CFG" --approve "$PREVIOUS"
```

无可验证前版则停止。回滚后手动启动对应服务并重新核对实际进程和存储。设备、长测及故障恢复结论以原始实机记录为准。
