// Fixed public sample manifest, independent of the dynamic synthesis catalog.
export const SAMPLE_VOICES = ['Despina', 'Algieba', 'Kore'] as const;

export type GeminiVoice = typeof SAMPLE_VOICES[number];
export const VOICE_SAMPLE_MODEL = 'gemini-3.8-flash-tts';
export const VOICE_SAMPLE_SCRIPT = '안녕하세요. 클립작업실입니다. 오늘의 이야기를 쉽고 또렷하게 전해 드립니다. 같은 문장을 듣고, 영상에 어울리는 목소리를 골라 보세요.';
export const VOICE_MANIFEST_URL = '/assets/voice-samples/v1/manifest.json';
export const VOICE_MANIFEST_TIMEOUT = 10000;
const MAX_MANIFEST_BYTES = 16384;
export interface VoiceSample { id: GeminiVoice; audio_url: string; duration_seconds: number; sha256: string }
export interface VoiceManifest { schema_version: 1; model: typeof VOICE_SAMPLE_MODEL; script: typeof VOICE_SAMPLE_SCRIPT; tempo: 1; voices: VoiceSample[] }
const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value);
const keys = (value: Record<string, unknown>, expected: string[]) => Object.keys(value).length === expected.length && expected.every(key => Object.hasOwn(value, key));
export function parseVoiceManifest(value: unknown): VoiceManifest {
  const invalid = () => new Error('음성 예시 목록의 형식을 확인하지 못했습니다.');
  if (!object(value) || !keys(value, ['schema_version', 'model', 'script', 'tempo', 'voices']) || value.schema_version !== 1 || value.model !== VOICE_SAMPLE_MODEL || value.script !== VOICE_SAMPLE_SCRIPT || value.tempo !== 1 || !Array.isArray(value.voices) || value.voices.length !== SAMPLE_VOICES.length) throw invalid();
  const voices = SAMPLE_VOICES.map(id => {
    const matches = (value.voices as unknown[]).filter(item => object(item) && item.id === id);
    const item = matches[0];
    if (matches.length !== 1 || !object(item) || !keys(item, ['id', 'audio_url', 'duration_seconds', 'sha256']) || item.audio_url !== `/assets/voice-samples/v1/${id}.wav` || typeof item.duration_seconds !== 'number' || !Number.isFinite(item.duration_seconds) || item.duration_seconds <= 0 || typeof item.sha256 !== 'string' || !/^[a-fA-F0-9]{64}$/.test(item.sha256)) throw invalid();
    return { id, audio_url: item.audio_url, duration_seconds: item.duration_seconds, sha256: item.sha256 };
  });
  return { schema_version: 1, model: VOICE_SAMPLE_MODEL, script: VOICE_SAMPLE_SCRIPT, tempo: 1, voices };
}

// A public, bounded GET only. No session/provider client and no implicit retries.
export async function loadVoiceManifest(signal: AbortSignal): Promise<VoiceManifest> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener('abort', abort, { once: true });
  if (signal.aborted) abort();
  const timer = setTimeout(abort, VOICE_MANIFEST_TIMEOUT);
  let rejectAbort: () => void = () => undefined;
  const aborted = new Promise<never>((_, reject) => {
    rejectAbort = () => reject(new Error('음성 예시 목록을 불러오지 못했습니다. 연결을 확인하고 다시 시도해 주세요.'));
    controller.signal.addEventListener('abort', rejectAbort, { once: true });
    if (controller.signal.aborted) rejectAbort();
  });
  try {
    return await Promise.race([aborted, (async () => {
      const response = await fetch(VOICE_MANIFEST_URL, { method: 'GET', credentials: 'omit', redirect: 'error', signal: controller.signal });
      if (!response.ok || !response.body) throw new Error('음성 예시 목록을 불러오지 못했습니다.');
      const reader = response.body.getReader();
      const cancel = () => { void reader.cancel().catch(() => undefined); };
      controller.signal.addEventListener('abort', cancel, { once: true });
      if (controller.signal.aborted) cancel();
      try {
        const chunks: Uint8Array[] = [];
        let size = 0;
        while (true) {
          const { done, value } = await reader.read();
          if (controller.signal.aborted) throw new Error('음성 예시 목록 읽기가 취소되었습니다.');
          if (done) break;
          size += value.byteLength;
          if (size > MAX_MANIFEST_BYTES) { cancel(); throw new Error('음성 예시 목록이 너무 큽니다.'); }
          chunks.push(value);
        }
        const bytes = new Uint8Array(size);
        let offset = 0;
        for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
        return parseVoiceManifest(JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes)));
      } finally { controller.signal.removeEventListener('abort', cancel); reader.releaseLock(); }
    })()]);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', abort);
    controller.signal.removeEventListener('abort', rejectAbort);
  }
}
