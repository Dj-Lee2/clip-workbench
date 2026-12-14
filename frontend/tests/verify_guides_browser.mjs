// Compiled UI + explicitly SYNTHETIC in-memory API. No provider or production traffic.
// node this-file <playwright/index.mjs> <chromium> <compiled-build> <evidence-out> <synthetic.mp4>
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { resolve, join, extname } from 'node:path';
import { createHash } from 'node:crypto';
const [modulePath,browserPath,buildArg,outArg,mediaArg]=process.argv.slice(2);
const {chromium}=await import(modulePath),root=resolve(buildArg),out=resolve(outArg);await mkdir(out,{recursive:true});
const clean={id:'clean',name:'기본 스타일',description:'synthetic fixture',background:'#111111',title_color:'#ffffff',caption_color:'#ffffff',accent:'#444444',font_size:36,caption_y:.78,fit:'contain'};
const custom={...clean,id:'a'.repeat(32),name:'기존 사용자 스타일'};
const asset={id:'b'.repeat(32),name:'synthetic-source.mp4',duration:6,width:640,height:480,has_audio:false,size:1000,url:'/api/media/'+'b'.repeat(32)};
const conversation={id:'d'.repeat(32),title:'보존할 기존 대화',mode:'preset',revision:1,created_at:'2026-01-01T00:00:00Z',updated_at:'2026-01-01T00:00:00Z',job_ids:[],turns:[{id:'e'.repeat(32),user_text:'보존할 대기 중 대화 요청',assistant_text:'',state:'pending',error:null,proposal:null,context:{preset:(({id,...p})=>p)(clean),title:'기존 제목',script:'기존 대본',project_name:'기존 작업',start:0,end:null,mute_original:false,asset_id:null},attachments:[],created_at:'2026-01-01T00:00:00Z'}]};
const report={kind:'Compiled production UI with SYNTHETIC API and media; no real provider or backend persistence claims',rows:[],calls:[],screenshots:[],errors:[],blocked:[],limitations:['Headless Chromium, not physical mobile or screen-reader certification','Parent owns real render/backend/deployment','TTS POST below is synthetic only, intentionally uncertain receipt; guide makes no POST']};
const flush=()=>writeFile(join(out,'report.json'),JSON.stringify(report,null,2));
const server=createServer(async(req,res)=>{try{if(req.method!=='GET'||req.url.startsWith('/api/')){res.writeHead(403);return res.end();}const path=new URL(req.url,'http://localhost').pathname;const file=path.startsWith('/assets/')?resolve(root,'.'+path):join(root,'index.html');if(!file.startsWith(root+'/'))throw Error('invalid path');res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.woff2':'font/woff2','.svg':'image/svg+xml'})[extname(file)]||'text/html');res.end(await readFile(file));}catch{res.writeHead(404);res.end();}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
const shot=async(page,name)=>{const path=join(out,name+'.png');await page.screenshot({path,fullPage:true});report.screenshots.push({path,sha256:createHash('sha256').update(await readFile(path)).digest('hex')});};
async function navigate(page,width,path){if(width<901)await page.getByRole('button',{name:'메뉴 열기',exact:true}).click();await page.locator(`nav a[href="${path}"]`).click();await page.waitForURL(base+path);}
async function manual(page){const b=page.locator('main > section:not([hidden])').getByRole('button',{name:'직접 조정',exact:true});if(await b.count())await b.click();}
const createName='이 구성으로 프리셋 만들기';
let browser,currentPage;
try {
 browser=await chromium.launch({executablePath:browserPath,headless:true,args:['--no-sandbox','--disable-background-networking']});report.browser=browser.version();
 for(const [width,height] of [[320,740],[390,844],[1440,900]]){
  const context=await browser.newContext({viewport:{width,height},serviceWorkers:'block',permissions:['clipboard-read','clipboard-write']});const localCalls=[];let presets=[clean,custom].map(p=>({...p})),ttsPayload=null,readbackMode='ok',heldReadback=null;
  await context.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();if(url.origin!==base){report.blocked.push(req.url());return route.abort();}if(!path.startsWith('/api/'))return route.continue();
   const body=req.headers()['content-type']?.includes('application/json')?req.postDataJSON():null;const call={width,path,method,body};report.calls.push(call);localCalls.push(call);let data;
   if(path==='/api/session')data={token:'synthetic-only'};
   else if(path==='/api/bootstrap')data={app_name:'클립작업실',version:'synthetic',platform:'Linux',deployment_mode:'web',ffmpeg_ready:true,capcut_detected:false,capcut_dir:null,voices:[],presets,library:[],projects:[],limits:{upload_mb:300,max_seconds:180},notice:'synthetic fixture'};
   else if(path==='/api/chat/status')data={enabled:false,limits:{},remaining:{},privacy_notice:'synthetic pending history; no provider'};
   else if(path==='/api/chat/conversations')data={items:url.searchParams.get('mode')==='preset'?[conversation]:[]};
   else if(path===`/api/chat/conversations/${conversation.id}`)data=conversation;
   else if(path==='/api/tts/status')data={available:true,default_voice_id:'Despina',voices:['Despina','Algieba','Kore'].map(id=>({id,name:id})),tempos:[.9,1,1.1,1.2],limits:{max_script_chars:600,max_seconds:180},notice:'synthetic'};
   else if(path==='/api/tts/requests'&&method==='POST'){assert.equal(ttsPayload,null);ttsPayload=body;return route.abort('failed');}
   else if(path.startsWith('/api/tts/requests/')){assert.equal(path,`/api/tts/requests/${ttsPayload.request_id}`);data={...ttsPayload,status:'pending',audio_id:null,audio_url:null,duration_seconds:null,error:null};}
   else if(path==='/api/media/demo')data=asset;
   else if(path===asset.url)return route.fulfill({body:await readFile(mediaArg),contentType:'video/mp4'});
   else if(path==='/api/presets'&&method==='POST'){const saved={...body,id:'c'.repeat(32)};presets.push(saved);data=saved;}
   else if(path==='/api/presets'&&method==='GET'){
    if(readbackMode==='hold'){heldReadback=()=>route.fulfill({status:503,json:{detail:'synthetic failed readback'}});return;}
    data={items:presets};
   } else if(path==='/api/projects'||path==='/api/library')data={items:[]};
   else {report.blocked.push({path,method});return route.abort();}
   return route.fulfill({json:data});
  });
  const page=await context.newPage();currentPage=page;page.on('pageerror',e=>report.errors.push({width,error:e.message}));page.on('dialog',d=>d.accept());
  const response=await page.goto(base+'/guides');assert.equal(response.status(),200);await page.getByRole('heading',{name:'제작 가이드',exact:true}).waitFor();await page.evaluate(()=>document.fonts.ready);
  assert.equal(await page.locator('.production-guide iframe,.production-guide img,.production-guide video').count(),0);assert.equal(await page.getByRole('link',{name:/원본 영상 보기/}).getAttribute('href'),'https://youtube.com/shorts/WyyudBASH7Q?si=4mhHiwkb7brG_PoW');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  const targets=await page.locator('.production-guide button,.production-guide a,.production-guide textarea').evaluateAll(es=>es.map(e=>{const r=e.getBoundingClientRect();return {name:e.getAttribute('aria-label')||e.textContent.trim().slice(0,50),width:r.width,height:r.height};}));for(const t of targets)assert(t.width>=44&&t.height>=44,JSON.stringify(t));
  const ratio=await page.locator('.guide-layout-frame').evaluate(e=>e.clientWidth/e.clientHeight);assert(Math.abs(ratio-9/16)<.005);await shot(page,`${width}-guide`);assert(localCalls.every(c=>c.method==='GET'));
  const plan=page.getByLabel('수정할 장면 계획');await plan.fill('직접 편집한 독창적 도서관 장면 계획');await page.getByRole('button',{name:'장면 계획 복사',exact:true}).click();assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),'직접 편집한 독창적 도서관 장면 계획');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:()=>Promise.reject(Error('synthetic clipboard denial'))}}));await page.getByRole('button',{name:'이미지 프롬프트 복사',exact:true}).click();await page.getByText(/자동 복사가 허용되지 않았습니다/).waitFor();assert(await page.getByLabel('수정할 이미지 프롬프트').evaluate(e=>e===document.activeElement&&e.selectionStart===0&&e.selectionEnd===e.value.length));
  // Keyboard navigation from the final worksheet reaches its copy button then template action.
  await page.keyboard.press('Tab');await page.keyboard.press('Tab');assert(await page.getByRole('button',{name:createName,exact:true}).evaluate(e=>e===document.activeElement&&e.matches(':focus-visible')));await shot(page,`${width}-keyboard`);
  await navigate(page,width,'/studio');await manual(page);await page.getByLabel('화면에 표시할 제목',{exact:false}).fill('보존할 제목');await page.getByLabel('대본 · 자막',{exact:true}).fill('보존할 대본 두 줄\n이 내용은 바뀌지 않습니다');await page.getByRole('button',{name:'기능 확인용 예제',exact:true}).click();await page.getByText('기능 확인용 예제를 생성했습니다.',{exact:true}).waitFor();
  await page.getByLabel('대본 음성 읽기',{exact:true}).selectOption('gemini');await page.getByLabel('읽기 속도',{exact:true}).selectOption('1.2');await page.getByLabel('대본을 Google에 전송하는 데 동의합니다').check();await page.getByRole('button',{name:'음성 만들기',exact:true}).click();await page.getByText('음성 요청 결과가 확실하지 않습니다.',{exact:false}).waitFor();const receipt=JSON.stringify(ttsPayload);
  await navigate(page,width,'/presets');await page.getByText('보존할 대기 중 대화 요청',{exact:true}).waitFor();await manual(page);await page.getByLabel('프리셋 이름',{exact:true}).fill('보존할 미저장 편집');await page.getByRole('link',{name:'만드는 순서 보기',exact:true}).click();assert.equal(await plan.inputValue(),'직접 편집한 독창적 도서관 장면 계획');
  const beforeChoice=localCalls.length;await page.getByRole('button',{name:createName,exact:true}).click();await page.getByRole('dialog',{name:'저장하지 않은 변경이 있습니다'}).getByRole('button',{name:'계속 편집'}).click();await navigate(page,width,'/presets');await manual(page);assert.equal(await page.getByLabel('프리셋 이름',{exact:true}).inputValue(),'보존할 미저장 편집');
  await page.getByRole('link',{name:'만드는 순서 보기',exact:true}).click();await page.getByRole('button',{name:createName,exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'변경 버리고 이동'}).click();await page.waitForURL(base+'/presets');assert.equal(await page.locator('.preset-workspace.preview-collapsed').count(),0);await page.getByText('보존할 대기 중 대화 요청',{exact:true}).waitFor();await manual(page);
  assert.equal(await page.getByLabel('프리셋 이름',{exact:true}).inputValue(),'컷아웃 설명형 · 시작 구성');assert.equal(await page.getByLabel('프리셋 자막 크기',{exact:true}).inputValue(),'56');assert.equal(await page.getByLabel('프리셋 자막 위치',{exact:true}).inputValue(),'0.67');assert.equal(await page.locator('#preset-mode-title-style').inputValue(),'plain');assert.equal(await page.locator('.preset-preview-frame .preview-accent').count(),0);assert.equal(localCalls.slice(beforeChoice).filter(c=>c.method!=='GET').length,0);await shot(page,`${width}-unsaved-template`);
  // An in-flight save locks template action; failed GET remains protected and retry is GET-only.
  readbackMode='hold';await page.getByRole('button',{name:'프리셋 저장',exact:true}).click();await page.getByRole('button',{name:'저장 확인 중…',exact:true}).waitFor();await page.getByRole('link',{name:'만드는 순서 보기',exact:true}).click();assert(await page.getByRole('button',{name:createName,exact:true}).isDisabled());for(let n=0;n<100&&!heldReadback;n++)await page.waitForTimeout(20);assert(heldReadback);readbackMode='ok';await heldReadback();await page.getByRole('button',{name:createName,exact:true}).waitFor();
  for(let n=0;n<100&&await page.getByRole('button',{name:createName,exact:true}).isDisabled();n++)await page.waitForTimeout(20);
  await page.getByRole('button',{name:createName,exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'계속 편집'}).click();await navigate(page,width,'/presets');await manual(page);await page.getByRole('button',{name:'프리셋 저장',exact:true}).click();await page.getByRole('button',{name:'이 스타일로 영상 만들기',exact:true}).waitFor();assert.equal(localCalls.filter(c=>c.path==='/api/presets'&&c.method==='POST').length,1);
  await navigate(page,width,'/studio');await manual(page);assert.equal(await page.getByLabel('화면에 표시할 제목',{exact:false}).inputValue(),'보존할 제목');assert.equal(await page.getByLabel('대본 · 자막',{exact:true}).inputValue(),'보존할 대본 두 줄\n이 내용은 바뀌지 않습니다');assert.equal(await page.getByLabel('선택한 원본 영상 재생').getAttribute('src'),asset.url);assert.equal(await page.getByLabel('읽기 속도',{exact:true}).inputValue(),'1.2');assert(await page.getByLabel('대본을 Google에 전송하는 데 동의합니다').isChecked());assert.equal(JSON.stringify(ttsPayload),receipt);
  await page.getByRole('button',{name:'기존 음성 요청 상태 확인',exact:true}).click();assert.equal(localCalls.filter(c=>c.path==='/api/tts/requests'&&c.method==='POST').length,1);assert.deepEqual(presets.slice(0,2),[clean,custom]);
  report.rows.push({width,height,targets,ratio,assertions:{directGet:true,sourceLinkOnly:true,noAutomaticMutation:true,clipboardNative:true,clipboardDeniedFallback:true,keyboard:true,dirtyCancelAndConfirm:true,busyReadback:true,failedReadbackProtected:true,readbackRetryGetOnly:true,templateDoesNotApply:true,mediaTitleScriptVoiceTempoConsentReceiptChatPreserved:true,oldPresetsPreserved:true}});await flush();await context.close();
 }
 assert.equal(report.rows.length,3);assert.deepEqual(report.errors,[]);assert.deepEqual(report.blocked,[]);report.passed=true;await flush();console.log(JSON.stringify({passed:true,viewports:report.rows.length,screenshots:report.screenshots.length,browser:report.browser}));
}catch(error){if(currentPage){await shot(currentPage,'failure');await writeFile(join(out,'failure-dom.txt'),await currentPage.locator('body').innerText());}report.passed=false;report.failure=error.stack;await flush();throw error;}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
