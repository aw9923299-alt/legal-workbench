# 实施计划与开发顺序

## 原则

- Python后端采用模块化单体，不在首期拆微服务；
- PostgreSQL是唯一业务事实库；
- 先领域、迁移、审核门禁和Agent协议，再扩Agent；
- 先跑通合同审核垂直闭环；
- 每阶段必须可运行、可测试、可回滚。

## 目标结构

```text
legal-workbench/
├─ apps/
│  ├─ web/
│  └─ backend/
│     ├─ src/legal_workbench/{api,application,domain,agents,integrations,infrastructure,workers}
│     ├─ migrations/
│     └─ tests/
├─ data/{knowledge,codex-runs}/
├─ infra/{docker,launchd}/
├─ docs/design/
├─ compose.yml
└─ Makefile
```

## 阶段0：工程基础（已完成）

已完成：

- 前端迁入`apps/web`；
- Python后端骨架；
- FastAPI健康检查；
- SQLAlchemy、Alembic和Celery配置；
- PostgreSQL 18 + Redis Compose（pgvector 为可选扩展）；
- 首个扩展迁移；
- Python/前端CI基线；
- 正式文档切换到Python和PostgreSQL。

验收：目录和配置可解析，Python源码可编译，Compose配置通过静态校验。

## 阶段1：领域持久化（首个切片已完成）

已完成：

- ContextSnapshot、MessageCandidate、LegalMatter、WorkItem；
- CandidateMatterLink、AuditEvent、OutboxEvent、IdempotencyRecord；
- SQLAlchemy模型、Repository、Unit of Work和首批Alembic迁移；
- `version`乐观锁、确认事务行锁和唯一幂等键；
- Candidate确认创建Matter并批量创建WorkItem的应用用例。

已完成补充：

- FeishuMessage原始事件和消息表；
- Deadline、Dependency及事项状态聚合；
- Outbox发布Worker、显式 Handler 注册、指数退避和死信处理。

尚未完成：真实高并发压力测试。

验收：空库可升级；重复请求不重复建单；version冲突返回409；Outbox与业务写入原子提交。

## 阶段2：候选确认API与前端（核心闭环已完成）

已完成：

- Candidate创建、列表、详情和`confirm-create`；
- CI真实PostgreSQL迁移和HTTP端到端集成测试；
- Matter列表、详情及WorkItem列表/新增；
- 创建事项和新增WorkItem的幂等门禁。

已完成补充：

- 一条Candidate生成多个WorkItem；
- 优先级和完成时间确认；
- 前端 API 查询层与消息研判相关加载/错误/重试状态；
- 统一 `resolve` API 支持关联、登记更新、仅供知悉和忽略，所有动作保留人工身份、幂等和审计；
- React Router + TanStack Query 的 AI 收件箱、消息详情、AgentRun 列表/详情和系统状态页；
- SSE 五类事件、断线退避和有限轮询回退；
- Candidate 分析版本对比、人工创建/关联 Matter 和死信恢复操作。

`update_existing` 已由阶段 4.5 的 MatterUpdateProposal 人工审核闭环替代；运行时 Mock 数据和 Mock 适配器已由阶段 4.7 删除。

验收：刷新可恢复；人工确认值不被自动覆盖；端到端测试覆盖主流程。

## 阶段3：审核和发送门禁（部分完成）

已实现：

- DraftArtifact、ReviewPackage、ReviewRecord、Communication；
- 审核包页面；
- 批准版本锁定；
- 模拟发送服务、Outbox和结果未知状态。

验收：缺少审核、版本不一致或事项状态变化时拒绝发送。

占位/未完成：通用 DraftArtifact 已建模；实际飞书外发仍禁用。

## 阶段4：飞书受控接入（代码完成，真实凭证待验证）

范围：机器人私聊、指定群@消息、手动转发、已有事项线程。

已实现：官方 SDK 长连接和 Webhook 双入口、真实模式 fail-closed、有上限断线退避、持久化连接状态、事件/消息事务幂等、原始载荷哈希、富文本/线程/回复标准化、编辑/撤回版本、附件元数据/受控下载、群聊时间窗补偿与审计、Outbox 自动分析。

