# Phase 7.8.1 · 树莓派安装可靠性修订

审计起点为主分支 64527b8，PR #22 已合并。审计时无其他开放 PR，主分支原生构建 49214172825 和云端验收 49214172875 通过。本地基线 162 项。当前软件版本为 0.7.9，兼容旧版清单，技术阶段字段按现有规则为 7.9。项目任务仍为 Phase 7.8.1。

## 缺陷与修订

|报告|复现或根因|修订与验证|
|---|---|---|
|OFN-001|按 4B 固定站档案生成指向 0775 目录的配置，原代码 run 拒绝，check-store 返回 unable to open database file。旧生成器只写 TOML，既有目录不能靠 umask 修正，预检看的是额外路径。|packages/edge/src/ofn_edge/storage_guard.py 逐层打开目录，scripts/edge_pi_config.py 创建 0700，edge_environment.py 读取配置，edge_install.py 和 edge_update.py 分别预检和复核。cli.py 细分缺失、权限、初始化、占用及完整性错误。仅显式批准修正专用目录。|
|OFN-002|独立 wheel 缺少收据，无法证明来源，原地更新被拒。|scripts/edge_setup.py 静态读取旧环境的 dist-info，生成新旧路径和切换方案。在新前缀配置新数据库，按需由 edge_update.backup 一致性备份。原程序、配置及数据保留。未验证旧版不加入新版回退链。|
|OFN-003|下载目录示例固定，双架构集合和原生 ZIP 需分别准备，解释器依赖 PATH。|scripts/install.sh、edge_publish.py、edge_bundle.sh、phase-06-edge.yml 生成单架构 kit，入口按自身位置查找，自动检测 uv，可使用菜单或参数。下载目录允许空格。|
|OFN-004|隔离检查使用临时环境，真实存储和服务未验证。|edge_update.py 保留隔离检查，在目标文件系统上另开临时 WAL 库，验证后才报告环境就绪。edge_setup.py 提供经批准的新空目录实际五次采样、持久化检查、用户单元绑定及进程查询。EdgeManagement.tsx 独立展示历史环境、采样与安装时服务状态。|

## 执行证据

- [首次原生试验](https://github.com/darkblue/OpenFieldNet/actions/runs/49245185611) 两种架构在迁移前解析多行 JSON 失败。测试改为显式 --json，保留负向断言。
- [修正后原生试验](https://github.com/darkblue/OpenFieldNet/actions/runs/49245873833) 的 dd073f1 两个架构均通过 180 项 pytest 和单包试验。两边都拒绝 0775，执行配置采样，重建 6b5d97a 无收据 wheel 安装并复制其原库，验证哈希及新库行数。另测带收据的历史升级和回滚。原生包中的 setup-trial.json 与 upgrade-trial.json 为该次运行的原始结果。
- 后续新增实际采样凭据、端口冲突、临时 WAL 和保护等验证。本地完整回归 186 项通过，原有 TestClient 警告一条。最终 SHA、原生构建、索引摘要和下载地址以 [PR #23](https://github.com/darkblue/OpenFieldNet/pull/23) 最新成功运行记录为准。不要混合不同 Run 的摘要和文件。

## 用例对应

|编号|覆盖范围|
|---|---|
|I01–I11|test_edge_pi_setup.py 参数化权限、目录所有权模拟、配置拒绝覆盖、软链接、空库及真实配置预检。edge_setup_trial.py 实际拒绝 0775。|
|I12–I14|元数据识别、错误表结构，原生重建历史 0.1.0，核对旧库哈希、复制后的数据和旧收据缺失。|
|I15–I21|启动器路径、错误解释器与模拟 uv-only PATH，实际含空格的 Download 目录，架构拒绝由原有 test_edge_update.py 覆盖。|
|I22–I26|模拟 active 单元、错误绑定、端口占用、短测启动失败，原生空库采样及重复安装拒绝。真实 systemd 会话 NOT_RUN。|
|I27–I30|原有中断账本、保护标记、签名及摘要负例，原生单 ZIP 和下载后重新组装校验。实际断电 NOT_RUN。|

## 验收边界

所有 Runner 都是云端 Linux。三块实体板、USB 设备、SSH 退出及 linger、用户服务持续健康、300 秒和 24/72 小时实机验收、实际断电及正式签名均为 NOT_RUN。只有旧版权限及路径问题来自负责人实机反馈。可见的同用户进程、受管单元及新安装标记不足以发现所有老式共享路径。操作人必须独占维护窗口。备份需要额外可用空间。若首次事务在创建新目录后中断，保留现场，按恢复手册核对账本，不覆盖重装。无收据迁移生成干净配置，外设、证书和联网设置需重新审核。服务进程匹配也仅证明运行版本。需另查日志、诊断和数据库增长才能接受健康状态。

[安装与故障处理](../deployment/edge-install-quickstart.zh-CN.md)
