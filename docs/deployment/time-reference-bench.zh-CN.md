# 固定台架授时证据采集

以[记录器手册](phase-07-6-data-recorder.zh-CN.md)完成独立安装和变量设置。仅在空闲的固定台架执行，三台 Pi 和 Windows 使用相同实验 UUID、不同设备名。每种条件创建新的采集目录和编号。记录拓扑、网络类型、系统与工具版本、启动会话、测量时间、已知误差及参考来源。保留原始报告于授权位置，共享前脱敏。设备未具备条件记 NOT_RUN，命令不可用记 BLOCKED。

| 轮次 | 前提 | 采集 |
|---|---|---|
| T1 | 保持现状 | 三台分别选 local；Windows 记录本机 UTC 和服务状态。仅比较报告，未知偏差留空。 |
| T2 | 已有普通 NTP 服务 | 选 system。使用 Chrony 的机器另开一轮选 chrony。 |
| T3 | 预先配置的局域网参考 | 经管理员确认各机确实使用同一参考，保存来源与最近同步证据。不要自动改配置。 |
| T4 | 已有固定有线 PTP 环境 | 选 ptp。明确端口、时钟域及 PHC 与系统时间映射。缺项只记录诊断。 |
| T5 | 厂商授权静态 GNSS 历史文件 | 用 nmea 分卷，检查日期、闰秒、回跳及原始行号。 |
| T6 | 已有合规 PPS 采集设备和测量条件 | 保留独立计数器或厂商导出的静态报告，记录边沿、计量基准和不确定度。没有独立计量条件时不推算误差。 |

## Linux

每轮在三台 Pi 各自的新目录执行以下命令。METHOD 只选一种。运行前检查磁盘、长测及服务占用。诊断输出可能含参考主机名及地址，原件只留本机。

~~~sh
METHOD=system
(
  set -C
  umask 077
  {
    date -u
    uname -smr
    case "$METHOD" in
      system) timedatectl show -p NTPSynchronized -p NTP ;;
      chrony) chronyc -v && chronyc -n tracking ;;
      ptp) pmc -v && pmc -u -b 0 'GET TIME_STATUS_NP' ;;
      local) "$PY" -c 'import time; print(time.get_clock_info("time"))' ;;
    esac
  } > "$R-$METHOD.txt" 2>&1
)
record_ground start --seconds 185 --interval 1 --clock "$METHOD"
record_ground check
record_ground seal && record_ground verify
~~~

确认 events.jsonl 有 sample 和 clock，原始 UTC 及单调时间都存在。采样时刻取决于调度和诊断开销。记录器不会读取网络凭据或更改授时。命令失败时保留失败输出，不提高权限或重启系统服务。T5、T6 使用独立授权原件，不需连接飞控。

## Windows 与复核

PowerShell 在新目录执行，保留同轮编号。Windows 的来源字符串可能含组织内部信息，请勿直接上传。

~~~powershell
$dest = Join-Path $HOME "ofn-clock-$run"
New-Item -ItemType Directory -Path $dest -ErrorAction Stop
@([Environment]::OSVersion.VersionString, [DateTimeOffset]::UtcNow.ToString("o"), (w32tm /query /source), (w32tm /query /status)) | Out-File "$dest/status.txt" -NoClobber
Get-FileHash "$dest/status.txt" -Algorithm SHA256
~~~

按记录器手册转换三个目录，在 Ground Review 勾选单独会话并展开 Clock Quality。核对时钟状态、偏差、分辨率、诊断时间和有效区间。Chrony 的 Root Delay 和 Root Dispersion 不是独立的端到端误差认证。无锚点时保留未同步。只有已测得参考 UTC、启动会话、有效范围及误差时才按[时间模型](../architecture/time-evidence.md)填 anchors。不要从开机时刻、同名文件或实验 ID 猜测。视频仅在人工锚点范围内联动。固定台架数据不能推断实际飞行网络性能。
