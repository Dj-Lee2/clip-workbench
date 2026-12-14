import { afterEach, beforeEach, vi } from 'vitest';

/** jsdom has no network. Component tests already describe the server with a
 *  `fetch` double, so route the upload transport (XMLHttpRequest, used for real
 *  byte progress) through that same double. Real upload progress is exercised
 *  against the actual server in the browser verification, not here. */
class FetchBackedXhr {
  upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
  status = 0; responseText = ''; timeout = 0;
  onload: (() => void) | null = null; onerror: (() => void) | null = null; ontimeout: (() => void) | null = null;
  private method = 'GET'; private url = ''; private headers: Record<string, string> = {};
  open(method: string, url: string) { this.method = method; this.url = url; }
  setRequestHeader(name: string, value: string) { this.headers[name] = value; }
  send(body?: unknown) {
    void (async () => {
      try {
        this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 2 } as ProgressEvent);
        const response = await fetch(this.url, { method: this.method, headers: this.headers, body: body as BodyInit });
        this.upload.onprogress?.({ lengthComputable: true, loaded: 2, total: 2 } as ProgressEvent);
        this.status = response.status; this.responseText = await response.text(); this.onload?.();
      } catch { this.onerror?.(); }
    })();
  }
}
beforeEach(() => { if (typeof window !== 'undefined') vi.stubGlobal('XMLHttpRequest', FetchBackedXhr); });
// The draft autosave uses localStorage; never let one test's draft reach the next.
afterEach(() => { if (typeof window !== 'undefined') window.localStorage.clear(); });