已通过模拟验证：断线重试与优雅退出、标准化、版本表/附件表、配置 fail-closed、迁移升降级和 PostgreSQL 主链路。

后续增量：迁移 `20260803_0008` 已增加附件文档版本、隔离正文提取、片段、总磁盘配额和人工正文授权；真实飞书测试消息、官方长连接/远端补偿仍按用户要求后置，加密 Webhook 尚未实现。

## 阶段4.5：Candidate 到 Matter 更新建议（本轮已完成）

迁移 `20260803_0009` 已增加 `matter_update_proposals` 及 Matter 人工确认优先级、目标期限和下一步行动。`update_existing` 不再通过通用 resolve 接口登记后结束，而是生成待审 Proposal；审核页稳定展示当前值、消息提取值、AI 建议值和法务最终值。批准/部分批准使用 Proposal + Matter 双版本校验，并将字段、Deadline、WorkItem、审计、Outbox 和幂等记录一次提交。PostgreSQL 集成测试已覆盖实际持久化；Matter 版本冲突时不会修改 Proposal 或 Matter。

## 阶段4.6：WorkItem 全生命周期（本轮已完成）

迁移 `20260803_0010` 增加 `paused` 状态、暂停/取消原因和依赖解决人。`start/pause/wait/block/resume/complete/cancel/reopen/change_owner/change_deadline/change_next_action/add_dependency/resolve_dependency` 全部由领域层校验，API 写操作要求认证、幂等键、Correlation ID 和 `If-Match`。等待/恢复/完成严格检查开放依赖，成功写入在同一 PostgreSQL 事务内保存版本、审计、Outbox 和幂等结果。事项详情页已提供对应人工操作，不允许前端直接写状态字符串。

## 阶段4.7：今日工作台确定性队列（本轮已完成）

`GET /api/v1/dashboard/today` 从 Candidate、AgentRun、Message、Matter、WorkItem、Deadline、ReviewPackage、Outbox 死信、集成连接及实时健康状态生成八类真实队列。排序严格使用硬期限、逾期、法律风险、人工确认优先级、等待时长、创建时间和稳定 ID；Codex/AI 优先级仅单独展示。React 首页已切换为 TanStack Query 数据、加载/空/失败/Correlation ID/重试状态和真实对象链接，`/` 进入 `/dashboard`；旧 `data/mock.ts`、`services/adapters.ts` 及其专用原型组件已删除。

## 阶段4.8：人工审核与 WorkItem 操作界面（本轮已完成）

Matter 更新页把当前值、消息提取值、AI 建议值和法务最终值稳定分栏，并要求每个建议字段显式批准或拒绝；409 版本冲突不会丢失法务草稿，会刷新 Proposal/Matter 并明确提示未写入。事项详情页根据服务器状态展示合法 WorkItem 生命周期、负责人、期限、下一步和依赖操作，所有正式写入仍经领域层、`If-Match`、幂等键和审计，成功后刷新 Matter、WorkItem 与今日工作台。

## 阶段5：Codex Runtime与消息研判 Agent（本轮已完成）

已实现：

- AgentDefinition/AgentRun/AgentRunSource/DraftArtifact 模型与版本；
- 独立运行目录、无工具白名单、受控来源与 Schema/业务校验；
- ContextSnapshot v2 确定性选取、版本/排序复用键、多维限界、附件片段引用与 `message_judgement@2.2.0`；
- Codex CLI 版本/隔离认证健康检查、Prompt 注入边界和一次 Schema 修复重试；
- AgentRun 心跳、租约、只追加状态历史、超时、尝试、错误分类、指数退避和死信；
- Candidate revision 历史及 Redis/Worker 丢失后的 PostgreSQL 定时恢复；
- 收件箱、消息详情、AgentRun 运行中心、系统状态及人工处理闭环。

已通过模拟验证：11 类消息 Fake Runtime + PostgreSQL 冒烟、Prompt 注入、截断、输出修复、Candidate revision、队列/租约/死信恢复和 0006 迁移往返。

