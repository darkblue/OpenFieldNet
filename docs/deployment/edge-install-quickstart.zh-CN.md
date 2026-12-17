# 树莓派单包安装与升级指南 · 0.8.0

Phase 7.8.2 维护候选版。适用于 Raspberry Pi OS Lite 64-bit 和独立 Python 3.12。无需重刷正常系统。任何记录、录像、长测进行中，都只做状态查询。先保留报告，安排维护窗口。下面均用普通用户。Windows 下载和传输，命令在目标 Linux 主机上运行。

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

优先从 [GitHub Releases](https://github.com/darkblue/OpenFieldNet/releases) 选择对应架构的 ofn-install ZIP，按[下载核验指南](release-download.zh-CN.md)核对摘要。若没有所需架构的发布包，临时测试才从 [原生构建](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) 选择已审核提交、所有任务通过的运行。三台 Pi 只取 **ofn-install-*arm64*.zip**。x86_64 取 amd64。不要取 ofn-edge 调试包。记录该制品外层 SHA-256 和运行 Summary 里的 Candidate index SHA-256。二者用途不同。当前未签名，仅限隔离测试。无法独立核对来源或摘要则停止。

Windows PowerShell 在下载目录执行，目录中只保留本次一个匹配包。

```powershell
$zip = @(Get-ChildItem ofn-install-*arm64*.zip)
if ($zip.Count -ne 1) { throw '请选择唯一制品' }
Get-FileHash $zip[0].FullName -Algorithm SHA256
scp $zip[0].FullName darkblue@ofn-pi4-2.local:ofn080-arm64.zip
```

先比对 Windows 与发布清单及 Actions 外层摘要。Pi 上再次比对，通过后在新目录解压。每次进入实际解压目录再运行安装入口，Download、Downloads 或其他目录均可。含空格的下载目录需加引号，安装前缀和用户服务路径使用无空格英文路径。

```bash
umask 077
sha256sum "$HOME/ofn080-arm64.zip"
mkdir "$HOME/ofn080-kit" && cd "$HOME/ofn080-kit" && unzip -q "$HOME/ofn080-arm64.zip"
sha256sum -c SHA256SUMS
bash install.sh --help
```

如果提示目录已存在，请选新的空目录。任何校验失败均停止。SHA256SUMS 不能替代独立的 GitHub 摘要。不要运行未核实的安装脚本。

## 3. 首次安装

已有系统先运行 `bash install.sh inspect`。若看到旧实例，改用[标准化迁移](edge-legacy-migration.zh-CN.md)。新设备进入核验过的套件目录，执行

```bash
bash install.sh
```

选择 2。三台机分别选 1（pi4-mobile）、2（pi4-fixed）、3（pi3-observer）。前两台采用 Standard，第三台 Lite。两项路径直接回车。单机用 core，站点依赖用 station，可选研究用 zenoh。首次空库可输入 YES 执行 5 次采样。粘贴独立核实的索引摘要，核对计划后再粘贴对应的 approve 清单摘要。安装不会自动启动或重启服务。命令行等效示例如下，替换尖括号内容，另两台只需替换节点名。

```bash
read -r -p 'Actions 索引 SHA256 ' PIN
bash install.sh install --node pi4-fixed --features core --unsigned-index "$PIN" --dry-run
bash install.sh install --node pi4-fixed --features core --unsigned-index "$PIN" --approve '<清单摘要>' --smoke
export PATH="$HOME/.local/bin:$PATH"
ofn-edge --version
ofn-edge --build-info
ofn-edge update status
ofn-edge --config "$HOME/.config/openfieldnet/edge.toml" check-store
```

若 shell 尚未包含 ~/.local/bin，按需把上述 PATH 行加入自己的登录配置一次。自定义 XDG 路径参照[布局](../architecture/edge-deployment-layout.md)。不要预建共享状态目录。若旧目录为 0775，先核对目录、所有者、备份及停用情况。仅在确定是专属本机实例后，运行 `bash install.sh repair --approve "$HOME/.config/openfieldnet/edge.toml"`。不递归修改。未做采样时尚无数据库属正常。

独立实例要在安装及后续套件命令中增加 `--instance lab-a`，日常改用 `ofn-edge-lab-a` 和 `ofn-edge-lab-a.service`。不同设备的单实例均用相同的默认服务名。安装配置、角色和状态目录不随版本更新。

## 4. 服务

```bash
ofn-edge service status
ofn-edge service install --approve ofn-edge.service
ofn-edge service start --approve ofn-edge.service
systemctl --user status ofn-edge.service
journalctl --user -u ofn-edge.service -f
```

Ctrl+C 只结束日志跟踪。已安装服务不要重复 install。仅在决定随用户管理器启动后才启用，建议在首次 start 之前运行 `ofn-edge service enable --approve ofn-edge.service`。未启用 linger 时退出登录可能停止服务，长测须保留登录会话并确认供电。若 user bus 不可用，用该用户正常 SSH 登录。不要用 sudo。

```bash
ofn-edge service logs
ofn-edge service validate
ofn-edge bench --level 0
ofn-edge bench --level 1
ofn-edge bench --level 2
ofn-edge bench --level 3
```

validate 最多等约 30 秒观察写入，诊断默认 DISABLED，此时健康状态仍为 UNKNOWN。Level 0 检查配置和来源，1 检查服务与数据库，2 复核已配置的外设，3 做 300 秒短测。不要把未配置外设或未运行的联网服务当作已验证。正式规格仅限 3B 1GB、4B 8GB。其他容量仅采集观测。维护窗口结束后，如已批准并具备持续运行条件，前台运行长测。3B 24 小时，4B 72 小时。不要中断已有测试。

```bash
ofn-edge bench --level 4 --confirm-long
```

另开终端查看。结果位于 ~/ofn-results/节点名/UTC时间-唯一编号。以下命令默认选最近一轮，可追加 `--run-id '<完整目录名>'`。

```bash
ofn-edge bench status
ofn-edge bench report
ofn-edge bench export
```

在 Hardware Acceptance Center 导入 dashboard.json。evidence.zip 保留 JSONL、Markdown 和复核结果，不附配置、令牌文件或私钥。对外分享前审查本地路径和设备信息。重复导出不覆盖。若确认长测进程及子进程均已退出，保全未完成记录后才可执行 `ofn-edge bench ack-interruption --run-id '<目录名>' --approve '<同一目录名>'`。此操作归档匹配的保护标志，不能补发通过结果。

## 5. 停机、升级、恢复

仅在独占维护窗口操作。进入已核验的新版安装套件。先保留状态、配置、数据库一致性备份及外部证据。更新不会自动停服务。

```bash
ofn-edge update history
ofn-edge service stop --approve ofn-edge.service
read -r -p '新索引 SHA256 ' PIN
bash install.sh upgrade --unsigned-index "$PIN" --dry-run
bash install.sh upgrade --unsigned-index "$PIN" --approve '<目标清单摘要>'
ofn-edge update status
ofn-edge service start --approve ofn-edge.service
ofn-edge service validate
```

保持原签名策略，要求签名时需可信公钥及有效签名索引，不能用 PIN 绕过。若 previous 已验证且需要回滚，在停机后运行 `bash install.sh rollback --dry-run`，核对后执行 `bash install.sh rollback --approve '<previous清单摘要>'`。回滚软件不会回退数据库。若退回早期版本缺少维护命令，请使用套件和 systemctl。数据恢复必须停写、保留现状、在独立目录验证备份完整性与 Schema 后再按审批恢复，不混用不同快照的 WAL。

MASKED 表示屏蔽。先核对 `systemctl --user show ofn-edge.service` 和链接来源，只有确实决定解除本用户的 /dev/null 屏蔽时执行 `ofn-edge service unmask --approve ofn-edge.service`。再查询状态。CONFLICT 或 BINDING_MISMATCH 时检查 FragmentPath、DropInPaths、ExecStartPre 和 ExecStart，勿覆盖其他服务。显式维护可用 `ofn-edge service disable --approve ofn-edge.service` 和 `ofn-edge service restart --approve ofn-edge.service`。RESTART_REQUIRED 先排除长测、确认维护窗口。若已有陌生同名 CLI，保留它并选择明确实例。

## 6. 可选 GNSS · Phase 8.0.1

历史 preview.1 不适用。先按第 2、3 节核对对应架构套件，安装或在停机备份后按第 5 节升级。若已装 GNSS，在执行第 5 节前必须结束长测，获批后运行 `ofn-gnss service stop --approve ofn-gnss.service`，确认 inactive，并备份整个记录目录和配置。服务管理器不可用、发现覆盖配置或目录漂移时先排查。不要清空状态或删除保护标记。

```bash
export PATH="$HOME/.local/bin:$PATH"
ofn-edge --build-info
bash install.sh gnss install --approve ofn-gnss.service
systemctl --user daemon-reload
ofn-gnss --build-info
ofn-gnss self-test --level 1
ofn-gnss self-test --level 2
ofn-gnss self-test --level 4
ofn-gnss devices
```

核对 development_phase、build_id、git_commit、feature_manifest.gnss_passive。两个启动身份均应 MATCH。安装只写入模板和绑定，不自动开始采集。标准目录为 ~/.config/openfieldnet/gnss.toml 和 ~/.local/state/openfieldnet-gnss，数据库 gnss.db，原始分段在 sessions/session-*。Edge 保留原 edge.db。若需自定义 GNSS 路径，在首次执行 gnss install 前将套件 configs/edge/gnss.toml 复制到尚不存在的配置路径并设置独立绝对目录与正确节点名。已绑定目录不可隐式更换。显式 --instance lab 使用 ofn-gnss-lab、gnss-lab.toml、ofn-gnss-lab.service 与对应批准名。用户管理器和终端须采用相同 XDG 设置。

按[接线和权限](gnss-raspberry-pi.zh-CN.md)设置实际设备，优先 by-id，其次 by-path，最后核对实际 tty、驱动、设备特征后固定端口。只在串口空闲时执行 `ofn-gnss validate`、`ofn-gnss probe`、[实机自检](gnss-selftest.zh-CN.md)。完成后按[开机记录](gnss-auto-recording.zh-CN.md)明确批准 enable 和 start。升级后分别检查 `ofn-edge service validate`（如已部署）、`ofn-gnss service status`、`ofn-gnss status`。核对 PID、构建、连接与持久化计数。失败则保持停止，按第 5 节回滚并[检查历史](gnss-recovery.zh-CN.md)。回退到不含记录器的版本前先停用 GNSS 开机服务，保留配置和记录。
