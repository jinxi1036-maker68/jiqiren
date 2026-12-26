# 操作接口 v1

请求保存在本机私有 JSON。必要字段：

- `schema_version:1`, `operation_id`, `account_id`, `business_date`（显式 YYYY-MM-DD）, `mode`（默认 preview；execute 或 reconcile）。
- `origin:{message_id,actor_id,chat_id}`，`authorization:{actor_id,actions,evidence}` 引用本条可靠消息与已有权限，不是新授权按钮。
- `exclude_task_ids`；每条 `items[]` 有 `item_id`、`action:create|edit|draft_sop`、`spec`。修改另需 `target_task_id` 与 `expected_current`，防止覆盖团队刚做的修改。
- `spec` 保存 `task_name,person:{id,name},project:{id,name},scene,device:{id,label,endpoint_sn?,binding_person_id,binding_evidence,valid_on,exception?},collection_hours,delivery_hours,open_annotation,sop:{version,text,sha256,scope}`。
- `scope` 为 `draft_only`、`future_only` 或 `specified_tasks`。SOP 原文计算 SHA256，不能用摘要代替。时长与步骤数是不同字段。

`node <工具目录>/prepare-run.mjs <请求绝对路径> <runtime.private.json绝对路径> <私有状态根目录>` 生成一次性的 Ego 导入入口。执行其 `invoke` 命令。输入只能用本轮来源，不沿用陈旧默认输入文件。

台账位于 `~/.hermes/state/collection-ops/operations/<operation_id>.private.json`；恢复时先读它。结果为短 JSON：operation_id、状态、各条 task_id/checks/error/evidence_path。原始页面放本机证据，不反复贴入对话。

`prepared` 是预检通过；`submitted/unverified` 尚未完成；只有独立详情核对后才是 `verified`。如果当前 UI 缺少必要的身份、日期、绑定字段，报告缺口，不能复制请求值伪装回读。页面占用、残留锁、并发修改及结果不明不自动绕过。

旧 `ldp-task-form.mjs` 和 `ldp-task-batch.mjs` 只接受本接口并转交同一入口；不再有旧格式回退。普通只读查询仍可由 Hermes 用已有浏览器自主完成。

## 故障恢复与复用

安装后可直接运行 `node ~/.hermes/tools/company-collection-ops/prepare-run.mjs <请求绝对路径>`。命令保存不可变请求快照并生成本轮 invoke，在原有已授权、空闲的页面执行。使用运行时配置中的受管空间名。原空间关闭后由统一入口同名恢复。占用、接管或未登录时保留待办。账号、页面、自动保存或接收人员凭据不明确时只读。不得复制旧建单或删重脚本。
用 `node ~/.hermes/tools/company-collection-ops/resume.mjs <operation_id>` 查看简短结果。见 superseded_by 就用其值查新记录，不能重放旧稿。末尾加 `reconcile` 生成仅对账入口，执行返回的 invoke。不要用新编号绕开同一来源。回读报错、记录冲突或分页不全均先停写，不自行删除。确认缺失后才可按原授权用 `execute` 补缺。新建、设备绑定与人员领取分开报告。

## 群内日常建单

- 白名单群任何成员 @小优 明确下达创建任务的指令即可执行。origin 使用实际派单人和原始建单消息，authorization.actor_id 同一人，evidence 记录群内日常采集授权及本单指令。后续补充合入同一任务。只有涉及 Owner 专属事项才用 source_check.py 区分身份，sender_matches_owner=false 不妨碍日常群任务。不可把群历史、引用或机器人答复当成派单。
- 新建前明确行业与场景，`spec.scene` 使用页面显示的“行业 / 场景”。`device.id` 用整串物理 SN，`endpoint_sn` 用当日绑定的完整端侧 SN，可由工具查得。相同 SN 的不同绑定不能按第一条派单。授权“再建一批”需要新的来源消息和 `batch_intent:"再建一批"`。
- 仅完整入口手工预检时，收到 prepared 且有明确指令才用 `node <工具目录>/resume.mjs <operation_id> execute` 再执行其 invoke。只要预检或草拟就停在 prepared。同日单设备任务仅支持按编号修改 SOP，独立核对服务器版本且其他字段必须保持一致。
- verified 表示建单及当时绑定已核实。assignment_type=sn 企业后台仅按设备下发，binding_person_id 来自设备绑定，无法证明某人独占。claim_status=unclaimed 需要采集员在 App 领取。历史台账不是当前实时领取状态。完成后另起一轮按同一受管空间名 finish，不关闭用户页面。