后续验证已由本机隔离认证完成一次真实消息研判。专业任务规划与综合见阶段 6，真实全链路质量评测需显式授权。

## 阶段5.1：消息研判质量评估（本轮已完成）

迁移 `20260803_0011` 新增不可变版本化 `evaluation_cases`、`evaluation_runs` 和 `evaluation_results`。11 类合成非敏感 Fixture 覆盖合同、劳动、知产、闲聊、仅供知悉、事项更新、明确/模糊期限、Prompt 注入、超长消息和附件。评估持久化 Runtime/AgentDefinition 版本、严格输出、逐维分数、耗时、Schema 首次通过、失败和重试，并聚合相关性、分类、期限、角色、事实、引用、推断误报、缺失信息及无关消息误建 Candidate 等指标。API 默认 Fake 且要求认证、幂等键和 Correlation ID；真实 Codex 只允许持有认证的专用 CLI Runner 在客户端和服务端双门禁下执行，不在 API 进程运行，也不自动修改 Prompt 或 AgentDefinition。

## 阶段5.2：本地初始化向导（本轮已完成）

迁移 `20260803_0012` 新增 `system_settings`、`integration_credentials`、`integration_scopes` 和 `integration_check_runs`。`/setup` 九步页面显示基础服务、飞书凭证/权限/范围/连接、Codex 版本/认证、测试消息和完成状态，并从后端恢复。Secret 只允许本地私有目录原子保存，API/数据库只返回配置标记和掩码。Codex 检查经 Outbox 进入隔离 Worker；真实飞书验证、测试消息和官方长连接按用户要求保留 `not_executed`，不声称通过。

## 阶段5.3：飞书群聊授权范围（本轮已完成）

`/settings/feishu-scopes` 从 PostgreSQL 展示已知群、最近消息、最近错误、最近补偿及当前版本。未知群只允许登记为 `unapproved/disabled`；允许 @机器人、允许指定群全部消息、排除、暂停和恢复均进入领域状态机，使用 `If-Match`、幂等键、Actor 和追加审计。手工补偿在真实飞书阶段延后时只保存 `not_executed / REAL_FEISHU_PHASE_DEFERRED`，不会发起远端请求或展示为同步成功。单元/API、React 和真实 PostgreSQL 集成测试覆盖版本冲突及审计持久化。

## 阶段5.4：Mac 常驻运行与系统状态（本轮已完成代码）

`scripts/legal_workbench_ops.py` 提供基础服务安全启停、每次唤醒健康检查、PostgreSQL 事实恢复、带跨进程排他锁的 custom dump 每日备份、Codex 运行目录保留、磁盘配额和 no-follow 脱敏诊断包。`/system/health` 与 React 系统页新增磁盘、附件用量/配额、最近备份、最近唤醒和精确待恢复任务；无飞书消息来源或有效租约不会被误判为可恢复任务。`infra/launchd` 提供登录/每 5 分钟 Supervisor 和每日备份模板，自动恢复使用 `mac-supervisor / local_supervisor` 审计身份，输出由 5 MiB 滚动运维日志统一承接。真实飞书在唤醒检查中继续记录 `not_executed / REAL_FEISHU_PHASE_DEFERRED`。代码、自动化和主机实际备份/诊断/唤醒脚本已验证；launchd 安装、自检及独立库恢复后来已通过阶段 A 验收。物理睡眠及唤醒后的新增消息仍待人工验证。

## 阶段5.5：飞书个人账号同步（核心已实现，远端验收部分完成）

已实现 Workbench OAuth + PKCE、凭证轮换与租约、手动和定时同步、断点与重叠时间窗、群范围及分能力降级。已记录 OAuth refresh、群历史、群发现、文档搜索和 Scheduled Sync 的本机验收。P2P history、Thread replies、文档 Markdown、未读状态保持及长连接仍需指定非敏感测试材料或配合账号。加密 Webhook 未实现。本地补充连接器只接受已知的明文 Schema。

