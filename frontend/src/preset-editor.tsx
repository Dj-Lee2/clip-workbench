import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { errorText, request } from './api';
import { Button, ErrorNotice, Modal } from './components';
import { presetPayload } from './model';
import { useRouter } from './router';
import { useStore } from './store';
import type { Preset } from './types';
import { ShortsStarterChooser } from './shorts-starters';

export const isCustomPreset = (id: string) => /^[a-f0-9]{32}$/.test(id);
const same = (a: Preset, b: Preset) => JSON.stringify(presetPayload(a)) === JSON.stringify(presetPayload(b));
interface Editor {
  edit: Preset | null; dirty: boolean; busy: boolean; error: string; pendingReadback: boolean; pendingDeletion: boolean;
  change: <K extends keyof Preset>(key: K, value: Preset[K]) => void;
  select: (preset: Preset) => void; create: () => void; duplicate: () => void; openStarters: () => void; starterRevision: number;
  createFromTemplate: (preset: Preset) => void;
  save: () => Promise<Preset | null>; saveAndApply: () => Promise<void>; apply: () => void; askDelete: () => void;
}
const Context = createContext<Editor | null>(null);
export function PresetEditorProvider({ children }: { children: ReactNode }) {
  const { boot, updatePresets, draft, setDraft, setToast, studioStyle, setStudioStyle } = useStore();
  const { go } = useRouter();
  const studioChosen = boot?.presets.find(item => item.id === draft.preset_id);
  const liveStudio = useRef({ style: studioStyle, chosen: studioChosen });
  useLayoutEffect(() => { liveStudio.current = { style: studioStyle, chosen: studioChosen }; }, [studioStyle, studioChosen]);
  const [edit, setEdit] = useState<Preset | null>(null);
  const [original, setOriginal] = useState<Preset | null>(null);
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const [error, setError] = useState('');
  // Remember an acknowledged write if its readback fails. Retry GET, never repeat POST/DELETE.
  const [pending, setPending] = useState<Preset | null>(null);
  const [deleted, setDeleted] = useState<string | null>(null);
  const [transition, setTransition] = useState<(() => void) | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [confirmApply, setConfirmApply] = useState<Preset | null>(null);
  const [startersOpen, setStartersOpen] = useState(false);
  const [starterRevision, setStarterRevision] = useState(0);
  const dirty = !!edit && (!original || !same(edit, original));
  useEffect(() => {
    if (!edit && boot?.presets[0]) { setEdit({ ...boot.presets[0] }); setOriginal(boot.presets[0]); }
  }, [boot?.presets, edit]);
  useEffect(() => {
    if (!dirty && !busy && !pending && !deleted) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, busy, pending, deleted]);
  const open = (preset: Preset) => {
    setEdit({ ...preset }); setOriginal(preset.id ? preset : null); setError(''); setPending(null); setDeleted(null); go('/presets');
  };
  const guard = (action: () => void) => {
    if (locked.current) return;
    if (dirty || pending || deleted) setTransition(() => action); else action();
  };
  const select = (preset: Preset) => {
    if (edit?.id === preset.id && !deleted) { go('/presets'); return; }
    guard(() => open(preset));
  };
  const create = () => {
    const base = boot?.presets[0];
    if (base) guard(() => open({ ...base, id: '', name: '새 프리셋', description: '직접 설정한 영상 스타일' }));
  };
  const createFromTemplate = (preset: Preset) => {
    // A detached editable copy only. Reuse dirty/readback/operation guards.
    const template = { ...preset, id: '' };
    guard(() => { open(template); setStarterRevision(value => value + 1); });
  };
  const duplicate = () => {
    if (edit) guard(() => open({ ...edit, id: '', name: `${edit.name.slice(0, 46)} 복사` }));
  };
  const read = async () => {
    const result = await request<{ items: Preset[] }>('/api/presets');
    if (!Array.isArray(result.items)) throw new Error('프리셋 목록 응답을 확인할 수 없습니다. 다시 시도해 주세요.');
    return result.items;
  };
  const save = async () => {
    if (!edit || locked.current || deleted) return null;
    if (!edit.name.trim()) { setError('프리셋 이름을 입력해 주세요.'); return null; }
    locked.current = true; setBusy(true); setError(''); setToast('');
    try {
      let saved = pending;
      if (!saved || !same(saved, { ...edit, name: edit.name.trim() })) {
        const update = isCustomPreset(edit.id);
        const acknowledged = await request<Preset>(update ? `/api/presets/${edit.id}` : '/api/presets', {
          method: update ? 'PUT' : 'POST', body: { ...presetPayload(edit), name: edit.name.trim() },
        });
        if (!isCustomPreset(acknowledged.id)) throw new Error('저장 응답의 프리셋 ID를 확인할 수 없습니다. 목록을 새로 확인해 주세요.');
        // The receipt identifies the write; GET must match what the user requested,
        // not a response that silently dropped an unsupported style field.
        saved = { ...edit, name: edit.name.trim(), id: acknowledged.id };
        setPending(saved); setEdit(saved);
      }
      const items = await read();
      const verified = items.find(item => item.id === saved.id);
      if (!verified || !same(verified, saved)) throw new Error('저장 결과를 아직 확인하지 못했습니다. 입력은 유지됩니다. 다시 저장해 확인해 주세요.');
      updatePresets(items);
      setEdit({ ...verified }); setOriginal(verified); setPending(null);
      setToast('프리셋을 저장했습니다.');
      return verified;
    } catch (failure) { setError(errorText(failure)); return null; }
    finally { locked.current = false; setBusy(false); }
  };
  const remove = async () => {
    if (!edit || !isCustomPreset(edit.id) || locked.current) return;
    locked.current = true; setBusy(true); setError(''); setToast('');
    try {
      if (deleted !== edit.id) {
        const result = await request<{ ok: boolean }>(`/api/presets/${edit.id}`, { method: 'DELETE' });
        if (result.ok !== true) throw new Error('프리셋 삭제를 확인하지 못했습니다.');
        setDeleted(edit.id);
      }
      const items = await read();
      if (items.some(item => item.id === edit.id)) throw new Error('삭제 결과를 아직 확인하지 못했습니다. 다시 확인해 주세요.');
      updatePresets(items);
      setDraft(current => current.preset_id === edit.id ? { ...current, preset_id: items[0]?.id || '' } : current);
      if (draft.preset_id === edit.id) setStudioStyle(items[0] || null);
      setEdit(items[0] || null); setOriginal(items[0] || null); setPending(null); setDeleted(null);
      setConfirmDelete(false); setToast('프리셋을 삭제했습니다. 영상과 제작 기록은 유지됩니다.');
    } catch (failure) { setError(errorText(failure)); }
    finally { locked.current = false; setBusy(false); }
  };
  const commitApply = (verified: Preset) => {
    if (locked.current) return;
    setStudioStyle({ ...verified }); setDraft(current => ({ ...current, preset_id: verified.id })); setConfirmApply(null); go('/studio');
  };
  const requestApply = (verified: Preset, beforeWrite?: Preset) => {
    // Navigation and Studio edits remain available while a save is in flight.
    // Read the latest committed state, never the invocation render's closure.
    const { style, chosen } = liveStudio.current;
    const unchangedBeforeWrite = !!(style && chosen && beforeWrite && chosen.id === beforeWrite.id && same(style, beforeWrite));
    if (style && (!chosen || (!same(style, chosen) && !unchangedBeforeWrite))) setConfirmApply(verified);
    else commitApply(verified);
  };
  const apply = () => {
    if (!edit?.id || dirty || locked.current || pending || deleted) return;
    requestApply(edit);
  };
  const saveAndApply = async () => {
    // A same-ID update can precede Studio's pristine-style synchronization.
    // Admit that unchanged baseline, but protect any intervening current edits.
    const beforeWrite = liveStudio.current.chosen;
    const verified = await save();
    if (verified) requestApply(verified, beforeWrite);
  };
  const value: Editor = { edit, dirty, busy, error, pendingReadback: !!pending || !!deleted, pendingDeletion: !!deleted,
    change: (key, value) => { if (!locked.current && !deleted) setEdit(current => current ? { ...current, [key]: value } : current); },
    select, create, createFromTemplate, duplicate, save, saveAndApply, apply, starterRevision,
    openStarters: () => { if (!locked.current) setStartersOpen(true); },
    askDelete: () => { if (!locked.current && edit && isCustomPreset(edit.id)) { setError(''); setConfirmDelete(true); } },
  };
  return <Context.Provider value={value}>{children}
    {startersOpen && <ShortsStarterChooser onClose={() => { setStartersOpen(false); requestAnimationFrame(() => {
      const trigger = document.querySelector<HTMLButtonElement>('.shorts-chooser-trigger');
      const visible = trigger && trigger.getBoundingClientRect().left >= 0 && trigger.getBoundingClientRect().right <= window.innerWidth;
      if (visible) trigger.focus(); else document.querySelector<HTMLButtonElement>('.mobile-header button')?.focus();
    }); }} onBlank={() => { setStartersOpen(false); create(); }} onSelect={preset => {
      setStartersOpen(false);
      guard(() => { open({ ...preset, id: '' }); setStarterRevision(value => value + 1); requestAnimationFrame(() => document.querySelector<HTMLElement>('.preset-workspace h1')?.focus()); });
    }} />}
    {confirmApply && <Modal title="영상 제작의 스타일을 바꿀까요?" onClose={() => setConfirmApply(null)}><p>영상 제작 화면에 저장하지 않은 스타일 조정이 있습니다. 적용하면 해당 스타일만 바뀝니다. 영상 파일과 제목·대본·구간은 유지됩니다.</p><div className="modal-actions"><Button onClick={() => setConfirmApply(null)}>계속 편집</Button><Button className="primary" onClick={() => commitApply(confirmApply)}>프리셋 적용</Button></div></Modal>}
    {transition && <Modal title="저장하지 않은 변경이 있습니다" onClose={() => setTransition(null)}><p>다른 프리셋을 열면 현재 편집 내용이 사라집니다. 화면만 이동한 경우에는 편집 내용이 유지됩니다.</p><div className="modal-actions"><Button onClick={() => setTransition(null)}>계속 편집</Button><Button className="primary" onClick={() => { transition(); setTransition(null); }}>변경 버리고 이동</Button></div></Modal>}
    {confirmDelete && <Modal title="프리셋을 삭제할까요?" busy={busy} onClose={() => setConfirmDelete(false)}><p className="modal-context">{edit?.name}</p><p>저장한 프리셋만 삭제합니다. 원본 파일, 완성 영상, 기존 제작 기록의 스타일은 바뀌지 않습니다.{dirty ? ' 저장하지 않은 편집 내용도 버립니다.' : ''}</p><ErrorNotice>{error}</ErrorNotice><div className="modal-actions"><Button disabled={busy} onClick={() => setConfirmDelete(false)}>취소</Button><Button className="danger" busy={busy} onClick={() => void remove()}>{busy ? '삭제 확인 중…' : '삭제 확인'}</Button></div></Modal>}
  </Context.Provider>;
}
export function usePresetEditor() { const value = useContext(Context); if (!value) throw new Error('PresetEditorProvider required'); return value; }
