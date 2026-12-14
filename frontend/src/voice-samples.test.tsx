// @vitest-environment jsdom
// Synthetic public manifest/media only; no provider or real audio claim.
import { StrictMode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Voices } from './Voices';
import { Router, useRouter } from './router';
import { routePath } from './model';
import { loadVoiceManifest, parseVoiceManifest, VOICE_MANIFEST_TIMEOUT, VOICE_MANIFEST_URL, VOICE_SAMPLE_MODEL, VOICE_SAMPLE_SCRIPT } from './voice-samples';
const select = vi.hoisted(() => vi.fn());
vi.mock('./voice-catalog', async importOriginal => { const mod = await importOriginal<typeof import('./voice-catalog')>(); return {...mod, loadVoiceCatalog: vi.fn(() => new Promise(() => undefined))}; });
vi.mock('./store', () => ({ useStore: () => ({ selectGeminiVoice: select }) }));
const fixture = () => ({ schema_version: 1, model: VOICE_SAMPLE_MODEL, script: VOICE_SAMPLE_SCRIPT, tempo: 1, voices: ['Despina', 'Algieba', 'Kore'].map(id => ({ id, audio_url: `/assets/voice-samples/v1/${id}.wav`, duration_seconds: 10, sha256: 'a'.repeat(64) })) });
const reply = (data: unknown) => new Response(JSON.stringify(data));
let fetcher: ReturnType<typeof vi.fn>;
let audios: HTMLAudioElement[];
beforeEach(() => {
  window.history.replaceState(null, '', '/voices');
  select.mockClear(); audios = [];
  fetcher = vi.fn(async () => reply(fixture())); vi.stubGlobal('fetch', fetcher);
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => undefined);
  vi.stubGlobal('Audio', function (url: string) { const element = document.createElement('audio'); element.src = url; audios.push(element); return element; });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });
function Routes() { const {route, go} = useRouter(); return <>{route === '/voices' && <Voices />}<button onClick={() => go('/studio')}>다른 화면</button></>; }
async function gallery(strict = false) {
  const view = render(strict ? <StrictMode><Router><Routes /></Router></StrictMode> : <Router><Routes /></Router>);
  await screen.findByRole('button', {name:'Despina 미리듣기'}); return view;
}
const click = (name: string) => fireEvent.click(screen.getByRole('button', {name}));

