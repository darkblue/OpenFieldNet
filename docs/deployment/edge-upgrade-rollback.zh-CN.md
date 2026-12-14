# 0.7.7 离线升级与回滚
> [0.7.9 单包入口](edge-install-quickstart.zh-CN.md)。下文保留旧版路径与操作记录。不要对长测设备执行维护。

> 0.7.8 请先使用[统一发布索引](edge-release-management.zh-CN.md)和[本地安装更新手册](edge-update-client.zh-CN.md)。以下旧版本和制品名称只用于历史复核。不要中断进行中的实验。

先封存已有证据，确认没有 24/72 小时长测或录像在运行。以下查询不需要停止服务。下载同一成功 Native Edge run 对应的架构制品，核对 Actions 外层摘要，解压到新的私有目录。包名包括版本、架构、完整提交和构建编号。Pi 使用 arm64，Linux x86 使用 amd64。普通用户运行，替换实际目录、安装前缀和配置路径。

~~~bash
B="$HOME/Downloads/candidate/pi-arm64"
P="$HOME/.local/share/ofn77-pi4-mobile"
CFG="$HOME/path/to/profile.toml"
tool() { python3.12 -B "$B/scripts/edge_install.py" --prefix "$P" --config "$CFG" "$@"; }
(cd "$B" && sha256sum -c SHA256SUMS)
tool verify --bundle "$B"
tool status --json
tool compare --bundle "$B"
~~~

确认 Git、Build ID、UNSIGNED、锁摘要及安装功能集。SHA-256 仅检查内容一致性。UNKNOWN、INTEGRITY_FAILURE、INCOMPATIBLE 必须先排查。NOT_INSTALLED 检查前缀。SAME_BUILD 不表示功能集相同。DIFFERENT_BUILD 无新旧方向。先备份配置、数据库和用户单元，另存收据和日志。只有经批准的维护窗口内才执行以下安装，按原部署选 core、station 或 zenoh。

~~~bash
tool install --bundle "$B" --features station
tool status --json
"$P/current/bin/ofn-edge" --version
"$P/current/bin/ofn-edge" --build-info
~~~

新启动的 CLI 只证明新进程。通过现有本机认证诊断 /v1/inventory 读取旧服务，记录器查看 status.json 的 inventory。核对 program、process_started_at、running_package、installed_package、配置摘要及采样时间。导出 inventory 对象供 Hardware Acceptance Center 导入，设备名应与角色相同。不要上传令牌。RESTART_REQUIRED 表示服务仍需在维护窗口手动重新启动。无诊断或无收据时保留 UNKNOWN。先结束旧试验并保存证据，再用对应用户单元手动启动新一轮。每次重启或切换构建分配新实验 UUID，禁止合并验收区间。

回退前检查 previous、旧版本配置及数据库兼容性。在批准窗口停止本轮服务后执行 tool rollback，再执行 tool status --json，确认 current 和 previous 已交换，按原用户单元启动并重新检查诊断。回退不恢复数据库。保留旧安装和所有实验原件。原 ZIP 删除后仍可读取安装目录内 openfieldnet-build.json 或使用新安装器查询已安装收据。
