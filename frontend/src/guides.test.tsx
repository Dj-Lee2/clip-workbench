// @vitest-environment jsdom
// Synthetic API only. No provider, production, or media-origin claims.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
import { routePath } from './model';
import { Router } from './router';
import { StoreProvider, useStore } from './store';
import { PresetEditorProvider, usePresetEditor } from './preset-editor';
import type { Preset } from './types';

const base: Preset = { id:'clean', name:'기본', description:'synthetic', background:'#111111', title_color:'#ffffff', caption_color:'#ffffff', accent:'#111111', caption_y:.78, font_size:36, fit:'contain' };
let calls: {path:string; method:string}[];
let saved: Preset[];
let failRead: boolean;
const reply=(data:unknown)=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
beforeEach(async()=>{
 calls=[]; saved=[base]; failRead=false; window.history.replaceState(null,'','/guides');
 vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
 vi.stubGlobal('scrollTo',vi.fn());
 vi.spyOn(HTMLMediaElement.prototype,'pause').mockImplementation(()=>{});
 HTMLDialogElement.prototype.showModal=function(){this.setAttribute('open','');};
 HTMLDialogElement.prototype.close=function(){this.removeAttribute('open');};
 vi.stubGlobal('fetch',vi.fn(async(path:string,init?:RequestInit)=>{
  const method=init?.method||'GET';calls.push({path,method});
  if(path==='/api/session')return reply({token:'synthetic-only'});
  if(path==='/api/bootstrap')return reply({app_name:'클립작업실',version:'synthetic',platform:'Linux',ffmpeg_ready:true,capcut_detected:false,voices:[],presets:saved,library:[],projects:[],limits:{upload_mb:300,max_seconds:180},notice:'fixture'});
  if(path==='/api/chat/status')return reply({enabled:false,limits:{},remaining:{},privacy_notice:'synthetic'});
  if(path.startsWith('/api/chat/conversations?'))return reply({items:[]});
  if(path==='/api/projects'||path==='/api/library')return reply({items:[]});
  if(path==='/api/presets'&&method==='POST'){const p={...JSON.parse(init?.body as string),id:'a'.repeat(32)};saved.push(p);return reply(p);}
  if(path==='/api/presets'){if(failRead)throw Error('synthetic readback failure');return reply({items:saved});}
  throw Error('Unexpected synthetic request '+method+' '+path);
 }));
 await session(true);
});
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals();});
const make=()=>screen.getByRole('button',{name:'이 구성으로 프리셋 만들기'});
async function ready(){render(<App/>);await screen.findByRole('heading',{level:1,name:'제작 가이드'});}
function Probe(){
 const editor=usePresetEditor(),store=useStore();
 return <><button onClick={()=>{store.setDraft(d=>({...d,title:'내 제목',script:'내 대본',project_name:'내 작업',start:'1',end:'4',voice_id:'Kore',tts_mode:'gemini',asset:{id:'b'.repeat(32),name:'synthetic.mp4',url:'/api/media/'+'b'.repeat(32),width:720,height:1280,duration:6,has_audio:false,size:100}}));store.setStudioStyle({...base,font_size:51});}}>seed</button>
 <button onClick={()=>editor.createFromTemplate({...base,id:'unsafe-template-id',name:'가이드 초안',font_size:40})}>template</button>
 <button onClick={()=>editor.change('name','보존할 편집')}>dirty</button>
 <button onClick={()=>void editor.save()}>save</button>
 <output data-testid="edit">{JSON.stringify(editor.edit)}</output><output data-testid="draft">{JSON.stringify(store.draft)}</output><output data-testid="studio">{JSON.stringify(store.studioStyle)}</output><output data-testid="pending">{String(editor.pendingReadback)}</output></>;
}
async function probe(){render(<Router><StoreProvider><PresetEditorProvider><Probe/></PresetEditorProvider></StoreProvider></Router>);await waitFor(()=>expect(screen.getByTestId('edit').textContent).toContain('기본'));}

