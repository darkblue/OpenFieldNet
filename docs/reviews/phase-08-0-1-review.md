# Phase 8.0.1 · GNSS 主线集成评审

## 基线与移植

开始时工作树干净。fetch 含标签，审查全分支图、三点差异和左右去重日志。GitHub [#25](https://github.com/darkblue/OpenFieldNet/pull/25) 的合并提交 b7311cf 仅进入 codex/phase-782-standard-layout，树与 b84bd6e 相同。[#26](https://github.com/darkblue/OpenFieldNet/pull/26) 的 4caaa53 经合并提交 c7a5a84 进入 main。从此 main 基线依次 cherry-pick efdfe54、b84bd6e，得到 55ce589、8b48802。README 和 CHANGELOG 保留两侧记录。未整体移入旧分支，保留原生安装、无收据迁移、读写分权的 Preview 工作流以及浏览器原有认证等待。

## 变更与证据链

* packages/edge 的 acquisition、gnss_stream、gnss_store、gnss_cli 和 gnss_test 负责只读输入、分帧、原始分段、SQLite 索引及恢复。保留系统 UTC、单调时间、原始接收机时间与来源。GNSS Observation 仅导入历史。runtime、中心 acceptance 与 EdgeManagement 分开展示历史快照、运行及磁盘构建。未知字段不补推。
* VERSION 与四个内部发行包保持 0.8.0，技术 stage 8.0，DEVELOPMENT_PHASE 为 8.0.1。未改协议、数据库版本或依赖锁。edge_bundle.sh 从干净的提交归档构建。edge_install.py 对照轮包元数据、入口、模块和文件生成 schema 3 可选字段。安装收据、CLI 与 release.json 使用同一身份。旧收据不回填。
* 离线套件保留 install.sh、索引、对应架构的离线 ZIP、脚本、配置和手册。GNSS 入口在轮包内，模板在 configs/edge 和 deployments/systemd，四份 GNSS 操作手册随包。edge_setup_trial 移走下载目录，在隔离 HOME 清除 PYTHONPATH 后加载发行包并实际执行命令。双架构各自执行安装、无数据、NMEA/UBX、PTY、SIGKILL 和升级回滚试验。新增门槛对照封存 PTY 目录与配置的逐文件摘要。edge_publish 和 preview_release 复核原生试验、提交、运行身份及清单。Preview ZIP 直接复用原生安装套件，禁止混用旧 Attempt。
* edge_layout、edge_setup、edge_update 保留 Edge 状态及可选 GNSS 绑定。旧布局按配置读取，获批写绑定时补齐。默认两个独立用户服务均指向 current。~/.local/state/openfieldnet-edge/edge.db 与 ~/.local/state/openfieldnet-gnss/gnss.db、sessions 分离。配置或服务冲突阻断维护，采集期间使用共享安装锁。只允许明确批准的停机和恢复，升级不会自动重启。

## 执行记录

主线基线 235 项 pytest 通过。首轮集成 8d5e8e9 的[原生运行](https://github.com/darkblue/OpenFieldNet/actions/runs/50053657468) ARM64、AMD64 和 candidate 通过。[Cloud](https://github.com/darkblue/OpenFieldNet/actions/runs/50053702949) 274 项 pytest、9 项浏览器主流程和 16 项历史/输入测试通过。[Preview](https://github.com/darkblue/OpenFieldNet/actions/runs/50053702908) 在 PR 中只读核验当时 main，不代表当前 PR 已获发布资格。后续新增路径和草稿反例，旧 XDG 测试因无配置失败，补入真实存储字段后本地 289 项通过，FastAPI 测试客户端有一条弃用警告。最终提交的双架构状态、试验和下载地址以 [PR #27](https://github.com/darkblue/OpenFieldNet/pull/27) 同一 HEAD 的检查与制品为准，勿用早期包冒充最终版。

真实 USB、两种树莓派、串口拔插、systemd linger、无登录自启、24/72 小时与实际断电均 NOT_RUN。SIGKILL 不能代表断电。默认写回周期 1000 ms，尚未持久化的数据和设备写缓存可能丢失，不能保证硬上限。无定位不等于没有报文。未签名，未改现场配置或发布标签。

## 合并后步骤

1. 维护者审核后合并，等待同一 main 提交的完整原生运行。重查标签，若未占用选 v0.8.0-preview.2。按[发布流程](../deployment/automated-release.zh-CN.md)用该 Run ID 先建草稿，检查摘要、两份 trial、SBOM、双语说明、UNSIGNED 和 NOT_RUN。授权后才可公开预发布。发生漂移立即停止，保留 preview.1 和所有历史附件。
2. 核对单架构 ZIP 和独立索引摘要后运行 `bash install.sh`，首次选 2，已验证安装选 3。升级前先在批准窗口停用采集和相关服务，备份整个状态目录。执行 `bash install.sh gnss install --approve ofn-gnss.service`，按[快速指南](../deployment/edge-install-quickstart.zh-CN.md)检查配置、设备及构建，再执行[自检](../deployment/gnss-selftest.zh-CN.md)和[开机记录](../deployment/gnss-auto-recording.zh-CN.md)。切回旧包前确认它是否提供 GNSS。使用[恢复手册](../deployment/gnss-recovery.zh-CN.md)在副本核验原始记录。
3. 下一步分别采集两种板卡的服务日志、重启前后会话、段摘要和完整性报告。独立验证断电窗口，审核脱敏后再交付实机证据。

### 补充复核

在 493137c 使用离线构建的单独 wheel 和空 venv，从源码目录外运行（Linux x86_64、Python 3.12.14）。缺失测试串口时 WAITING_DEVICE，停止后 SEALED，SQLite integrity_check 为 ok，0 帧。Level 1 解析两个帧。Level 2 和 4 各运行 4 秒，115200 波特率合成 PTY，分别 SIGTERM 和 SIGKILL，均保存 46,075 字节、970 帧、2 段，与输入一致。三个结果目录的 SHA256SUMS 均通过。裸轮包安装身份 UNKNOWN。该结果仅描述本次软件试验。

云工作区读取 Actions 存储重定向时收到 Forbidden。因此新增 distribution 只读作业，在上传后用同一 collect 路径下载本次运行两个 ZIP 与候选集，检查 GitHub 摘要、内部文件、安装证据及功能清单，不调用 promote，不创建标签。PR 上的 Preview 校验仍然只读 main。Dashboard 对本地 GNSS 实机报告分别核对设备 ID、安装及启动构建摘要，展示结论时注明未独立认证。
