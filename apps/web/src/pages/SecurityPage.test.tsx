import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SecurityPage from './SecurityPage';
import { ApiError, legalApi } from '../services/api';
import type { DataBoundaries } from '../types/api';

const date = '2026-12-07T16:55:00Z';
const snapshot: DataBoundaries = {
  accessAndScopes: {
    actorId: 'synthetic-operator', actorSource: 'local_session', environment: 'local',
    enableRealFeishu: false, enableExternalSend: false, feishuEventSource: 'webhook',
    feishuReceiveDirectMessages: true, feishuGroupMentionsOnly: true,
    feishuConfiguredGroupAllMessages: false,
    feishuGroupScopeCounts: { allowed: 4, excluded: 2 },
    feishuPersonalAuthorizationCounts: { connected: 1 },
  },
  syncAndQueueHealth: {
    observedAt: date, components: { postgresql: 'normal' }, outboxPending: 3,
    outboxDeadLetters: 2, pendingRecovery: 0, lastBackupAt: date,
    lastBackupStatus: 'succeeded', lastWakeCheckAt: null,
  },
  retentionAndGates: {
    backupRetentionDays: 14, backupMaxAgeHours: 36, codexRunRetentionDays: 14,
    attachmentQuotaBytes: 1024 ** 3, minimumDiskFreeBytes: 5 * 1024 ** 3,
    knowledgeImportMaxFileBytes: 100 * 1024 ** 2,
    knowledgeBudget: { maxChunks: 8, maxTokens: 12000, maxSingleChunkTokens: 3000 },
    enableRealFeishu: false, enableRealCodex: false, enableExternalSend: false,
  },
  auditSummary: { total: 23, latestAt: date, aggregateTypes: ['knowledge_document'] },
};
const event = {
  id: 'audit-1', aggregateType: 'knowledge_document', aggregateId: 'synthetic-document',
  eventType: 'metadata_updated', actorId: 'synthetic-operator', actorSource: 'local_session',
  correlationId: 'synthetic-corr', createdAt: date, payload: { secret: '[REDACTED]' },
};

function showPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><SecurityPage /></QueryClientProvider>);
}

describe('Security page', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('shows independent loading states until scoped requests resolve', () => {
    vi.spyOn(legalApi, 'getDataBoundaries').mockImplementation(() => new Promise(() => undefined));
    vi.spyOn(legalApi, 'listAuditEvents').mockImplementation(() => new Promise(() => undefined));
    showPage();
    expect(screen.getByText('正在读取数据边界')).toBeInTheDocument();
    expect(screen.getByText('正在读取审计事件')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '已在界面与代码中落实的边界' })).toBeInTheDocument();
  });

  it('shows configured scopes, real metrics and redacted event details', async () => {
    vi.spyOn(legalApi, 'getDataBoundaries').mockResolvedValue(snapshot);
    vi.spyOn(legalApi, 'listAuditEvents').mockResolvedValue({ total: 1, items: [event] });
    showPage();
    expect(await screen.findByText('允许 4')).toBeInTheDocument();
    expect(screen.getByText('PostgreSQL · 正常')).toBeInTheDocument();
    expect(screen.getByText('12,000')).toBeInTheDocument();
    expect(await screen.findByText('metadata_updated')).toBeInTheDocument();
    const details = screen.getByText('事件详情');
    fireEvent.click(details);
    expect(screen.getByText(/\[REDACTED\]/)).toBeInTheDocument();
    expect(screen.getByText('synthetic-document')).toBeInTheDocument();
  });

  it('pages through matched events and resets offset with exact filters', async () => {
    vi.spyOn(legalApi, 'getDataBoundaries').mockResolvedValue(snapshot);
    const list = vi.spyOn(legalApi, 'listAuditEvents').mockImplementation(async (filters) => (
      filters.actorId ? { total: 0, items: [] } : { total: 23, items: [event] }
    ));
    showPage();
    await screen.findByText('metadata_updated');
    fireEvent.click(screen.getByTitle('2'));
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 20, limit: 20 }), expect.any(AbortSignal),
    ));
    fireEvent.change(screen.getByRole('textbox', { name: 'Actor' }), { target: { value: ' other-actor ' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Correlation ID' }), { target: { value: 'corr-23' } });
    fireEvent.click(screen.getByRole('button', { name: '应用筛选' }));
    expect(await screen.findByText('当前条件下没有审计事件')).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith(
      expect.objectContaining({ actorId: 'other-actor', correlationId: 'corr-23', offset: 0 }),
      expect.any(AbortSignal),
    );
  });

  it('labels forbidden audit reads and can retry a transient summary error', async () => {
    const summary = vi.spyOn(legalApi, 'getDataBoundaries')
      .mockRejectedValueOnce(new Error('temporary')).mockResolvedValue(snapshot);
    const list = vi.spyOn(legalApi, 'listAuditEvents')
      .mockRejectedValueOnce(new ApiError('forbidden', 403)).mockResolvedValue({ total: 0, items: [] });
    showPage();
    const summaryAlert = (await screen.findByText('读取失败')).closest('[role="alert"]') as HTMLElement;
    expect(await screen.findByText('没有访问权限')).toBeInTheDocument();
    fireEvent.click(within(summaryAlert).getByRole('button', { name: '重试' }));
    expect(await screen.findByText('连接与授权范围')).toBeInTheDocument();
    expect(summary).toHaveBeenCalledTimes(2);
    const auditAlert = screen.getByText('没有访问权限').closest('[role="alert"]') as HTMLElement;
    fireEvent.click(within(auditAlert).getByRole('button', { name: '重试' }));
    expect(await screen.findByText('当前条件下没有审计事件')).toBeInTheDocument();
    expect(list).toHaveBeenCalledTimes(2);
  });
});
