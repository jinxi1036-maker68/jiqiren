---
name: daily-collection-report
description: 凌矩采集日报、口述数字整理、产能预告和已有授权的飞书发送；按业务日期保存来源与消息回执。
version: 2.1.0
---

# 日报与产能预告

负责人私聊优先 collection_review。daily 按北京时间业务日核对人数、台数、总小时和人均，保留原数与差异，附平台和质检来源。先给草稿，写入另按原授权操作并回读日期和内容。
forecast 只从当日原消息识别预估小时、人数、人效，不重复覆盖。receipt 区分缺数私聊和目标群回执。过点不承诺自动补发。口述不全或附带其他要求先结合原意处理，不因格式变化要求重述。

口述/人工数据、计算值、平台采集小时、质检有效小时分别记录，缺失填未知。人数乘人均小时只能称计算值，不能当平台实绩或质检有效产能。来源和业务日期随记录保存。

按最近已确认模板准备，不编数字；写文档、发群仍按本次已有明确授权。当前文档/表格位置及历史模板从 [本机参考索引](references/legacy-index.private.md) 取相关小节，别加载全文。

固定 20:00 提醒、16:00 产能预告由原生 cron 的脚本模式运行；时间和对象不变。`tools/company-collection-ops/cron_collection.py` 复用当天 `cron/production-forecast/YYYY-MM-DD.json`，缺数只通知原 Owner，不向群发占位内容。不复制每日发送脚本，不额外运行真实发送做测试。

其他已授权发送使用 `feishu_send.send_text`：日期＋消息类型＋目标＋内容版本去重；同版本内容不同拒绝。先核机器人当前在群，历史查询仅当天、逐页查到结束（最多100页，游标重复停发）；查不全不声称未发。提交一次后保存 message_id 并读回；结果不明只查询，不直接重发。receive_id_type 在查询参数，不能写进 body。

脚本调用默认预检；只有现有授权的正常业务才传 execute。不要把准备好或 HTTP 成功写成“已送达”，以回读结果汇报。

16点后收到补数，用当天文件和既有授权，先运行 `python ~/.hermes/tools/company-collection-ops/cron_collection.py --home ~/.hermes --kind late-forecast`，仅在明确要求发群时加 `--execute`。未提供三项数据、已有不同预告或消息结果不明均不盲发。群消息故障后只对账，私聊补数提醒数据已变则不补发。仅以 verified 报告成功。
