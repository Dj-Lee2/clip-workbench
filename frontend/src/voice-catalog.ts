import { request } from './api';

export const CATALOG_PAGE_SIZE = 24;
export const MAX_CATALOG_VOICES = 20000;
export const TTS_TEMPOS = [0.9, 1, 1.1, 1.2] as const;
export interface CatalogVoice { id: string; name: string; provider: 'gemini' | 'google_cloud'; family: string; language_code: string; gender: string; description: string; available: boolean; model: string }
export interface VoiceProvider { id: CatalogVoice['provider']; name: string; available: boolean; notice: string }
export interface TtsStatus { available: boolean; default_voice_id: string; voices: CatalogVoice[]; tempos: number[]; limits: {max_script_chars: number; max_seconds: number}; notice: string; providers?: VoiceProvider[]; catalog_updated_at?: string; catalog_scope?: string }
const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);
const text = (v: unknown, max = 500, empty = false): v is string => typeof v === 'string' && v.length <= max && (empty || !!v.trim()) && !/[\u0000-\u001f\u007f]/.test(v);
export const validVoiceId = (v: unknown): v is string => typeof v === 'string' && v.length <= 128 && /^(?:[A-Z][A-Za-z]+|[a-z]{2,3}-[a-z0-9]{2,3}-[a-z0-9-]+|gcloud:[a-z]{2,3}-[A-Za-z0-9]{2,3}-[A-Za-z0-9-]+)$/.test(v);
export const providerName = (id: CatalogVoice['provider']) => id === 'google_cloud' ? 'Google Cloud TTS' : 'Gemini';
export const unavailableStatus: TtsStatus = { available: false, default_voice_id: 'Despina', voices: [], tempos: [], limits: {max_script_chars: 600, max_seconds: 180}, notice: 'Google 음성 연결을 사용할 수 없습니다. 음성 없이 제작하거나 연결 상태를 다시 확인해 주세요.' };

// Validate the entire catalog, never quietly omit malformed/duplicate records.
// Legacy {id,name} voices are accepted; extended metadata is all-or-nothing.
export function parseTtsStatus(value: unknown): TtsStatus {
  const invalid = () => new Error('Google 음성 카탈로그 형식을 확인하지 못했습니다.');
  if (!object(value) || typeof value.available !== 'boolean' || !text(value.notice, 4000, true)) throw invalid();
  // Older unavailable responses need not contain catalog metadata.
  if (!value.available && value.voices === undefined) return {...unavailableStatus, notice: value.notice};
  if (value.default_voice_id !== 'Despina' || !Array.isArray(value.voices) || value.voices.length > MAX_CATALOG_VOICES || !Array.isArray(value.tempos) || (value.available && !TTS_TEMPOS.every(t => (value.tempos as unknown[]).includes(t))) || !object(value.limits) || value.limits.max_script_chars !== 600 || value.limits.max_seconds !== 180) throw invalid();
  const seen = new Set<string>();
  const voices: CatalogVoice[] = value.voices.map(raw => {
    if (!object(raw) || !validVoiceId(raw.id) || !text(raw.name, 300) || seen.has(raw.id.toLowerCase())) throw invalid();
    seen.add(raw.id.toLowerCase());
    const fields = ['provider', 'family', 'language_code', 'gender', 'description', 'available', 'model'];
    if (fields.every(k => raw[k] === undefined)) {
      if (raw.id.startsWith('gcloud:')) throw invalid();
      return {id: raw.id, name: raw.name, provider: 'gemini', family: 'Gemini', language_code: '미지정', gender: '미지정', description: '', available: value.available as boolean, model: 'gemini-3.8-flash-tts'};
    }
    if ((raw.provider !== 'gemini' && raw.provider !== 'google_cloud') || (raw.provider === 'google_cloud') !== raw.id.startsWith('gcloud:') || !text(raw.family, 200) || !text(raw.language_code, 100) || !text(raw.gender, 100, true) || !text(raw.description, 4000, true) || typeof raw.available !== 'boolean' || !text(raw.model, 200)) throw invalid();
    return {id: raw.id, name: raw.name, provider: raw.provider, family: raw.family, language_code: raw.language_code, gender: raw.gender, description: raw.description, available: raw.available, model: raw.model};
  });
  if (value.available && !voices.length) throw invalid();
  let providers: VoiceProvider[] | undefined;
  if (value.providers !== undefined) {
    if (!Array.isArray(value.providers) || value.providers.length > 2) throw invalid();
    const ids = new Set<string>();
    providers = value.providers.map(raw => {
      if (!object(raw) || (raw.id !== 'gemini' && raw.id !== 'google_cloud') || ids.has(raw.id) || !text(raw.name, 200) || typeof raw.available !== 'boolean' || !text(raw.notice, 4000, true)) throw invalid();
      ids.add(raw.id); return {id: raw.id, name: raw.name, available: raw.available, notice: raw.notice};
    });
  }
  for (const key of ['catalog_updated_at', 'catalog_scope']) if (value[key] !== undefined && !text(value[key], 4000, true)) throw invalid();
  return {available: value.available, default_voice_id: value.default_voice_id, voices, tempos: [...TTS_TEMPOS], limits: {max_script_chars: 600, max_seconds: 180}, notice: value.notice, providers, catalog_updated_at: value.catalog_updated_at as string | undefined, catalog_scope: value.catalog_scope as string | undefined};
}
export function canUseVoice(status: TtsStatus | null, id: string): boolean {
  const voice = status?.voices.find(v => v.id === id);
  return !!status?.available && !!voice?.available && status.providers?.find(p => p.id === voice.provider)?.available !== false;
}
export async function loadVoiceCatalog(signal?: AbortSignal): Promise<TtsStatus> {
  return parseTtsStatus(await request<unknown>('/api/tts/status', {signal, timeout: 15000}));
}
export interface CatalogFilters { query: string; provider: string; family: string; language: string }
export function filterCatalog(voices: CatalogVoice[], filters: CatalogFilters): CatalogVoice[] {
  const query = filters.query.trim().toLocaleLowerCase();
  return voices.filter(v => (!filters.provider || v.provider === filters.provider) && (!filters.family || v.family === filters.family) && (!filters.language || v.language_code === filters.language) && (!query || [v.id, v.name, v.description, v.family, v.language_code, providerName(v.provider)].join(' ').toLocaleLowerCase().includes(query)));
}
