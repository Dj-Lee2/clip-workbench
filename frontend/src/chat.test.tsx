// @vitest-environment jsdom
// Synthetic contract fixtures only; these tests do not call a model or claim live inference.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ChatPanel, ChatProvider, ChatSidebar, privateImageUrl, useChat } from './chat';
import type { ChatContext, Conversation, MessageRequest, Turn } from './chat-types';
import type { Job } from './types';

const mock = vi.hoisted(() => ({ request: vi.fn(), jobs: [] as Job[], updateJobs: vi.fn() }));
vi.mock('./api', async importOriginal => ({ ...await importOriginal<typeof import('./api')>(), request: mock.request }));
import { ApiError } from './api';
vi.mock('./store', () => ({ useStore: () => ({ jobs: mock.jobs, updateJobs: mock.updateJobs, pollError: '', boot: null, run: vi.fn(), actions: {} }) }));
const first = '1'.repeat(32); const second = '2'.repeat(32); const jobId = '3'.repeat(32);
const context: ChatContext = { preset: { name: 'fixture', description: '', background: '#ffffff', title_color: '#111111', caption_color: '#222222', accent: '#333333', caption_y: .7, font_size: 36, fit: 'contain' }, title: '제목', script: '', project_name: '', start: 0, end: null, mute_original: false, asset_id: null };
const empty = (id = first): Conversation => ({ id, title: id === first ? '첫 대화' : '두번째 대화', mode: 'preset', revision: 0, created_at: '2026-01-01', updated_at: '2026-01-01', job_ids: [], turns: [] });
let records: Record<string, Conversation>;
let sendImpl: (id: string, body: MessageRequest) => Promise<{ conversation: Conversation; turn: Turn }>;
let observed: ReturnType<typeof useChat>;
const apply = vi.fn(() => true);
function Controls() {
  const chat = useChat(); observed = chat;
  return <><button onClick={() => void chat?.selectConversation('preset', second)}>다른 대화 선택</button><button onClick={() => void chat?.attachJob('preset', jobId, first)}>기록 연결</button></>;
}
function Fixture({ value = context, active = true, identity, busy = false }: { value?: ChatContext; active?: boolean; identity?: string; busy?: boolean }) { return <ChatProvider><Controls /><ChatSidebar /><ChatPanel mode="preset" context={value} contextIdentity={identity} applyProposal={apply} active={active} busy={busy} /></ChatProvider>; }
function complete(id: string, body: MessageRequest) {
  const turn: Turn = { id: body.request_id, user_text: body.message, assistant_text: '<b>실제 응답 자리의 테스트 문자</b>', state: 'completed', error: null, proposal: { preset_patch: { font_size: 48 }, draft_patch: {}, suggest_render: false }, context: body.context, attachments: [], created_at: '2026-01-01' };
  records[id] = { ...records[id], revision: records[id].revision + 1, turns: [...records[id].turns, turn] };
  return { conversation: records[id], turn };
}
beforeEach(() => {
  records = { [first]: empty(), [second]: empty(second) }; observed = null;
  mock.jobs = []; mock.updateJobs.mockReset(); mock.request.mockReset(); apply.mockReset().mockReturnValue(true);
  sendImpl = async (id, body) => complete(id, body);
  mock.request.mockImplementation(async (path: string, options?: { method?: string; body?: any }) => {
    if (path === '/api/chat/status') return { enabled: true, provider: 'OpenAI', model: 'fixture', limits: { max_message_chars: 3000, max_attachments: 2 }, remaining: {}, privacy_notice: 'fixture' };
    if (path === '/api/chat/conversations?mode=preset') return { items: Object.values(records) };
    if (path === '/api/chat/conversations?mode=studio') return { items: [] };
    const id = path.split('/')[4];
    if (path.endsWith('/messages')) return sendImpl(id, options!.body);
    if (path.endsWith('/jobs')) { records[id] = { ...records[id], revision: records[id].revision + 1, job_ids: [options!.body.job_id] }; return records[id]; }
    if (path.startsWith('/api/chat/conversations/')) return records[id];
    if (path === `/api/jobs/${jobId}`) return { id: jobId, status: 'queued', message: 'fixture queue', progress: 0 };
    throw new Error(`unexpected fixture request: ${path}`);
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const posts = () => mock.request.mock.calls.filter(([path]) => path.endsWith('/messages'));
async function ready() { await screen.findByRole('heading', { name: '첫 대화' }); await waitFor(() => expect(observed?.status?.enabled).toBe(true)); }
function compose(text = '더 크게') { fireEvent.change(screen.getByLabelText('AI에게 요청할 내용'), { target: { value: text } }); }
function agree() { fireEvent.click(screen.getByRole('checkbox', { name: '외부 AI 전송에 동의합니다' })); }

describe('chat real API contract (synthetic fixtures)', () => {
  it('does not release an uncertain replay after HTTP 409 and absent GET', async () => {
    let count = 0; sendImpl = async () => { if (++count === 1) throw new Error('lost'); throw new ApiError('conflict', 409); };
    render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('lost'); fireEvent.click(screen.getByRole('button', { name: '같은 요청 재확인' }));
    await screen.findByText('conflict'); fireEvent.click(screen.getByRole('button', { name: '처리 상태 확인' }));
    await screen.findByText('서버에 저장된 대화를 확인했습니다.');
    expect((screen.getByRole('button', { name: '보내기' }) as HTMLButtonElement).disabled).toBe(true);
    expect(posts()).toHaveLength(2); expect(posts()[1][1].body).toEqual(posts()[0][1].body);
  });
  it('does not replace a prior request identity when a later request uses another preset', async () => {
    sendImpl = async (id, body) => { complete(id, body); throw new Error('lost'); };
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('lost'); fireEvent.click(screen.getByRole('button', { name: '처리 상태 확인' })); await screen.findByRole('button', { name: '제안 반영' });
    ui.rerender(<Fixture identity="preset-b" />); compose('second'); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('lost'); fireEvent.click(screen.getByRole('button', { name: '처리 상태 확인' }));
    await waitFor(() => expect(screen.getAllByRole('button', { name: '제안 반영' })).toHaveLength(2));
    fireEvent.click(screen.getAllByRole('button', { name: '제안 반영' })[0]); expect(apply).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole('button', { name: '제안 반영' })[1]); expect(apply).toHaveBeenCalledTimes(1);
  });
  it('does not trust recovered proposals after full remount without a local receipt', async () => {
    sendImpl = async (id, body) => { complete(id, body); throw new Error('lost'); };
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('lost'); ui.unmount(); render(<Fixture identity="preset-a" />); await ready();
    fireEvent.click(await screen.findByRole('button', { name: '제안 반영' })); expect(apply).not.toHaveBeenCalled(); expect(posts()).toHaveLength(1);
  });
  it.each([409, 422])('recovers a definitive %i rejection with fresh revision and explicit new ID', async status => {
    sendImpl = async () => { throw new ApiError('rejected', status); };
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose('preserved'); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('rejected'); records[first] = { ...records[first], revision: 8 };
    fireEvent.click(screen.getByRole('button', { name: '처리 상태 확인' }));
    await screen.findByText('서버에 저장된 대화를 확인했습니다.');
    expect(posts()).toHaveLength(1);
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('preserved');
    expect((screen.getByRole('button', { name: '보내기' }) as HTMLButtonElement).disabled).toBe(false);
    sendImpl = async (id, body) => complete(id, body);
    ui.rerender(<Fixture identity="preset-a" value={{ ...context, title: 'corrected' }} />);
    fireEvent.click(screen.getByRole('button', { name: '보내기' })); await screen.findByRole('button', { name: '제안 반영' });
    expect(posts()).toHaveLength(2); expect(posts()[1][1].body.request_id).not.toBe(posts()[0][1].body.request_id);
    expect(posts()[1][1].body.expected_revision).toBe(8); expect(posts()[1][1].body.context.title).toBe('corrected');
  });
  it('applies GET recovered lost success only with its original request identity', async () => {
    sendImpl = async (id, body) => { complete(id, body); throw new Error('lost response'); };
    render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('lost response'); fireEvent.click(screen.getByRole('button', { name: '처리 상태 확인' }));
    await screen.findByRole('button', { name: '제안 반영' }); fireEvent.click(screen.getByRole('button', { name: '제안 반영' }));
    expect(apply).toHaveBeenCalledTimes(1); expect(posts()).toHaveLength(1);
  });

  it('rejects another preset identity even when serialized settings are identical', async () => {
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByRole('button', { name: '제안 반영' }); ui.rerender(<Fixture identity="preset-b" />);
    fireEvent.click(screen.getByRole('button', { name: '제안 반영' }));
    await screen.findByText('현재 설정이 바뀌어 반영하지 않았습니다. 새 설정으로 다시 요청해 주세요.'); expect(apply).not.toHaveBeenCalled();
  });
  it('blocks proposal application while a native save is in flight', async () => {
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByRole('button', { name: '제안 반영' }); ui.rerender(<Fixture identity="preset-a" busy />);
    expect((screen.getByRole('button', { name: '제안 반영' }) as HTMLButtonElement).disabled).toBe(true); expect(apply).not.toHaveBeenCalled();
  });
  it('retains original identity across an explicit exact replay', async () => {
    let attempts = 0; sendImpl = async (id, body) => { if (++attempts === 1) throw new Error('fixture timeout'); return complete(id, body); };
    const ui = render(<Fixture identity="preset-a" />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('fixture timeout'); ui.rerender(<Fixture identity="preset-b" />); fireEvent.click(screen.getByRole('button', { name: '같은 요청 재확인' }));
    await screen.findByRole('button', { name: '제안 반영' }); fireEvent.click(screen.getByRole('button', { name: '제안 반영' })); expect(apply).not.toHaveBeenCalled();
  });
  it('is nullable and leaves old harnesses without ChatProvider intact', () => {
    render(<ChatPanel mode="preset" context={context} applyProposal={apply} />);
    expect(screen.queryByRole('form')).toBeNull();
  });
  it('requires consent, keeps plain assistant text, and applies only explicitly', async () => {
    render(<Fixture />); await ready(); compose();
    expect((screen.getByRole('checkbox') as HTMLInputElement).checked).toBe(false);
    expect((screen.getByRole('button', { name: '보내기' }) as HTMLButtonElement).disabled).toBe(true);
    agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('<b>실제 응답 자리의 테스트 문자</b>');
    expect(document.querySelector('.chat-assistant-text b')).toBeNull(); expect(apply).not.toHaveBeenCalled();
    expect(posts()[0][1].timeout).toBe(75000);
    fireEvent.click(screen.getByRole('button', { name: '제안 반영' }));
    expect(apply).toHaveBeenCalledWith(expect.objectContaining({ preset_patch: { font_size: 48 } }), context);
  });
  it('does not submit Enter during IME composition or Shift+Enter', async () => {
    render(<Fixture />); await ready(); compose(); agree();
    const input = screen.getByLabelText('AI에게 요청할 내용');
    fireEvent.compositionStart(input); fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.compositionEnd(input); fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 }); expect(posts()).toHaveLength(0);
    fireEvent.keyDown(input, { key: 'Enter' }); await screen.findByText('<b>실제 응답 자리의 테스트 문자</b>'); expect(posts()).toHaveLength(1);
  });
  it('replays an immutable failed request and does not erase edited input', async () => {
    let attempts = 0; sendImpl = async (id, body) => { if (++attempts === 1) throw new Error('fixture disconnect'); return complete(id, body); };
    const ui = render(<Fixture />); await ready(); compose('원래 요청'); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('fixture disconnect');
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('원래 요청');
    compose('새로 편집한 입력'); ui.rerender(<Fixture value={{ ...context, title: '바뀐 제목' }} />);
    fireEvent.click(screen.getByRole('button', { name: '같은 요청 재확인' })); await screen.findByText('<b>실제 응답 자리의 테스트 문자</b>');
    expect(posts()).toHaveLength(2); expect(posts()[1][1].body).toEqual(posts()[0][1].body);
    expect(posts()[1][1].body.context.title).toBe('제목');
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('새로 편집한 입력');
  });
  it('does not overwrite the selected conversation when a previous send completes', async () => {
    let release!: () => void; sendImpl = async (id, body) => { await new Promise<void>(resolve => { release = resolve; }); return complete(id, body); };
    render(<Fixture />); await ready(); compose('첫 요청'); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await waitFor(() => expect(posts()).toHaveLength(1)); fireEvent.click(screen.getByRole('button', { name: '다른 대화 선택' }));
    await screen.findByRole('heading', { name: '두번째 대화' }); compose('다른 대화의 작성 중 입력');
    await act(async () => { release(); });
    expect(screen.queryByText('<b>실제 응답 자리의 테스트 문자</b>')).toBeNull();
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('다른 대화의 작성 중 입력');
    expect(observed?.activeIds.preset).toBe(second);
  });
  it('preserves inputs when the route becomes inactive during a send', async () => {
    let release!: () => void; sendImpl = async (id, body) => { await new Promise<void>(resolve => { release = resolve; }); return complete(id, body); };
    const ui = render(<Fixture />); await ready(); compose('보존할 입력'); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await waitFor(() => expect(posts()).toHaveLength(1)); ui.rerender(<Fixture active={false} />); await act(async () => release());
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('보존할 입력');
  });
  it('shows failed provider turns without a fabricated assistant answer', async () => {
    sendImpl = async (id, body) => { const result = complete(id, body); result.turn.state = 'failed'; result.turn.assistant_text = ''; result.turn.proposal = null; result.turn.error = 'fixture provider refused'; return result; };
    render(<Fixture />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await waitFor(() => expect(screen.getAllByText('fixture provider refused').length).toBeGreaterThan(0));
    expect(screen.queryByRole('button', { name: '제안 반영' })).toBeNull();
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('더 크게');
  });
  it('attaches a job to the captured conversation and verifies GET before resolving', async () => {
    render(<Fixture />); await ready(); fireEvent.click(screen.getByRole('button', { name: '다른 대화 선택' })); await screen.findByRole('heading', { name: '두번째 대화' });
    await act(async () => { await observed!.attachJob('preset', jobId, first); });
    const calls = mock.request.mock.calls; const index = calls.findIndex(([path]) => path === `/api/chat/conversations/${first}/jobs`);
    expect(index).toBeGreaterThan(-1); expect(calls[index + 1][0]).toBe(`/api/chat/conversations/${first}`);
    expect(observed?.activeIds.preset).toBe(second); expect(records[first].job_ids).toEqual([jobId]);
  });
  it('restores linked real job records for store polling', async () => {
    records[first].job_ids = [jobId]; render(<Fixture />); await ready();
    await waitFor(() => expect(mock.updateJobs).toHaveBeenCalledWith([expect.objectContaining({ id: jobId, status: 'queued' })]));
  });
  it('observes pending turns by GET without automatic message replay', async () => {
    sendImpl = async (id, body) => { const result = complete(id, body); result.turn.state = 'pending'; result.turn.assistant_text = ''; result.turn.proposal = null; return result; };
    render(<Fixture />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByText('응답을 기다리고 있습니다. 새 요청 없이 처리 상태를 확인합니다.');
    const before = mock.request.mock.calls.filter(([path]) => path === `/api/chat/conversations/${first}`).length;
    await waitFor(() => expect(mock.request.mock.calls.filter(([path]) => path === `/api/chat/conversations/${first}`).length).toBeGreaterThan(before), { timeout: 3500 });
    expect(posts()).toHaveLength(1);
    expect((screen.getByRole('button', { name: '보내기' }) as HTMLButtonElement).disabled).toBe(true);
  });
  it('keeps edited settings when the integration rejects a stale proposal', async () => {
    apply.mockReturnValue(false); render(<Fixture />); await ready(); compose(); agree(); fireEvent.click(screen.getByRole('button', { name: '보내기' }));
    await screen.findByRole('button', { name: '제안 반영' }); fireEvent.click(screen.getByRole('button', { name: '제안 반영' }));
    await screen.findByText('현재 설정이 바뀌어 반영하지 않았습니다. 새 설정으로 다시 요청해 주세요.');
    expect(apply).toHaveBeenCalledTimes(1);
  });
  it('preserves composer text after an attachment failure and accepts only private images', async () => {
    const original = mock.request.getMockImplementation()!;
    mock.request.mockImplementation(async (path, options) => { if (path === '/api/chat/attachments') throw new Error('fixture image rejected'); return original(path, options); });
    render(<Fixture />); await ready(); compose('이미지와 함께 보낼 내용');
    const input = screen.getByLabelText('참고 이미지 첨부');
    fireEvent.change(input, { target: { files: [new File(['fixture'], 'ref.png', { type: 'image/png' })] } });
    await screen.findByText('fixture image rejected');
    expect((screen.getByLabelText('AI에게 요청할 내용') as HTMLTextAreaElement).value).toBe('이미지와 함께 보낼 내용');
    expect(screen.queryByRole('img')).toBeNull();
    expect(mock.request.mock.calls.find(([path]) => path === '/api/chat/attachments')![1].body).toBeInstanceOf(FormData);
  });
  it('rejects remote/traversal image URLs and oversized uploads without sending', async () => {
    const image = { id: 'a'.repeat(32), url: `/api/chat/attachments/${'a'.repeat(32)}`, name: 'ref.png', bytes: 1, width: 1, height: 1 };
    expect(privateImageUrl(image)).toBe(image.url);
    expect(privateImageUrl({ ...image, url: `https://outside.test${image.url}` })).toBeNull();
    expect(privateImageUrl({ ...image, id: '../x' })).toBeNull();
    render(<Fixture />); await ready(); const file = new File(['x'], 'ref.png', { type: 'image/png' }); Object.defineProperty(file, 'size', { value: 4 * 1024 * 1024 + 1 });
    fireEvent.change(screen.getByLabelText('참고 이미지 첨부'), { target: { files: [file] } });
    await screen.findByText('JPEG·PNG·WebP 이미지, 파일당 4MiB 이하만 첨부할 수 있습니다.');
    expect(mock.request.mock.calls.some(([path]) => path === '/api/chat/attachments')).toBe(false);
    expect((screen.getByLabelText('참고 이미지 첨부') as HTMLInputElement).tabIndex).toBe(0);
  });
});
