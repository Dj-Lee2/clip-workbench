import { presetPayload } from './model';
import type { Draft, Preset } from './types';
import type { ChatContext, Proposal } from './chat-types';
export const contextSnapshot = (preset: Preset | null, draft: Draft): ChatContext | null => preset ? ({ preset: presetPayload(preset), title: draft.title, script: draft.script, project_name: draft.project_name, start: Number(draft.start), end: draft.end.trim() ? Number(draft.end) : null, mute_original: draft.mute_original, asset_id: draft.asset?.id || null }) : null;
const canonical = (value: unknown): string => JSON.stringify(value, (_key, item) => item && typeof item === 'object' && !Array.isArray(item) ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => a.localeCompare(b))) : item);
// Normalize only the two additive defaults; preserve every other context field.
const normalized = (context: ChatContext) => ({ ...context, preset: { ...context.preset, caption_style: context.preset.caption_style ?? 'box', title_style: context.preset.title_style ?? 'banner', font: context.preset.font ?? 'gothic' } });
export const sameContext = (a: ChatContext | null, b: ChatContext): boolean => !!a && canonical(normalized(a)) === canonical(normalized(b));
export function patchDraft(current: Draft, patch: Proposal['draft_patch']): Draft {
  const next = { ...current };
  for (const key of ['title', 'script', 'project_name'] as const) if (typeof patch[key] === 'string') next[key] = patch[key];
  if (typeof patch.mute_original === 'boolean') next.mute_original = patch.mute_original;
  if (typeof patch.start === 'number' && Number.isFinite(patch.start)) next.start = String(patch.start);
  if (typeof patch.end === 'number' && Number.isFinite(patch.end)) next.end = String(patch.end);
  return next;
}