describe('strict public sample manifest', () => {
  it('accepts exactly the three voices and canonicalizes order', () => {
    const value = fixture(); value.voices.reverse();
    expect(parseVoiceManifest(value).voices.map(v => v.id)).toEqual(['Despina','Algieba','Kore']);
    expect(routePath('/voices')).toBe('/voices'); expect(routePath('/voices/')).toBe('/voices'); expect(routePath('/voices/unknown')).toBeNull();
  });
  it('rejects schema, model, script, tempo and voice/path/digest/duration drift', () => {
    const invalid: unknown[] = [null, [], {}, {...fixture(),schema_version:2}, {...fixture(),model:'other'}, {...fixture(),script:'other'}, {...fixture(),tempo:'1'}, {...fixture(),tempo:1.1}, {...fixture(),extra:true}, {...fixture(),voices:fixture().voices.slice(1)}];
    for (const change of [{id:'Other'}, {id:'Algieba'}, {audio_url:'https://outside.invalid/a.wav'}, {audio_url:'/assets/voice-samples/Despina.wav'}, {audio_url:'/api/tts/audio/a'}, {duration_seconds:0}, {duration_seconds:-1}, {duration_seconds:NaN}, {duration_seconds:Infinity}, {duration_seconds:'10'}, {sha256:'a'.repeat(63)}, {sha256:'z'.repeat(64)}, {extra:true}]) {
      const value = fixture(); Object.assign(value.voices[0], change); invalid.push(value);
    }
    for (const value of invalid) expect(() => parseVoiceManifest(value)).toThrow();
  });
  it('GETs public data without credentials and rejects oversized/malformed bodies', async () => {
    await expect(loadVoiceManifest(new AbortController().signal)).resolves.toMatchObject({schema_version:1});
    expect(fetcher.mock.calls[0]).toEqual([VOICE_MANIFEST_URL, expect.objectContaining({method:'GET',credentials:'omit',redirect:'error',signal:expect.any(AbortSignal)})]);
    fetcher.mockResolvedValueOnce(new Response('x'.repeat(16385)));
    await expect(loadVoiceManifest(new AbortController().signal)).rejects.toThrow('너무 큽니다');
    fetcher.mockResolvedValueOnce(new Response('<html>missing</html>'));
    await expect(loadVoiceManifest(new AbortController().signal)).rejects.toThrow();
    fetcher.mockResolvedValueOnce(new Response('', {status:404}));
    await expect(loadVoiceManifest(new AbortController().signal)).rejects.toThrow();
  });
  it.each(['headers','body'])('bounds stalled %s with abort and no automatic retry', async phase => {
    vi.useFakeTimers(); let requestSignal: AbortSignal | undefined; const cancel = vi.fn();
    fetcher.mockImplementationOnce((_path: string, init: RequestInit) => {
      requestSignal = init.signal as AbortSignal;
      return phase === 'headers' ? new Promise(() => undefined) : Promise.resolve(new Response(new ReadableStream({cancel})));
    });
    const pending = loadVoiceManifest(new AbortController().signal); const rejected = expect(pending).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(VOICE_MANIFEST_TIMEOUT); await rejected;
    expect(requestSignal?.aborted).toBe(true); expect(fetcher).toHaveBeenCalledTimes(1);
    if (phase === 'body') expect(cancel).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('saved-only gallery lifecycle', () => {
  it('shows loading, validates errors, and offers an explicit successful retry', async () => {
    let resolve!: (r:Response) => void; fetcher.mockImplementationOnce(() => new Promise(r => {resolve=r;}));
    render(<Router><Routes /></Router>); expect(screen.getByLabelText('음성 예시 목록 불러오는 중')).toBeTruthy();
    await act(async () => resolve(reply({...fixture(),tempo:2})));
    await screen.findByRole('alert'); expect(screen.queryByRole('button',{name:'Despina 미리듣기'})).toBeNull();
    click('다시 시도'); await screen.findByRole('button',{name:'Kore 미리듣기'});
    expect(screen.getByText('같은 문구 · 1.0배속')).toBeTruthy(); expect(screen.getByText(`모델 · ${VOICE_SAMPLE_MODEL}`)).toBeTruthy();
    expect(audios).toHaveLength(0); expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it('aborts on route leave and ignores the delayed old response', async () => {
    let resolve!: (r:Response) => void; fetcher.mockImplementationOnce(() => new Promise(r => {resolve=r;}));
    render(<Router><Routes /></Router>); click('다른 화면');
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    await act(async () => resolve(reply(fixture())));
    expect(screen.queryByText('공통 예시 문구')).toBeNull(); expect(audios).toHaveLength(0);
  });
  it('pauses/resumes, switches exclusively, handles ended and stops on unmount', async () => {
    const view = await gallery(true); click('Despina 미리듣기');
    expect(audios[0].src).toContain('/assets/voice-samples/v1/Despina.wav'); expect(audios[0].playbackRate).toBe(1);
    audios[0].currentTime = 2; click('Despina 일시정지'); click('Despina 미리듣기'); expect(audios[1].currentTime).toBe(2);
    click('Kore 미리듣기'); expect(audios[1].hasAttribute('src')).toBe(false);
    expect(screen.getByRole('button',{name:'Kore 일시정지'}).getAttribute('aria-pressed')).toBe('true');
    fireEvent.ended(audios[2]); expect(screen.getByRole('button',{name:'Kore 미리듣기'})).toBeTruthy();
    click('Algieba 미리듣기'); view.unmount(); expect(audios[3].hasAttribute('src')).toBe(false);
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.contexts).toEqual(expect.arrayContaining(audios));
  });
  it('late resolve/rejection cannot stop the newer A→B→A attempt or revive route audio', async () => {
    let finish!: () => void; let reject!: (e:Error) => void;
    vi.mocked(HTMLMediaElement.prototype.play).mockImplementationOnce(() => new Promise(r => {finish=r;})).mockImplementationOnce(() => new Promise((_,r) => {reject=r;}));
    await gallery(); click('Despina 미리듣기'); click('Kore 미리듣기'); click('Despina 미리듣기');
    await act(async () => {finish(); reject(new Error('retired'));});
    expect(screen.queryByRole('alert')).toBeNull(); expect(screen.getByRole('button',{name:'Despina 일시정지'})).toBeTruthy();
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.contexts).not.toContain(audios[2]);
    click('다른 화면'); expect(audios[2].hasAttribute('src')).toBe(false);
  });
  it('late play resolve after unmount is paused and never updates gallery', async () => {
    let finish!: () => void; vi.mocked(HTMLMediaElement.prototype.play).mockImplementationOnce(() => new Promise(r => {finish=r;}));
    const view = await gallery(); click('Despina 미리듣기'); view.unmount();
    vi.mocked(HTMLMediaElement.prototype.pause).mockClear(); await act(async () => finish());
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.contexts).toEqual([audios[0]]);
  });
  it('rejected play/media error retry only reloads saved media and selection stops playback', async () => {
    vi.mocked(HTMLMediaElement.prototype.play).mockRejectedValueOnce(new Error('blocked'));
    await gallery(); click('Despina 미리듣기'); await screen.findByRole('alert');
    click('Despina 저장된 예시 다시 듣기'); fireEvent.error(audios[1]); await screen.findByRole('alert');
    click('Despina 저장된 예시 다시 듣기'); click('Despina 이 음성 사용');
    expect(select).toHaveBeenCalledExactlyOnceWith('Despina', null); expect(window.location.pathname).toBe('/studio'); expect(audios[2].hasAttribute('src')).toBe(false);
    expect(fetcher).toHaveBeenCalledTimes(1); expect(fetcher.mock.calls.every(call => call[1].method === 'GET')).toBe(true);
  });
});