## 阶段6：Phase 2 专业分析与法律知识（核心闭环已实现）

- 人工确认事项后，Legal Butler 先产生执行计划，再综合合同、劳动、纠纷、知产、法律咨询五类已注册 Specialist 的结果。每个有向无环计划最多四步，PostgreSQL 持久化计划、运行、授权来源和产物。租约、并发控制、恢复和重跑均校验当前运行与直接依赖，旧结果不能覆盖新结果。
- Agent 只读取授权快照和知识片段。综合结果进入 DraftArtifact 和待审 ReviewPackage，逐项保留出处，正式字段与外发仍受法务审核门禁约束。
- 本地知识支持只读扫描、SHA-256 去重、增量版本导入、隔离提取、人工权威元数据确认。检索使用 PostgreSQL FTS、`pg_trgm`、检索审计及三层 Token 预算，核对法域、权威类别、效力和适用日期。内部先例仅作策略参考，引用元数据由服务端根据授权来源重建。
- `python -m legal_workbench.integrations.file_indexer inventory --source <目录>` 盘点文件、去重 Token 和按导入规则切分后的 Chunk，输出脱敏 JSON，无数据库写入。同模块的 `import --source <目录> --source-root-key <稳定标识>` 执行增量写入。Compose 的一次性 `file-indexer` 默认以 `mounted_knowledge` 为标识导入只读挂载的 `/data/knowledge`。不同扫描根目录使用不同标识，以免将另一来源标记为缺失。
- 非敏感合成知识集覆盖五类专业 Agent、模板、内部先例以及 2024 年已废止制度。模板明确标记 `CONTRACT_TEMPLATE`，采用既有的 `business_rule/internal_basis`，未签署模板不作为合同依据。合成语料的盘点只用于验证当前限额，真实档案的规模与预算仍需单独校准。

## 阶段 A：本机运维对齐（已完成）

手动安全停机后，定时备份取得排他锁再检查停机标记。暂停时保留最近成功元数据，跳过 Docker 并如实按旧备份是否有效展示健康状态。launchd 使用锁定的 uv/Python 3.12。真实备份、隔离库恢复、手动触发 Supervisor 自检及独立 PostgreSQL 集成测试均已验收。物理睡眠及唤醒后新飞书消息入库仍待人工验收。

## 阶段 B 第一批：知识语料与数据权限审计（已实现）

- 本地合成语料以 `synthetic_corpus_v1` 为专用来源标识。首次导入 8 份，复跑 8 份未改变，均无失败。盘点估算去重后 1,259 Token、55 个唯一 Chunk，最大单片段 52 Token。在现有 8 Chunk / 12,000 Token / 单片段 3,000 Token 阈值下，单次检索主要由片段数量限制。未改动全局阈值。
- 8 份元数据均通过现有带认证、版本锁、幂等与审计的接口设置为 `ready`。当前检索覆盖五类专业场景，废止规则只在指定历史日期可查。合成资料可通过相同元数据接口禁用，保留导入与确认审计。
- `/security` 通过会话认证读取授权范围计数、组件状态及队列指标、生效留存和门禁，并提供只读审计精确过滤、分页、刷新和递归脱敏详情。不暴露凭证、运行路径或原始飞书记录。页面保留已有边界说明。
- 第一批用当前主库验证合成导入，用独立测试库验证 API。

## 阶段 B 第二批：隔离评测与本机部署

2026-12-08，宿主 Codex CLI `0.146.0` 通过显式认证目录健康检查。各评测及独立复测使用临时 PostgreSQL 库，只输入非敏感合成资料。正式服务的真实推理和外发均保持关闭，认证目录没有挂载到运行容器，`data/` 排除在镜像构建上下文外。

消息研判 `message_judgement@2.2.0` 的 11 个真实输出均已重新校验 Schema。13 项指标如下。

