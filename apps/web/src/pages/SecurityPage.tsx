import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Descriptions, Empty, Form, Input, Pagination, Select, Spin, Tag, Typography } from 'antd';
import { useState } from 'react';
import type { ReactNode } from 'react';
import PageHeader from '../components/PageHeader';
import { legalApi, ApiError } from '../services/api';
import type { AuditEventFilters, DataBoundaries } from '../types/api';

const { Paragraph, Text, Title } = Typography;

const codedBoundaries = [
  {
    title: '对外沟通审核门禁',
    evidence: '界面与 API 契约',
    statement: '进入外发队列不等于已发送',
    detail: '界面仅允许已批准审核包请求入队，并继续显示排队状态；真实发送结果需由后端通信记录确认。',
  },
  {
    title: 'Agent 与人工决定分离',
    evidence: '界面语义',
    statement: 'Agent 运行完成不等于法律结论已确认',
    detail: '技术运行状态与审核决定分别展示，Agent 输出只作为待人工核对的结构化材料。',
  },
  {
    title: '接口失败显式呈现',
    evidence: '页面状态',
    statement: '失败不会静默替换为演示结果',
    detail: '接入接口的页面分别呈现加载、空、失败与重试；演示数据页面使用独立来源标识。',
  },
  {
    title: '人工作出的值保持优先',
    evidence: '表单门禁',
    statement: '人工修改不会被后续分析静默覆盖',
    detail: '待确认消息在编辑期间保留人工输入；需要重新分析时冻结确认动作并展示当前依据。',
  },
];

const pageSize = 20;
const componentLabels: Record<string, string> = {
  fastapi: 'API', postgresql: 'PostgreSQL', redis: 'Redis', celery_worker: 'Worker',
  celery_scheduler: 'Scheduler', disk: '磁盘', backup: '备份', feishu: '飞书',
};
const statusLabels: Record<string, string> = {
  normal: '正常', degraded: '降级', unavailable: '不可用', not_configured: '未配置',
  succeeded: '成功', paused: '已暂停', failed: '失败', stale: '已超期', missing: '缺失',
  unknown: '未知', unapproved: '待批准', allowed: '允许', excluded: '排除',
  connected: '已连接', refreshing: '刷新中', reauth_required: '需重新授权',
  expired: '已过期', permission_missing: '缺少权限', revoked: '已撤销',
};
const formatTime = (value: string | null) => value ? new Date(value).toLocaleString('zh-CN') : '暂无记录';
const flag = (value: boolean) => value ? '已启用' : '未启用';
const formatBytes = (bytes: number) => bytes >= 1024 ** 3
  ? `${(bytes / 1024 ** 3).toLocaleString('zh-CN')} GiB`
  : `${(bytes / 1024 ** 2).toLocaleString('zh-CN')} MiB`;

function StatRows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <Descriptions
      size="small"
      column={{ xs: 1, sm: 2, xl: 3 }}
      items={rows.map(([label, children]) => ({ key: label, label, children }))}
    />
  );
}

function QueryFailure({ error, retry }: { error: unknown; retry: () => void }) {
  const noAccess = error instanceof ApiError && [401, 403].includes(error.status);
  return (
    <Alert
      type={noAccess ? 'warning' : 'error'}
      showIcon
      message={noAccess ? '没有访问权限' : '读取失败'}
      description={noAccess ? '请确认当前会话有权查看系统审计。' : '暂时无法读取服务端记录。'}
      action={<Button aria-label="重试" onClick={retry}>重试</Button>}
    />
  );
}

function ScopeCounts({ counts }: { counts: Record<string, number> }) {
  return (
    <span className="security-tags">
      {Object.entries(counts).map(([name, count]) => (
        <Tag key={name}>{statusLabels[name] ?? name} {count}</Tag>
      ))}
    </span>
  );
}

