# 0.8.0 标准部署

[安装及维护入口](edge-install-quickstart.zh-CN.md) · [旧版迁移](edge-legacy-migration.zh-CN.md)

普通更新先查询 `ofn-edge update status` 和 `ofn-edge update history`，依据手册区分事务恢复与 previous 回滚。标准化中断请使用[迁移恢复](edge-legacy-migration.zh-CN.md)，不要手动替换 current。

---

以下仅供旧版历史复核，不适用于新安装。

# 中断与回滚
> [0.8.0 单包入口](edge-install-quickstart.zh-CN.md)。下文保留旧版路径与操作记录。不要对长测设备执行维护。

沿用[客户端手册](edge-update-client.zh-CN.md)的 up、P、CFG 和 NODE。确认无受保护试验。停止本次待维护的用户服务，保持其他服务不变。先导出状态。升级工具在前缀内保留 maintenance/transactions.sqlite、独立事务目录、旧安装及配置和 edge.db 一致性备份。保留整个目录、实验清单和外部录像。不要把程序回退当成数据还原。

~~~bash
up status
up history
~~~

下载失败不会切换 current，确认磁盘空间和来源后重试。安装中断可能留下未完成目录或只切换了一条链接。不要删除锁、旧版本、备份或未确认数据。若 interrupted 或 recovery_required 为真，核对实际 current、previous、服务配置、日志和备份，只有在 current 已核实健康时执行以下确认，替换 TX。损坏安装先隔离并在新前缀重建，禁止盲目重试。

~~~bash
TX='替换为最近事务 UUID'
up ack-recovery --config "$CFG" --approve "$TX"
~~~

手动回滚必须核对 previous 为 VERIFIED，数据库 schema 和配置仍兼容。使用独立客户端，以便回退后仍能查询旧版本。无用户服务才省略 --unit。

~~~bash
OLD=$(up status | python3.12 -c 'import json,sys;print(json.load(sys.stdin)["previous"]["package"]["manifest_sha256"])')
printf '%s\n' "$OLD"
up rollback --config "$CFG" --unit "$HOME/.config/systemd/user/ofn77-$NODE.service" --approve "$OLD"
up status
~~~

ROLLED_BACK 还需检查实际启动、诊断和记录。自动回退过程中原安装也无法通过健康检查时为 BLOCKED，禁止循环重启。数据恢复需独立审核，离线检查备份完整性并在副本演练，禁止用单个数据库文件直接覆盖运行库。
