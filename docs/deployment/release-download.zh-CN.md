# 下载、验证及安装

打开 [GitHub Releases](https://github.com/darkblue/OpenFieldNet/releases)。选择经审核的发布，展开 Assets。没有正式版时使用标有 Pre-release 的测试版，或等正式版。[Latest](https://github.com/darkblue/OpenFieldNet/releases/latest) 仅供正式版。历史 preview.1 在审计时只有 AMD64 安装包，不能用于树莓派。若没有目标架构的已发布安装包，按[临时构建指南](edge-install-quickstart.zh-CN.md)操作，无需下载另一架构。

## ARM64

树莓派 3B、4B 的 Raspberry Pi OS Lite 64-bit 使用名称以 ofn-install 开头、包含 arm64 的 ZIP。Windows PowerShell 在只放本次下载的目录运行

```powershell
$zip = @(Get-ChildItem ofn-install-*arm64*.zip)
if ($zip.Count -ne 1) { throw '只保留本次下载的一个安装 ZIP' }
Get-FileHash $zip[0].FullName -Algorithm SHA256
scp $zip[0].FullName darkblue@ofn-pi4-2.local:ofn-preview.zip
```

替换实际用户名、主机名。先对照发布清单、SHA256SUMS 及原生 Actions 对应 ofn-install Artifact 摘要。不得覆盖旧文件。登录后 `uname -m` 应为 aarch64。

## AMD64

Linux x86_64 只下载 ofn-install 中包含 amd64 的 ZIP。保存为家目录下尚不存在的 ofn-preview.zip。两种平台都使用独立 Python 3.12。预览版未签名，摘要不能证明作者身份。以下仅适用于预览套件，正式版按签名流程操作。

## 核验和启动

```bash
sha256sum "$HOME/ofn-preview.zip"
```

确认与独立摘要完全相同后再执行。摘要缺失或不符则停止。仅解压外层，保留内部软件 ZIP。

```bash
kit=$(mktemp -d "$HOME/ofn-preview.XXXXXXXX") &&
unzip -q "$HOME/ofn-preview.zip" -d "$kit" &&
cd "$kit" && sha256sum -c SHA256SUMS &&
bash install.sh inspect
```

没有实验或服务占用且已备份时运行 `bash install.sh`，首次选 2，已验证安装升级选 3。候选索引 SHA-256 取自原生运行 Summary，并与发布说明核对。切勿填外层 ZIP 摘要。复核计划及批准摘要，安装后用 `~/.local/bin/ofn-edge --build-info`、`~/.local/bin/ofn-edge update status` 核对磁盘和实际运行版本。保留已有配置、数据库、current、previous 和用户服务。需要恢复时按[回滚手册](edge-update-recovery.zh-CN.md)执行。旧无收据安装先做[迁移检查](edge-legacy-migration.zh-CN.md)。

## Source

源码使用标签页面自动生成的 Source code (zip) 或 Source code (tar.gz)。它们不含离线 wheelhouse。无需将源码、双平台候选全集或调试包传给树莓派。历史版本从 Releases 按标签选择，不要只按基础软件版本判断新旧。

## GNSS 候选识别

不要按 0.8.0 单独判断。核对 release-manifest.json 的 development_phase、feature_manifest、commit、build_id、run_attempt 和两个架构的 trial.json。GNSS 软件试验需包含 distribution、no_data、nmea_ubx、pty_raw、sigkill、upgrade_rollback 六项 PASS。物理串口和断电独立验收。缺少字段视为 UNKNOWN。[安装与服务](edge-install-quickstart.zh-CN.md#6-可选-gnss--phase-801)