describe('production guide route and original copy',()=>{
 it('recognizes the direct route and retains old routes',()=>{expect(routePath('/guides')).toBe('/guides');expect(routePath('/guides/')).toBe('/guides');expect(routePath('/voices')).toBe('/voices');expect(routePath('/guides/no')).toBeNull();});
 it('shows attributed source, observed/proposed boundaries, original diagram and no embeds or writes',async()=>{
  await ready();expect(screen.getByRole('navigation').querySelector('a[href="/guides"]')).toBeTruthy();
  const link=screen.getByRole('link',{name:/원본 영상 보기/});expect(link.getAttribute('href')).toBe('https://youtube.com/shorts/WyyudBASH7Q?si=4mhHiwkb7brG_PoW');expect(link.getAttribute('rel')).toContain('noreferrer');
  for(const text of ['이미 단련돼있었던 중국 AI 안경','통찰맨','33.17초','직접 관찰한 구성','직접 만든 예시 도식','현재 작업실에서 가능한 범위'])expect(screen.getAllByText(new RegExp(text)).length).toBeGreaterThan(0);
  expect(document.querySelector('.production-guide iframe,.production-guide video,.production-guide img')).toBeNull();
  expect(calls.every(c=>c.method==='GET'&&c.path.startsWith('/api/'))).toBe(true);
 });
 it('opens an unsaved static template, never applies or writes on choice',async()=>{
  await ready();fireEvent.click(make());await screen.findByRole('heading',{name:'프리셋 작업실'});fireEvent.click(screen.getByRole('button',{name:'직접 조정'}));
  expect((screen.getByLabelText('프리셋 이름') as HTMLInputElement).value).toBe('컷아웃 설명형 · 시작 구성');
  expect((screen.getByLabelText('프리셋 자막 크기') as HTMLInputElement).value).toBe('56');
  expect((screen.getByLabelText('프리셋 자막 위치') as HTMLInputElement).value).toBe('0.67');
  expect(calls.every(c=>c.method==='GET')).toBe(true);
  expect(screen.getByRole('link',{name:'만드는 순서 보기'}).getAttribute('href')).toBe('/guides');
 });
 it('copies only the edited original plan and does not alter user draft or call API',async()=>{
  await ready();const writeText=vi.fn().mockResolvedValue(undefined);Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
  const text=screen.getByLabelText('수정할 장면 계획');fireEvent.change(text,{target:{value:'내가 수정한 독창적인 계획'}});const before=calls.length;
  fireEvent.click(screen.getByRole('button',{name:'장면 계획 복사'}));await screen.findByText('장면 계획을 복사했습니다.');expect(writeText).toHaveBeenCalledWith('내가 수정한 독창적인 계획');expect(calls.length).toBe(before);
 });
 it('offers selected editable text when clipboard is denied',async()=>{
  await ready();Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:vi.fn().mockRejectedValue(Error('denied'))}});
  fireEvent.click(screen.getByRole('button',{name:'이미지 프롬프트 복사'}));await screen.findByText(/자동 복사가 허용되지 않았습니다/);
  const text=screen.getByLabelText('수정할 이미지 프롬프트') as HTMLTextAreaElement;expect(document.activeElement).toBe(text);expect(text.selectionStart).toBe(0);expect(text.selectionEnd).toBe(text.value.length);expect(text.value).toContain('도서관');
 });
});
describe('createFromTemplate safety',()=>{
 it('strips template identity and preserves all draft/media/voice and studio settings',async()=>{
  await probe();fireEvent.click(screen.getByText('seed'));const draft=screen.getByTestId('draft').textContent,studio=screen.getByTestId('studio').textContent;
  fireEvent.click(screen.getByText('template'));expect(JSON.parse(screen.getByTestId('edit').textContent!).id).toBe('');expect(screen.getByTestId('draft').textContent).toBe(draft);expect(screen.getByTestId('studio').textContent).toBe(studio);expect(calls.every(c=>c.method==='GET')).toBe(true);
 });
 it('guards dirty state, cancel retains it, explicit confirmation replaces only editor',async()=>{
  await probe();fireEvent.click(screen.getByText('seed'));fireEvent.click(screen.getByText('dirty'));const draft=screen.getByTestId('draft').textContent;
  fireEvent.click(screen.getByText('template'));fireEvent.click(screen.getByRole('button',{name:'계속 편집'}));expect(screen.getByTestId('edit').textContent).toContain('보존할 편집');
  fireEvent.click(screen.getByText('template'));fireEvent.click(screen.getByRole('button',{name:'변경 버리고 이동'}));expect(screen.getByTestId('edit').textContent).toContain('가이드 초안');expect(screen.getByTestId('draft').textContent).toBe(draft);expect(calls.every(c=>c.method==='GET')).toBe(true);
 });
 it('protects failed save readback and retries GET rather than repeating acknowledged POST',async()=>{
  await probe();fireEvent.click(screen.getByText('dirty'));failRead=true;fireEvent.click(screen.getByText('save'));await waitFor(()=>expect(screen.getByTestId('pending').textContent).toBe('true'));
  fireEvent.click(screen.getByText('template'));fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'계속 편집'}));expect(screen.getByTestId('edit').textContent).toContain('보존할 편집');
  failRead=false;fireEvent.click(screen.getByText('save'));await waitFor(()=>expect(screen.getByTestId('pending').textContent).toBe('false'));expect(calls.filter(c=>c.method==='POST')).toHaveLength(1);
 });
});