function BoundarySnapshot({ data }: { data: DataBoundaries }) {
  const { accessAndScopes: access, syncAndQueueHealth: sync, retentionAndGates: rules } = data;
  return (
    <div className="security-snapshots">
      <Card title="连接与授权范围">
        <StatRows rows={[
          ['当前身份', access.actorId], ['身份来源', access.actorSource], ['运行环境', access.environment],
          ['飞书接入', flag(access.enableRealFeishu)], ['飞书事件入口', access.feishuEventSource],
          ['外发门禁', flag(access.enableExternalSend)],
          ['接收私聊', flag(access.feishuReceiveDirectMessages)],
          ['群聊仅提及', flag(access.feishuGroupMentionsOnly)],
          ['指定群全量', flag(access.feishuConfiguredGroupAllMessages)],
        ]} />
        <div className="security-tag-row"><Text type="secondary">群聊范围</Text><ScopeCounts counts={access.feishuGroupScopeCounts} /></div>
        <div className="security-tag-row"><Text type="secondary">个人授权</Text><ScopeCounts counts={access.feishuPersonalAuthorizationCounts} /></div>
      </Card>
      <Card title="同步与队列健康度">
        <div className="security-tags">
          {Object.entries(sync.components).map(([name, state]) => (
            <Tag key={name} color={state === 'normal' ? 'green' : state === 'degraded' ? 'orange' : undefined}>
              {componentLabels[name] ?? name} · {statusLabels[state] ?? state}
            </Tag>
          ))}
        </div>
        <StatRows rows={[
          ['Outbox 待投递', sync.outboxPending ?? '未知'],
          ['Outbox 未重排死信', sync.outboxDeadLetters ?? '未知'],
          ['Agent 待恢复', sync.pendingRecovery ?? '未知'],
          ['最近备份', `${formatTime(sync.lastBackupAt)} · ${statusLabels[sync.lastBackupStatus ?? 'unknown'] ?? sync.lastBackupStatus}`],
          ['最近唤醒检查', formatTime(sync.lastWakeCheckAt)],
          ['检查时间', formatTime(sync.observedAt)],
        ]} />
      </Card>
      <Card title="生效留存与门禁策略">
        <StatRows rows={[
          ['备份保留', `${rules.backupRetentionDays} 天`], ['备份有效期', `${rules.backupMaxAgeHours} 小时`],
          ['Codex 运行保留', `${rules.codexRunRetentionDays} 天`],
          ['附件总配额', formatBytes(rules.attachmentQuotaBytes)], ['最小磁盘余量', formatBytes(rules.minimumDiskFreeBytes)],
          ['知识单文件上限', formatBytes(rules.knowledgeImportMaxFileBytes)],
          ['真实飞书', flag(rules.enableRealFeishu)], ['真实 Codex', flag(rules.enableRealCodex)],
          ['允许外发', flag(rules.enableExternalSend)],
          ['检索片段上限', rules.knowledgeBudget.maxChunks],
          ['检索 Token 上限', rules.knowledgeBudget.maxTokens.toLocaleString('zh-CN')],
          ['单片段 Token 上限', rules.knowledgeBudget.maxSingleChunkTokens.toLocaleString('zh-CN')],
        ]} />
      </Card>
    </div>
  );
}

