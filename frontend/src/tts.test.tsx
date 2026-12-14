// @vitest-environment jsdom
// Synthetic transport fixtures only; never calls a provider.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {act, cleanup, fireEvent, render, renderHook, screen, waitFor, within} from '@testing-library/react';
import {useTts, validTtsRecord, validTtsStatus, type TtsPayload, type TtsRecord} from './tts';
import {session} from './api';
import App from './App';
import { VOICE_MANIFEST_URL, VOICE_SAMPLE_MODEL, VOICE_SAMPLE_SCRIPT } from './voice-samples';
const sampleManifest = { schema_version:1,model:VOICE_SAMPLE_MODEL,script:VOICE_SAMPLE_SCRIPT,tempo:1,voices:['Despina','Algieba','Kore'].map(id=>({id,audio_url:`/assets/voice-samples/v1/${id}.wav`,duration_seconds:10,sha256:'a'.repeat(64)})) };
const status = {available:true,default_voice_id:'Despina',voices:['Despina','Algieba','Kore'].map(id=>({id,name:id})),tempos:[0.9,1,1.1,1.2],limits:{max_script_chars:600,max_seconds:180},notice:'synthetic fixture'};
const completed = (p:TtsPayload):TtsRecord => ({request_id:p.request_id,script:p.script,voice_id:p.voice_id,tempo:p.tempo,status:'completed',audio_id:'a'.repeat(32),audio_url:`/api/tts/audio/${'a'.repeat(32)}`,duration_seconds:2.5,error:null});
const reply = (data:unknown, code=200)=>new Response(JSON.stringify(data),{status:code,headers:{'Content-Type':'application/json'}});
let calls:{path:string;body:any;method:string}[];
let post:(p:TtsPayload)=>Promise<Response>;
let get:()=>Promise<Response>;
let statusResponse:()=>Promise<Response>;
let platform:string;
let duration:number;
let last:TtsPayload;
beforeEach(async()=>{
 calls=[]; platform='Linux';duration=7;
 post=async p=>reply(completed(p)); get=async()=>reply(completed(last)); statusResponse=async()=>reply(status);
 vi.stubGlobal('scrollTo',vi.fn()); vi.stubGlobal('matchMedia',vi.fn(()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()})));
 vi.spyOn(HTMLMediaElement.prototype,'pause').mockImplementation(()=>undefined);
 vi.stubGlobal('fetch',vi.fn(async(path:string,init?:RequestInit)=>{
  const body=typeof init?.body==='string'?JSON.parse(init.body):undefined; const method=init?.method||'GET'; calls.push({path,body,method});
  if(path===VOICE_MANIFEST_URL)return reply(sampleManifest);
  if(path==='/api/session')return reply({token:'synthetic-only'});
  if(path==='/api/tts/status')return statusResponse();
  if(path==='/api/tts/requests'){last=body;return post(body);}
  if(path.startsWith('/api/tts/requests/'))return get();
  if(path==='/api/bootstrap')return reply({app_name:'클립작업실',version:'synthetic',platform,ffmpeg_ready:true,capcut_detected:false,capcut_dir:null,voices:platform==='Windows'?[{id:'local',name:'local',language:'ko-KR'}]:[],presets:[{id:'clean',name:'기본',description:'synthetic',background:'#ffffff',title_color:'#222222',caption_color:'#ffffff',accent:'#224466',caption_y:.78,font_size:36,fit:'contain'}],library:[],projects:[],limits:{upload_mb:300,max_seconds:180},notice:'synthetic'});
  if(path==='/api/chat/status')return reply({enabled:false,limits:{},remaining:{},privacy_notice:'synthetic disabled'});
  if(path.startsWith('/api/chat/conversations?'))return reply({items:[]});
  if(path==='/api/media/demo')return reply({id:'b'.repeat(32),name:'synthetic.mp4',duration,width:1280,height:720,has_audio:false,size:10,url:'/api/media/'+'b'.repeat(32)});
  if(path==='/api/jobs')return reply({id:'c'.repeat(32),status:'queued',progress:0,message:'synthetic'});
  if(path.startsWith('/api/jobs/'))return reply({id:'c'.repeat(32),status:'failed',progress:0,message:'synthetic stop',error:'synthetic',result:null,downloads:null});
  return reply({detail:'synthetic not found'},404);
 })); await session(true);
});
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals();});
const posts=()=>calls.filter(c=>c.path==='/api/tts/requests');
async function hook(script='읽을 대본', active=true){
 const h=renderHook(({script,active,clipLength}:{script:string;active:boolean;clipLength?:number})=>useTts({script,active,clipLength,mode:'gemini'}),{initialProps:{script,active,clipLength:undefined as number|undefined}});
 if(active)await waitFor(()=>expect(h.result.current.status?.available).toBe(true));
 act(()=>h.result.current.setConsent(true));return h;
}
describe('Gemini receipt lifecycle with synthetic transport',()=>{
 it('does not probe status in an inactive Studio or synthesize on edits/mount',async()=>{
  const h=await hook('대본',false); expect(calls.some(c=>c.path==='/api/tts/status')).toBe(false);
  h.rerender({script:'새 대본',active:true,clipLength:undefined});await waitFor(()=>expect(h.result.current.status?.available).toBe(true));expect(posts()).toHaveLength(0);
 });
 it('requires consent, creates exactly once on double clicks, and works without source',async()=>{
  const h=await hook();act(()=>h.result.current.setConsent(false));await act(()=>h.result.current.create());expect(posts()).toHaveLength(0);
  act(()=>h.result.current.setConsent(true));await act(async()=>{await Promise.all([h.result.current.create(),h.result.current.create()]);});
  expect(posts()).toHaveLength(1);expect(last).toMatchObject({script:'읽을 대본',voice_id:'Despina',tempo:1,consent:true});expect(last.request_id).toMatch(/^[0-9a-f]{32}$/);expect(h.result.current.ready?.audio_id).toBe('a'.repeat(32));
  await act(()=>h.result.current.create());expect(posts()).toHaveLength(1);
 });
 it('blocks repeated use of the same stale event closure after completion or uncertainty',async()=>{
  const h=await hook();const create=h.result.current.create;await act(async()=>{await create();await create();});expect(posts()).toHaveLength(1);
  h.rerender({script:'다른 대본',active:true,clipLength:undefined});post=async()=>{throw new Error('lost');};const uncertain=h.result.current.create;await act(async()=>{await uncertain();await uncertain();});expect(posts()).toHaveLength(2);
 });
 it.each(['script','voice','tempo'] as const)('invalidates completed audio after %s changes without inference',async field=>{
  const h=await hook();await act(()=>h.result.current.create());expect(h.result.current.ready).not.toBeNull();
  if(field==='script')h.rerender({script:'바꾼 대본',active:true,clipLength:undefined});
  else act(()=>field==='voice'?h.result.current.setVoice('Kore'):h.result.current.setTempo(1.2));
  expect(h.result.current.ready).toBeNull();expect(h.result.current.renderReason).toContain('먼저');expect(posts()).toHaveLength(1);
 });
 it('rejects late completion even after editing away and back',async()=>{
  let finish!:(r:Response)=>void;post=()=>new Promise(resolve=>{finish=resolve;});const h=await hook();
  let pending!:Promise<void>;act(()=>{pending=h.result.current.create();});await waitFor(()=>expect(posts()).toHaveLength(1));
  h.rerender({script:'바뀜',active:true,clipLength:undefined});h.rerender({script:'읽을 대본',active:true,clipLength:undefined});
  await act(async()=>{finish(reply(completed(last)));await pending;});expect(h.result.current.ready).toBeNull();expect(h.result.current.unresolved).toBe(false);
 });
 it('keeps exact uncertain ID/payload, only GET recovers, edits cannot resend',async()=>{
  post=async()=>{throw new Error('lost successful response');};const h=await hook();await act(()=>h.result.current.create());const original={...last};
  expect(h.result.current.unresolved).toBe(true);h.rerender({script:'새 대본',active:true,clipLength:undefined});await act(()=>h.result.current.create());await act(()=>h.result.current.recover());
  expect(posts()).toHaveLength(1);expect(calls.filter(c=>c.path.startsWith('/api/tts/requests/')).map(c=>c.path)).toEqual([`/api/tts/requests/${original.request_id}`]);expect(last).toEqual(original);expect(h.result.current.ready).toBeNull();
 });
 it('recovers a matching lost response without extra inference',async()=>{
  post=async()=>{throw new Error('lost');};const h=await hook();await act(()=>h.result.current.create());await act(()=>h.result.current.recover());expect(h.result.current.ready).not.toBeNull();expect(posts()).toHaveLength(1);
 });
 it('pending state uses GET, terminal failure needs a fresh explicit ID',async()=>{
  post=async p=>reply({...completed(p),status:'pending',audio_id:null,audio_url:null,duration_seconds:null},202);const h=await hook();await act(()=>h.result.current.create());const first=last.request_id;
  get=async()=>reply({...completed(last),status:'failed',audio_id:null,audio_url:null,duration_seconds:null,error:'synthetic'});await act(()=>h.result.current.recover());expect(h.result.current.unresolved).toBe(false);expect(posts()).toHaveLength(1);
  await act(()=>h.result.current.create());expect(posts()).toHaveLength(2);expect(last.request_id).not.toBe(first);
 });
 it('404 recovery releases a rejected request but never automatically posts',async()=>{
  post=async()=>reply({detail:'rejected'},422);get=async()=>reply({detail:'absent'},404);const h=await hook();await act(()=>h.result.current.create());await act(()=>h.result.current.recover());expect(h.result.current.unresolved).toBe(false);expect(posts()).toHaveLength(1);
  await act(()=>h.result.current.create());expect(posts()).toHaveLength(2);
 });
 it('blocks 601 chars, counts Unicode codepoints, and blocks overlong narration at render only',async()=>{
  const h=await hook('가'.repeat(601));await act(()=>h.result.current.create());expect(posts()).toHaveLength(0);
  h.rerender({script:'🙂'.repeat(600),active:true,clipLength:1});await act(()=>h.result.current.create());expect(posts()).toHaveLength(1);expect(h.result.current.renderReason).toContain('음성을 자르지 않습니다');
  h.rerender({script:'🙂'.repeat(600),active:true,clipLength:3});expect(h.result.current.renderReason).toBe('');
 });
 it('matches the backend 30fps boundary before admitting a saved narration render',async()=>{
  post=async p=>reply({...completed(p),duration_seconds:1.01});const h=await hook();await act(()=>h.result.current.create());
  h.rerender({script:'읽을 대본',active:true,clipLength:1.02});expect(h.result.current.renderReason).not.toBe('');
  expect(h.result.current.renderReason).toContain('1.034초');
  h.rerender({script:'읽을 대본',active:true,clipLength:1.04});expect(h.result.current.renderReason).toBe('');expect(posts()).toHaveLength(1);
 });
 it('fails closed on mismatched/unsafe response and malformed status',async()=>{
  expect(validTtsStatus({...status,available:'true'} as any)).toBe(false);
  const p:TtsPayload={request_id:'f'.repeat(32),script:'대본',voice_id:'Despina',tempo:1,consent:true};
  for(const change of [{request_id:'e'.repeat(32)},{script:'다름'},{audio_url:'https://outside.invalid/audio'},{duration_seconds:181},{duration_seconds:NaN}])expect(validTtsRecord({...completed(p),...change},p)).toBe(false);
  post=async p=>reply({...completed(p),voice_id:'Kore'});const h=await hook();await act(()=>h.result.current.create());expect(h.result.current.ready).toBeNull();expect(h.result.current.unresolved).toBe(true);
 });
});
async function studio(manual=false){window.history.replaceState(null,'','/studio');render(<App/>);await screen.findByRole('heading',{name:'영상 제작'});await waitFor(()=>expect(calls.some(c=>c.path==='/api/tts/status')).toBe(true));if(manual)fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));else fireEvent.click(screen.getByText('대본 음성',{exact:false,selector:'summary'}));await waitFor(()=>expect(screen.getByLabelText('대본 음성 읽기').querySelector('option[value="gemini"]')).not.toBeNull());fireEvent.change(screen.getByLabelText('대본 음성 읽기'),{target:{value:'gemini'}});}
async function synth(manual=false){fireEvent.change(screen.getByLabelText(manual?'대본 · 자막':'음성 대본 · 자막'),{target:{value:'합성 테스트 대본'}});fireEvent.click(screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다'));fireEvent.click(screen.getByRole('button',{name:'음성 만들기'}));await screen.findByLabelText('생성된 Google 음성 미리듣기');}
async function chooseGalleryVoice(id:string) {
 fireEvent.click(within(document.querySelector('.sidebar nav') as HTMLElement).getByRole('link',{name:'Google 음성'}));
 await within(await screen.findByRole('list',{name:'Gemini 목소리 목록'})).findByRole('button',{name:`${id} 이 음성 사용`});
 expect(document.title).toBe('클립작업실 · Google 음성');
 expect(within(document.querySelector('.sidebar nav') as HTMLElement).getByRole('link',{name:'Google 음성'}).getAttribute('aria-current')).toBe('page');
 fireEvent.click(within(screen.getByRole('list',{name:'Gemini 목소리 목록'})).getByRole('button',{name:`${id} 이 음성 사용`}));
 await waitFor(()=>expect((screen.getByLabelText('Google 음성') as HTMLSelectElement).value).toBe(id));
 expect(window.location.pathname).toBe('/studio');
}
describe('gallery to persistent Studio handoff',()=>{
 it('supports direct gallery links and never loads samples in other routes or synthesizes on selection',async()=>{
  window.history.replaceState(null,'','/voices/');render(<App/>);
  await within(await screen.findByRole('list',{name:'Gemini 목소리 목록'})).findByRole('button',{name:'Kore 이 음성 사용'});
  expect(calls.some(c=>c.path==='/api/tts/status')).toBe(true);
  expect(document.title).toBe('클립작업실 · Google 음성');
  fireEvent.click(within(screen.getByRole('list',{name:'Gemini 목소리 목록'})).getByRole('button',{name:'Kore 이 음성 사용'}));
  await waitFor(()=>expect((screen.getByLabelText('Google 음성') as HTMLSelectElement).value).toBe('Kore'));
  expect((screen.getByLabelText('대본 음성 읽기') as HTMLSelectElement).value).toBe('gemini');
  expect((screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다') as HTMLInputElement).checked).toBe(false);
  expect(posts()).toHaveLength(0);
  expect(calls.filter(c=>c.path===VOICE_MANIFEST_URL)).toHaveLength(1);
 });
 it.each([false,true])('preserves draft/media/style/tempo and reapplies the same choice in manual=%s',async manual=>{
  platform='Windows';await studio(true);
  expect(calls.some(c=>c.path===VOICE_MANIFEST_URL)).toBe(false);
  fireEvent.change(screen.getByLabelText(/화면에 표시할 제목/),{target:{value:'보존 제목'}});
  fireEvent.change(screen.getByLabelText('대본 · 자막'),{target:{value:'보존 대본'}});
  fireEvent.click(screen.getByRole('button',{name:'기능 확인용 예제'}));await screen.findByText('기능 확인용 예제를 생성했습니다.');
  fireEvent.click(screen.getByText('스타일 세부 조정'));
  fireEvent.change(screen.getByLabelText('배경 색상'),{target:{value:'#aabbcc'}});
  fireEvent.change(screen.getByLabelText('시작 시간 (초)'),{target:{value:'1'}});
  fireEvent.change(screen.getByLabelText('읽기 속도'),{target:{value:'1.2'}});
  fireEvent.change(screen.getByLabelText('대본 음성 읽기'),{target:{value:'windows'}});
  expect((screen.getByLabelText('읽을 음성') as HTMLSelectElement).value).toBe('local');
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));
  const before=calls.length;await chooseGalleryVoice('Kore');
  expect((screen.getByLabelText('읽기 속도') as HTMLSelectElement).value).toBe('1.2');
  expect((screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다') as HTMLInputElement).checked).toBe(false);
  fireEvent.change(screen.getByLabelText('Google 음성'),{target:{value:'Algieba'}});await chooseGalleryVoice('Kore');
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));
  expect((screen.getByLabelText(/화면에 표시할 제목/) as HTMLInputElement).value).toBe('보존 제목');
  expect((screen.getByLabelText('대본 · 자막') as HTMLInputElement).value).toBe('보존 대본');
  expect((screen.getByLabelText('시작 시간 (초)') as HTMLInputElement).value).toBe('1');
  expect((screen.getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#aabbcc');
  expect(document.querySelector('video')?.getAttribute('src')).toBe('/api/media/'+'b'.repeat(32));
  fireEvent.change(screen.getByLabelText('대본 음성 읽기'),{target:{value:'windows'}});
  expect((screen.getByLabelText('읽을 음성') as HTMLSelectElement).value).toBe('local');
  expect(calls.slice(before).every(c=>c.method==='GET')).toBe(true);expect(posts()).toHaveLength(0);
 });
 it('invalidates old saved audio on gallery voice changes and pauses the detached media',async()=>{
  await studio(true);await synth(true);const audio=screen.getByLabelText('생성된 Google 음성 미리듣기');
  await chooseGalleryVoice('Algieba');
  expect(screen.queryByLabelText('생성된 Google 음성 미리듣기')).toBeNull();
  expect(screen.getByText(/대본·음성·속도가 바뀌어/)).toBeTruthy();
  expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.contexts).toContain(audio);
  expect(posts()).toHaveLength(1);
 });
 it.each(['uncertain','pending'] as const)('retains the exact %s request across gallery selection and only GET recovers',async state=>{
  post=state==='uncertain'?async()=>{throw new Error('lost');}:async p=>reply({...completed(p),status:'pending',audio_id:null,audio_url:null,duration_seconds:null},202);
  await studio(true);
  fireEvent.change(screen.getByLabelText('대본 · 자막'),{target:{value:'원래 대본'}});
  fireEvent.click(screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다'));
  fireEvent.click(screen.getByRole('button',{name:'음성 만들기'}));
  await waitFor(()=>expect(posts()).toHaveLength(1));
  await waitFor(()=>expect(screen.getByRole('button',{name:'기존 음성 요청 상태 확인'}).hasAttribute('disabled')).toBe(false));
  const original={...last};await chooseGalleryVoice('Kore');
  expect(screen.getByRole('button',{name:'음성 만들기'}).hasAttribute('disabled')).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'음성 만들기'}));
  fireEvent.click(screen.getByRole('button',{name:'기존 음성 요청 상태 확인'}));
  await waitFor(()=>expect(screen.queryByRole('button',{name:'기존 음성 요청 상태 확인'})).toBeNull());
  expect(last).toEqual(original);expect(posts()).toHaveLength(1);
  expect(calls.filter(c=>c.path.startsWith('/api/tts/requests/')).map(c=>[c.path,c.method])).toEqual([[`/api/tts/requests/${original.request_id}`,'GET']]);
  expect(screen.queryByLabelText('생성된 Google 음성 미리듣기')).toBeNull();
 });
 it('rejects a late completed POST for a voice changed in the gallery without retrying',async()=>{
  let finish!:(r:Response)=>void;post=()=>new Promise(resolve=>{finish=resolve;});await studio(true);
  fireEvent.change(screen.getByLabelText('대본 · 자막'),{target:{value:'원래 대본'}});
  fireEvent.click(screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다'));
  fireEvent.click(screen.getByRole('button',{name:'음성 만들기'}));await waitFor(()=>expect(posts()).toHaveLength(1));
  const original={...last};await chooseGalleryVoice('Kore');
  await act(async()=>finish(reply(completed(original))));
  expect(screen.queryByLabelText('생성된 Google 음성 미리듣기')).toBeNull();expect(posts()).toHaveLength(1);expect(last).toEqual(original);
 });
});
describe('dynamic Google voice selection and receipts',()=>{
 const dynamicStatus=()=>({...status,voices:[...status.voices,{id:'ko-kr-dynamic-voice',name:'동적 Gemini',provider:'gemini',family:'Extended',language_code:'ko-KR',gender:'FEMALE',description:'synthetic',available:true,model:'gemini-3.8-flash-tts'},{id:'gcloud:ko-KR-Standard-A',name:'동적 Cloud',provider:'google_cloud',family:'Standard',language_code:'ko-KR',gender:'FEMALE',description:'synthetic',available:true,model:'cloud-tts'}],providers:[{id:'gemini',name:'Gemini',available:true,notice:'Gemini fixture'},{id:'google_cloud',name:'Google Cloud TTS',available:true,notice:'Cloud fixture'}]});
 it.each(['ko-kr-dynamic-voice','gcloud:ko-KR-Standard-A'])('requires renewed consent after choosing %s and posts exact unchanged wire contract only manually',async id=>{
  statusResponse=async()=>reply(dynamicStatus());const h=await hook();act(()=>h.result.current.setVoice(id));expect(h.result.current.consent).toBe(false);expect(h.result.current.voice).toBe(id);await act(()=>h.result.current.create());expect(posts()).toHaveLength(0);act(()=>h.result.current.setConsent(true));await act(()=>h.result.current.create());expect(posts()).toHaveLength(1);expect(Object.keys(last).sort()).toEqual(['consent','request_id','script','tempo','voice_id']);expect(last.voice_id).toBe(id);expect(h.result.current.ready?.voice_id).toBe(id);
 });
 it.each(['Unknown','despina','gcloud:ko-KR-Unknown'])('never silently replaces unknown %s or permits synthesis',async id=>{
  statusResponse=async()=>reply(dynamicStatus());const h=await hook();act(()=>h.result.current.setVoice(id));act(()=>h.result.current.setConsent(true));await act(()=>h.result.current.create());expect(posts()).toHaveLength(0);expect(h.result.current.voice).toBe(id);expect(h.result.current.voiceError).toContain('현재 카탈로그에서 확인할 수 없습니다');
 });
 it('refreshes unavailable provider without swapping voice or clearing completed receipt',async()=>{
  const data=dynamicStatus();statusResponse=async()=>reply(data);const h=await hook();act(()=>h.result.current.setVoice('gcloud:ko-KR-Standard-A'));act(()=>h.result.current.setConsent(true));await act(()=>h.result.current.create());const audio=h.result.current.ready;data.providers[1].available=false;await act(()=>h.result.current.loadStatus());expect(h.result.current.voice).toBe('gcloud:ko-KR-Standard-A');expect(h.result.current.voiceAvailable).toBe(false);expect(h.result.current.voiceError).toContain('자동으로 다른 음성으로 바꾸지 않습니다');expect(h.result.current.consent).toBe(false);expect(h.result.current.ready).toEqual(audio);await act(()=>h.result.current.create());expect(posts()).toHaveLength(1);
 });
 it('keeps exact pending A→B→A receipt, blocks reauthorization, and recovers by GET even if catalog fails',async()=>{
  statusResponse=async()=>reply(dynamicStatus());post=async p=>reply({...completed(p),status:'pending',audio_id:null,audio_url:null,duration_seconds:null},202);const h=await hook();act(()=>h.result.current.setVoice('gcloud:ko-KR-Standard-A'));act(()=>h.result.current.setConsent(true));await act(()=>h.result.current.create());const original={...last};act(()=>h.result.current.setVoice('ko-kr-dynamic-voice'));act(()=>h.result.current.setVoice(original.voice_id));act(()=>h.result.current.setConsent(true));await act(()=>h.result.current.create());expect(posts()).toHaveLength(1);statusResponse=async()=>reply({detail:'offline'},503);await act(()=>h.result.current.loadStatus());expect(h.result.current.voice).toBe(original.voice_id);await act(()=>h.result.current.recover());expect(h.result.current.ready).toBeNull();expect(h.result.current.stale).toBe(true);expect(posts()).toHaveLength(1);expect(last).toEqual(original);expect(calls.filter(c=>c.path.startsWith('/api/tts/requests/')).map(c=>c.path)).toEqual([`/api/tts/requests/${original.request_id}`]);
 });
 it('passes an extended catalog voice through the actual Store revision handoff and keeps consent manual',async()=>{
  statusResponse=async()=>reply(dynamicStatus());await studio(true);fireEvent.change(screen.getByLabelText('대본 · 자막'),{target:{value:'보존할 동적 음성 대본'}});fireEvent.click(screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다'));fireEvent.click(within(screen.getByRole('navigation',{name:'작업 공간'})).getByRole('link',{name:'Google 음성'}));fireEvent.click(await screen.findByRole('button',{name:'gcloud:ko-KR-Standard-A 이 음성 사용'}));await waitFor(()=>expect((screen.getByLabelText('Google 음성') as HTMLSelectElement).value).toBe('gcloud:ko-KR-Standard-A'));expect((screen.getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('보존할 동적 음성 대본');expect((screen.getByLabelText('대본을 Google에 전송하는 데 동의합니다') as HTMLInputElement).checked).toBe(false);expect(screen.getByText(/제공자 · Google Cloud TTS · 모델 · cloud-tts/)).toBeTruthy();expect(posts()).toHaveLength(0);
 });
});
describe('Studio Gemini integration',()=>{
 it.each([false,true])('renders saved exact audio from manual=%s without re-synthesis',async manual=>{
  await studio(manual);await synth(manual);expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(true);
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));fireEvent.click(screen.getByRole('button',{name:'기능 확인용 예제'}));await screen.findByText('기능 확인용 예제를 생성했습니다.');
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));fireEvent.click(screen.getByRole('button',{name:'영상 만들기'}));await waitFor(()=>expect(calls.some(c=>c.path==='/api/jobs')).toBe(true));expect(calls.find(c=>c.path==='/api/jobs')?.body).toMatchObject({script:'합성 테스트 대본',tts_mode:'gemini',voice_id:'Despina',tts_tempo:1,tts_audio_id:'a'.repeat(32)});expect(posts()).toHaveLength(1);
 });
 it('blocks short selected clip in manual and chat; preserves voice settings across modes',async()=>{
  duration=1;await studio();await synth();fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));fireEvent.click(screen.getByRole('button',{name:'기능 확인용 예제'}));await screen.findByText('기능 확인용 예제를 생성했습니다.');expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(true);
  expect(screen.getByText(/실제 출력 구간 1.000초/)).toBeTruthy();fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(true);expect(posts()).toHaveLength(1);
 });
 it.each([false,true])('blocks sub-frame and source-clamped narration before POST in manual=%s',async manual=>{
  duration=3.025;post=async p=>reply({...completed(p),duration_seconds:1.01});await studio(true);await synth(true);
  fireEvent.click(screen.getByRole('button',{name:'기능 확인용 예제'}));await screen.findByText('기능 확인용 예제를 생성했습니다.');
  fireEvent.change(screen.getByLabelText('시작 시간 (초)'),{target:{value:'2'}});fireEvent.change(screen.getByLabelText('종료 시간 (초)'),{target:{value:'3.034'}});
  // Requested end is within the legacy +0.01 tolerance, but source clamp makes 1.025s => 1.000s.
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));
  expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(true);fireEvent.click(screen.getByRole('button',{name:'영상 만들기'}));expect(calls.some(c=>c.path==='/api/jobs')).toBe(false);
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));
  fireEvent.change(screen.getByLabelText('시작 시간 (초)'),{target:{value:'1'}});fireEvent.change(screen.getByLabelText('종료 시간 (초)'),{target:{value:'2.02'}});
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(true);
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));fireEvent.change(screen.getByLabelText('종료 시간 (초)'),{target:{value:'2.04'}});
  if(!manual)fireEvent.click(screen.getByRole('button',{name:'AI 대화로 돌아가기'}));expect(screen.getByRole('button',{name:'영상 만들기'}).hasAttribute('disabled')).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'영상 만들기'}));await waitFor(()=>expect(calls.some(c=>c.path==='/api/jobs')).toBe(true));expect(posts()).toHaveLength(1);
 });
 it('pauses the saved audio when navigating away without clearing its receipt',async()=>{
  await studio();await synth();const audio=screen.getByLabelText('생성된 Google 음성 미리듣기');vi.mocked(HTMLMediaElement.prototype.pause).mockClear();
  fireEvent.click(screen.getByRole('link',{name:'클립작업실 홈 · 프리셋'}));await waitFor(()=>expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.contexts.includes(audio as HTMLMediaElement)).toBe(true));fireEvent.click(screen.getByRole('link',{name:'영상 제작'}));expect(screen.getByLabelText('생성된 Google 음성 미리듣기')).toBe(audio);expect(posts()).toHaveLength(1);
 });
 it('audio retrieval failure is accessible and retry does not synthesize',async()=>{
  const load=vi.spyOn(HTMLMediaElement.prototype,'load').mockImplementation(()=>undefined);
  await studio();await synth();fireEvent.error(screen.getByLabelText('생성된 Google 음성 미리듣기'));const alert=await screen.findByRole('alert');expect(alert.textContent).toContain('저장된 음성을 불러오지 못했습니다');fireEvent.click(screen.getByRole('button',{name:'다시 시도'}));expect(load).toHaveBeenCalledTimes(1);expect(posts()).toHaveLength(1);
 });
 it('missing status keeps no-voice and Windows pathways usable',async()=>{
  platform='Windows';statusResponse=async()=>reply({detail:'missing'},404);window.history.replaceState(null,'','/studio');render(<App/>);await screen.findByRole('button',{name:'직접 조정'});fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));await screen.findByText(/Google 음성 연결을 사용할 수 없습니다/);const mode=screen.getByLabelText('대본 음성 읽기');expect(mode.querySelector('option[value="gemini"]')).toBeNull();fireEvent.change(mode,{target:{value:'windows'}});expect((screen.getByLabelText('읽을 음성') as HTMLSelectElement).value).toBe('local');expect(posts()).toHaveLength(0);
 });
});