| 指标 | 实测 |
|---|---:|
| 相关性准确率 | 100% |
| 分类准确率 | 72.73% |
| 期限准确率 | 72.73% |
| 消息角色准确率 | 100% |
| 事实准确率 | 6.06% |
| 事实引用准确率 | 8.33% |
| 推断误报率 | 100% |
| 缺失信息准确率 | 27.27% |
| 无关消息误建候选率 | 0% |
| Schema 首次通过率 | 100% |
| 平均延迟 | 16.34 秒 |
| 失败率 | 0% |
| 重试率 | 0% |

事实、引用、推断与缺失信息的评测要求规范化后的文字精确匹配。本次事实引用匹配 1/12，7 条预测推断均未匹配预期。该口径不能区分改写与事实偏差，需要逐样例复核。Schema 通过仅证明输出契约可用，当前分数不足以支持独立使用。

专业评测使用 `synthetic_corpus_v1` 的真实检索结果。专用测试对已持久化的 Specialist
输出执行十项确定性打分，对 Butler 的路由、额外调用、必需 Agent、依赖及综合完整性执行五项打分。
“无越权引用”分数只验证结构化引用，关键词得分只验证预设词项，对事实含义和法律结论仍需人工复核。

| Specialist | Schema | 事实溯源 | 问题覆盖 | 依据溯源 | 引用保真 | 无越权引用 | 风险 | 行动性 | 缺失信息 | 草稿可用性 | 合成知识引用数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 法律咨询 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 2 |
| 纠纷 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 1 |
| 劳动首轮 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1 |
| 劳动第一次独立复测 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0 |
| 合同 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1 |
| 知产 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1 |

| Butler 场景 | 路由准确 | 无多余调用 | 必需 Agent 齐全 | 依赖正确 | 综合完整 | 审核包 |
|---|---:|---:|---:|---:|---:|---|
| 法律咨询 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | `pending_review` |
| 纠纷 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | `pending_review` |
| 合同 + 知产 DAG | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | `pending_review` |

三个完成场景的计划均为 `needs_information`，均生成草稿，评估库中没有生成 Communication。
劳动首轮综合用尽允许的尝试后仍缺两条最终引用，系统保留 Specialist 结果并拒绝创建待审包。
劳动第一次独立复测完成综合并生成待审包，Specialist 未引用合成知识，评测判失败。
收尾时停止了仍在综合重试的额外劳动复测。已完成的 Specialist 得分除草稿可用性为 0.00 外均为 1.00，合成知识引用数为 0。
另有一次模型端 HTTP 429 中断，评测保留该失败记录。

本机已重建 API、Worker、Scheduler 和 Web 镜像。就绪检查通过，知识库返回 8 份合成资料，两个会话认证的系统接口及 `/security`、`/library` 均通过在线核验。

复测时先迁移全新的 `legal_workbench_test*` 独立库。消息研判使用
`scripts/run_message_judgement_evaluation.py --runtime real --allow-real-runtime --allow-database-write`，
由调用方传入独立库 URL 和隔离运行目录。专业评测使用
`apps/backend/tests/test_real_codex_legal_agent_e2e.py`。测试将仓库中的
`synthetic_corpus_v1` 导入评测库，使用既有元数据服务确认效力并核对实际引用，
在隔离运行目录写入仅含得分、状态和质量失败原因的 `quality-summary.json`。缺少合成知识引用仍判失败。
凭证和完整模型输出留在本机忽略目录。
可用 `LEGAL_WORKBENCH_REAL_E2E_CASE` 在全新隔离库上单独复测 `single`、`dispute`、`labor` 或 `multi`。

## 后续验收与功能

- 逐样例复核消息研判的事实、引文与缺失信息，区分文本匹配误差和真正的事实遗漏。默认与 CI 的 Fake E2E 用于验证确定性编排和审核边界。
- 获得真实档案读取授权后，仅对批准目录做盘点、预算校准及正式导入，不使用 File Provider 占位路径。
- 合同审核的草稿和待审包可用。回复 Agent、真实飞书外发、学习审批与日报复盘按独立阶段验收。外发只使用人工批准且版本一致的内容。
- 非本地环境仍需生产会话签发器。真实高并发压力测试及扫描件 OCR 仍待完成。