export default function SecurityPage() {
  const [form] = Form.useForm<AuditEventFilters>();
  const [filters, setFilters] = useState<AuditEventFilters>({});
  const [page, setPage] = useState(1);
  const boundaries = useQuery({
    queryKey: ['system', 'data-boundaries'],
    queryFn: ({ signal }) => legalApi.getDataBoundaries(signal),
    retry: false,
  });
  const events = useQuery({
    queryKey: ['system', 'audit-events', filters, page],
    queryFn: ({ signal }) => legalApi.listAuditEvents({ ...filters, limit: pageSize, offset: (page - 1) * pageSize }, signal),
    retry: false,
  });

  function applyFilters(values: AuditEventFilters) {
    setFilters({
      aggregateType: values.aggregateType?.trim() || undefined,
      eventType: values.eventType?.trim() || undefined,
      actorId: values.actorId?.trim() || undefined,
      correlationId: values.correlationId?.trim() || undefined,
    });
    setPage(1);
  }

  const aggregateTypes = boundaries.data?.auditSummary.aggregateTypes ?? [];
  const auditSummary = boundaries.isError ? undefined : boundaries.data?.auditSummary;

  return (
    <div className="page data-boundaries-page">
      <PageHeader eyebrow="系统与审计" title="数据边界" description="查看服务端当前的权限、留存策略和审计记录。" />
      {boundaries.isPending ? <div className="security-loading" role="status"><Spin size="small" /> 正在读取数据边界</div>
        : boundaries.isError ? <QueryFailure error={boundaries.error} retry={() => void boundaries.refetch()} />
        : <BoundarySnapshot data={boundaries.data} />}

      <section className="boundary-section" aria-labelledby="audit-events-title">
        <div className="boundary-section-heading">
          <Title id="audit-events-title" level={3}>只读审计事件记录</Title>
          {auditSummary && <Text type="secondary">全部 {auditSummary.total} 条 · 最近 {formatTime(auditSummary.latestAt)}</Text>}
        </div>
        <Card className="security-audit-card">
          <Form form={form} layout="vertical" className="security-audit-form" onFinish={applyFilters}>
            <Form.Item name="aggregateType" label="聚合类型">
              <Select allowClear aria-label="聚合类型" placeholder="全部类型" options={aggregateTypes.map(value => ({ value, label: value }))} />
            </Form.Item>
            <Form.Item name="eventType" label="事件类型"><Input maxLength={120} /></Form.Item>
            <Form.Item name="actorId" label="Actor"><Input maxLength={160} /></Form.Item>
            <Form.Item name="correlationId" label="Correlation ID"><Input maxLength={80} /></Form.Item>
            <div className="security-audit-actions">
              <Button type="primary" htmlType="submit">应用筛选</Button>
              <Button aria-label="清空" onClick={() => { form.resetFields(); applyFilters({}); }}>清空</Button>
              <Button aria-label="刷新" loading={events.isFetching || boundaries.isFetching} onClick={() => {
                void events.refetch();
                void boundaries.refetch();
              }}>刷新</Button>
            </div>
          </Form>
          {events.isPending ? <div className="security-loading" role="status"><Spin size="small" /> 正在读取审计事件</div>
            : events.isError ? <QueryFailure error={events.error} retry={() => void events.refetch()} />
            : <>
                {events.data.items.length === 0
                  ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前条件下没有审计事件" />
                  : <ul className="security-event-list">{events.data.items.map(event => (
                      <li key={event.id}>
                        <div className="security-event-heading"><Text strong>{event.eventType}</Text><Tag>{event.aggregateType}</Tag></div>
                        <Text type="secondary">{formatTime(event.createdAt)} · {event.actorId} · {event.actorSource}</Text>
                        <Text type="secondary">Correlation ID · {event.correlationId}</Text>
                        <details>
                          <summary>事件详情</summary>
                          <StatRows rows={[['事件 ID', event.id], ['聚合 ID', event.aggregateId]]} />
                          <pre>{JSON.stringify(event.payload, null, 2)}</pre>
                        </details>
                      </li>
                    ))}</ul>}
                {events.data.total > 0 && (
                  <Pagination
                    size="small"
                    current={page}
                    pageSize={pageSize}
                    total={events.data.total}
                    showSizeChanger={false}
                    showLessItems
                    onChange={setPage}
                    showTotal={(total) => `匹配 ${total} 条`}
                  />
                )}
              </>}
        </Card>
      </section>

      <section className="boundary-section" aria-labelledby="coded-boundaries-title">
        <div className="boundary-section-heading">
          <Title id="coded-boundaries-title" level={3}>已在界面与代码中落实的边界</Title>
        </div>
        <div className="boundary-capability-grid">
          {codedBoundaries.map((item) => (
            <Card className="boundary-capability-card" variant="borderless" key={item.title}>
              <div className="boundary-card-heading">
                <Title level={4}>{item.title}</Title>
                <Tag color="blue">{item.evidence}</Tag>
              </div>
              <Text strong>{item.statement}</Text>
              <Paragraph>{item.detail}</Paragraph>
            </Card>
          ))}
        </div>
      </section>
    </div>
  );
}
