# 恢复与历史移交

服务启动检查 WAL、数据库和未封存会话。保护原件，先在停机时一致性备份整个 GNSS 目录，包括 DB、WAL、时间索引、partial 和清单。禁止只复制活跃数据库。仅在专用副本或维护窗口执行 recover。结构化数据库损坏时保留整套原件，在独立副本仅放 sessions 并配置独立 storage.directory 后执行 recover 重建。缺失时间记录保持未知。

```bash
ofn-gnss sessions
ofn-gnss check-store
ofn-gnss recover
read -r -p 'session-完整编号 ' SID
ofn-gnss verify --session "$SID"
ofn-gnss summary --session "$SID"
ofn-gnss export --session "$SID" --format raw --output wire.ubx
ofn-gnss export --session "$SID" --format json --output history.json
ofn-gnss export --session "$SID" --format csv --output rows.csv
ofn-gnss export --session "$SID" --format reference --output gnss-reference.json
```

导出文件要求不存在。JSON、CSV 按原始字节序号分页，默认 5000 行，最多 20000 行，续页传入 --start 加上一页 next_start。Ground Recorder 使用 `python scripts/ground_recorder.py 实验目录 attach gnss-reference.json gnss-reference.json` 附加引用，原件另存。只有有权访问敏感位置的操作者才可导出和传输。Windows PowerShell 从生成文件的目录下载，例如在 Pi 家目录导出后

```powershell
scp darkblue@ofn-pi4-2.local:history.json .
scp darkblue@ofn-pi4-2.local:wire.ubx .
scp "darkblue@ofn-pi4-2.local:ofn-results/ofn-gnss-results-*.tar.gz" .
Get-FileHash wire.ubx -Algorithm SHA256
```

与导出摘要核对。离线 u-center 选择打开日志文件 wire.ubx，断开所有实时串口，在播放界面检查有效帧和校验异常。版本兼容需人工确认。Dashboard 登录后选 GNSS Observation，导入 history.json。各会话独立显示，不能用主机接收时间证明跨设备同步。

## 真断电人工验收

仅用可牺牲存储的独立测试板，禁止正常工作板、已有长测和唯一证据盘。先完整镜像备份，用带序号的台架输入和独立供电的对照记录器，保存启动 ID、最后水位及墙钟。确认可承受文件系统损坏后，由操作者按设备供电规范在写入期间单次中断测试电源。恢复供电，先检查文件系统和日志，再核对新 boot_id、新会话、旧 partial 摘要、尾部不完整字节、SQLite 完整性和幂等重建。与对照流逐段比较缺失字节与时间窗口。出现损坏立即停止重复实验，在只读镜像上复核。SIGKILL 仅代表进程崩溃。
