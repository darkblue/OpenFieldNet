# 历史实例标准化迁移 · 0.8.0

## 先盘点，后维护

从[单包手册](edge-install-quickstart.zh-CN.md)完成系统检查和套件校验。仅在已核验的 0.8.0 套件目录执行。使用原 Linux 用户，维持原 XDG 环境。查看清单不需要停机。

```bash
bash install.sh inspect
systemctl --user status ofn78-pi4-fixed.service
systemctl --user cat ofn78-pi4-fixed.service
systemctl --user is-enabled ofn78-pi4-fixed.service
```

Pi 4B-2 应能找到标准前缀下的旧 0.1.0 和 ~/.local/share/ofn78-pi4-fixed 下的独立 0.7.8。检查旧服务的两个 ExecStart 行、真实配置、节点、收据、数据库路径和保护状态。LEGACY_IDENTIFIED 只能证明识别到旧环境。若出现冲突、来源不明、正在录像、300 秒短测或 24/72 小时长测，请保留现场，暂不执行下文。记录原先哪些服务已启用，勿向外发送配置或日志中的敏感信息。

## Pi 4B-2 把 0.7.8 迁到已有 0.1.0 的标准位置

等所有采集结束、证据保存并获批准后，备份两个前缀、配置、系统服务、状态目录、外部依赖和验收原件。整机备份须在停写后进行，不能单独复制活跃的 edge.db。确认没有其他写入者、重启策略或计划任务会启动实例。只对已确认存在且要交接的服务逐个操作。若旧标准单元也存在，须核验它指向旧标准前缀和配置，另行批准停用。

```bash
systemctl --user stop ofn78-pi4-fixed.service
systemctl --user disable ofn78-pi4-fixed.service
systemctl --user show ofn78-pi4-fixed.service -p ActiveState -p UnitFileState -p MainPID
bash install.sh inspect
read -r -p 'Actions 索引 SHA256 ' PIN
bash install.sh normalize --source "$HOME/.local/share/ofn78-pi4-fixed" \
  --source-config "$HOME/.config/openfieldnet/ofn78-pi4-fixed.toml" \
  --unsigned-index "$PIN" --dry-run
```

预期 inactive、disabled、MainPID=0。核对 source 为独立 0.7.8、occupied 为旧标准安装、源库位于 ~/.local/state/ofn78-pi4-fixed/、目标库位于 ~/.local/state/openfieldnet-edge/。核对版本、功能、配置摘要、服务、候选资产、磁盘可用量及备份。遇到 external_fields 时单独检查源配置里的设备、证书、令牌、媒体及重放文件引用，批准后仅给执行命令追加 `--review-external`。不要把敏感内容粘贴进命令或报告。若新旧策略或公钥冲突，先独立审查，禁止绕过签名。输入本次输出的 approve（整个计划摘要）。

```bash
bash install.sh normalize --source "$HOME/.local/share/ofn78-pi4-fixed" \
  --source-config "$HOME/.config/openfieldnet/ofn78-pi4-fixed.toml" \
  --unsigned-index "$PIN" --approve '<计划摘要>'
```

保存 transaction 编号。若审批后环境改变，重新盘点并生成计划。完成时应见 COMPLETED、SERVICE_PENDING 和已有数据库的记录数。数据库为空且从未初始化时不产生记录数。原独立实例及其服务定义保留，保持停用。旧标准前缀、配置和被占用的标准状态目录以隐藏同级 .原名.事务号.original 归档。其他目录的旧库留在原位。归档虚拟环境不能直接启动，未登记为 previous。

## 其他来源，三种情况只选一个

仅有标准位置的 0.1.0 时用以下命令。先按前文确认配置确属该实例并停止、禁用关联服务。没有收据时默认为 core，确需额外依赖可在预览和执行中都加 `--features station` 或 `--features zenoh`。

```bash
bash install.sh normalize --unsigned-index "$PIN" --dry-run
bash install.sh normalize --unsigned-index "$PIN" --approve '<计划摘要>'
```

独立 0.7.9 的源配置默认从 ~/.config/openfieldnet/ofn79-pi4-fixed.toml 读取。0.7.7 自定义安装用 inspect 核对后显式替换两个源路径。已验证的标准安装如无需改路径，使用普通 upgrade。

```bash
bash install.sh normalize --source "$HOME/.local/share/ofn79-pi4-fixed" --unsigned-index "$PIN" --dry-run
bash install.sh normalize --source "$HOME/.local/share/ofn79-pi4-fixed" --unsigned-index "$PIN" --approve '<计划摘要>'
```

## 核验与人工切换

```bash
export PATH="$HOME/.local/bin:$PATH"
ofn-edge update status
ofn-edge --config "$HOME/.config/openfieldnet/edge.toml" validate
ofn-edge --config "$HOME/.config/openfieldnet/edge.toml" check-store
ofn-edge service status
```

已初始化库应报告 ok。旧库若从未初始化，先在批准的短测中创建。仅当服务 NOT_INSTALLED 且 user manager 可用时运行 `ofn-edge service install --approve ofn-edge.service`。确认原服务已停止且配置正确后，按[快速手册](edge-install-quickstart.zh-CN.md)启动、validate、执行 0 至 3 级测试。检查运行构建、进程、数据库写入及异常重启。不要同时启动两个相同身份的实例。

## 中断及恢复

查看 ~/.local/share/.ofn-normalizations/事务号/journal.json，保全该目录的 SQLite 快照、同级归档及现场。若尚无 journal.json，先核对源未改动。仅在事务未完成、停止写入、无长测、目标实例未被另作他用且核对所有路径后执行

```bash
bash install.sh recover --transaction '<32位事务号>' --approve '<原计划摘要>'
bash install.sh inspect
```

恢复按原路径逆向处理，保留新建的 .interrupted 内容。若路径被占用、归档遗失或已有冲突，停止并人工复核。不要对 COMPLETED 执行 recover。已完成交接若需退回独立源，先停用新服务并保存新增数据，再核验独立源原路径及数据库后按原状态手动恢复启动。若原始标准实例本身必须恢复，先将新的前缀、配置、状态与链接完整另存，按 journal 中原路径成套还原 .original，检查收据、解释器和服务绑定后才可启动。不要合并 WAL 或重复计入新旧记录。
