let token: string | null = null;
let sessionPromise: Promise<string> | null = null;
export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) { super(message); this.name = 'ApiError'; this.status = status; }
}
export async function session(force = false): Promise<string> {
  if (force) { token = null; sessionPromise = null; }
  if (token) return token;
  if (!sessionPromise) {
    sessionPromise = (async () => {
      try {
        const response = await fetch('/api/session', { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (!response.ok) throw new ApiError('작업실 서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.', response.status);
        const result = await response.json();
        if (typeof result.token !== 'string' || !result.token) throw new ApiError('작업실 세션 응답을 확인할 수 없습니다.');
        token = result.token;
        return result.token as string;
      } catch (error) {
        if (error instanceof ApiError) throw error;
        throw new ApiError('작업실 서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.');
      } finally { sessionPromise = null; }
    })();
  }
  return sessionPromise;
}
export async function request<T>(path: string, options: { method?: 'GET' | 'POST' | 'PUT' | 'DELETE'; body?: unknown; signal?: AbortSignal; timeout?: number } = {}): Promise<T> {
  if (!path.startsWith('/api/')) throw new ApiError('허용되지 않는 요청 주소입니다.');
  const auth = await session();
  const multipart = options.body instanceof FormData;
  const headers: Record<string, string> = { 'X-Clip-Token': auth };
  if (options.body !== undefined && !multipart) headers['Content-Type'] = 'application/json';
  const timeout = AbortSignal.timeout(options.timeout ?? 65000);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(path, { method: options.method ?? 'GET', headers, credentials: 'same-origin', cache: 'no-store', signal,
      body: options.body === undefined ? undefined : multipart ? options.body as FormData : JSON.stringify(options.body) });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    if (timeout.aborted) throw new ApiError('응답을 기다리는 시간이 초과되었습니다. 작업을 다시 시작하기 전에 제작 기록을 확인해 주세요.');
    throw new ApiError('작업실 서버 연결이 끊겼습니다. 잠시 후 다시 시도해 주세요.');
  }
  let data: unknown;
  try { data = await response.json(); } catch { throw new ApiError('서버 응답 형식을 확인할 수 없습니다.', response.status); }
  if (!response.ok) {
    if (response.status === 401 || response.status === 403) token = null;
    const detail = (data as { detail?: unknown })?.detail;
    throw new ApiError(typeof detail === 'string' ? detail : `요청을 처리하지 못했습니다. (HTTP ${response.status})`, response.status);
  }
  return data as T;
}
/** Multipart upload with real byte progress. Same session token and error shape as request(). */
export async function uploadFile<T>(path: string, body: FormData, onProgress: (fraction: number) => void, timeout = 300000): Promise<T> {
  if (!path.startsWith('/api/')) throw new ApiError('허용되지 않는 요청 주소입니다.');
  const auth = await session();
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', path);
    xhr.setRequestHeader('X-Clip-Token', auth);
    xhr.timeout = timeout;
    xhr.upload.onprogress = event => { if (event.lengthComputable && event.total > 0) onProgress(Math.min(1, event.loaded / event.total)); };
    xhr.onerror = () => reject(new ApiError('작업실 서버 연결이 끊겼습니다. 잠시 후 다시 시도해 주세요.'));
    xhr.ontimeout = () => reject(new ApiError('응답을 기다리는 시간이 초과되었습니다. 올린 영상 목록을 확인한 뒤 다시 시도해 주세요.'));
    xhr.onload = () => {
      let data: unknown;
      try { data = JSON.parse(xhr.responseText); } catch { reject(new ApiError('서버 응답 형식을 확인할 수 없습니다.', xhr.status)); return; }
      if (xhr.status >= 200 && xhr.status < 300) { resolve(data as T); return; }
      if (xhr.status === 401 || xhr.status === 403) token = null;
      const detail = (data as { detail?: unknown })?.detail;
      reject(new ApiError(typeof detail === 'string' ? detail : `요청을 처리하지 못했습니다. (HTTP ${xhr.status})`, xhr.status));
    };
    xhr.send(body);
  });
}
export const errorText = (error: unknown): string => error instanceof Error ? error.message : '요청을 처리하지 못했습니다. 다시 시도해 주세요.';
