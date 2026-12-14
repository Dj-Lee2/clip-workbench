// Compiled production UI with SYNTHETIC in-memory API. No real backend/provider.
// node this-file <playwright/index.mjs> <chromium> <compiled-build> <evidence-out>
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {resolve,join,extname} from 'node:path';
import {createHash} from 'node:crypto';
const [modulePath,browserPath,buildArg,outArg,mediaArg]=process.argv.slice(2);
const {chromium}=await import(modulePath),root=resolve(buildArg),out=resolve(outArg);await mkdir(out,{recursive:true});
const names=['흑백 헤드라인','화이트 토크','옐로 임팩트','미니멀 인터뷰','하단 설명 자막','센터 포커스'];
const modes=[['box','banner'],['outline','hidden'],['outline','hidden'],['plain','hidden'],['box','hidden'],['outline','hidden']];
const clean={id:'clean',name:'기본 스타일',description:'synthetic legacy fixture',background:'#111111',title_color:'#ffffff',caption_color:'#ffffff',accent:'#444444',font_size:36,caption_y:.78,fit:'contain'};
const custom={...clean,id:'a'.repeat(32),name:'기존 사용자 스타일'};
const asset={id:'b'.repeat(32),name:'synthetic-source.mp4',duration:6,width:720,height:1280,has_audio:false,size:1000,url:'/api/media/'+'b'.repeat(32)};
const chatContext={preset:(({id,...p})=>p)(clean),title:'기존 제목',script:'기존 대본',project_name:'기존 작업',start:0,end:null,mute_original:false,asset_id:null};
const conversation={id:'d'.repeat(32),title:'보존할 기존 대화',mode:'preset',revision:1,created_at:'2026-01-01T00:00:00Z',updated_at:'2026-01-01T00:00:00Z',job_ids:[],turns:[{id:'e'.repeat(32),user_text:'보존할 대기 중 대화 요청',assistant_text:'',state:'pending',error:null,proposal:null,context:chatContext,attachments:[],created_at:'2026-01-01T00:00:00Z'}]};
const report={kind:'Compiled UI with synthetic API, pending TTS/chat receipts; no live backend/render/provider',rows:[],calls:[],screenshots:[],errors:[],blocked:[],limitations:['Headless Chromium, not physical mobile or screen-reader certification','Readback persistence is synthetic; parent owns real backend/deployment and MP4 validation','Reload-safe saved presets only; existing in-memory draft lifetime is unchanged']};
const flush=()=>writeFile(join(out,'report.json'),JSON.stringify(report,null,2));
const server=createServer(async(req,res)=>{try{if(req.method!=='GET'||req.url.startsWith('/api/')){res.writeHead(403);return res.end();}const path=new URL(req.url,'http://localhost').pathname;const file=path.startsWith('/assets/')?resolve(root,'.'+path):join(root,'index.html');if(!file.startsWith(root+'/'))throw Error('invalid path');res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.woff2':'font/woff2','.svg':'image/svg+xml'})[extname(file)]||'text/html');res.end(await readFile(file));}catch{res.writeHead(404);res.end();}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
const shot=async(page,name)=>{const path=join(out,name+'.png');await page.screenshot({path,fullPage:true});report.screenshots.push({path,sha256:createHash('sha256').update(await readFile(path)).digest('hex')});};
async function tabTo(page,locator,limit=90){for(let i=0;i<limit;i++){await page.keyboard.press('Tab');if(await locator.evaluate(e=>e===document.activeElement))return i+1;}throw Error('native Tab did not reach target');}
async function openMenu(page,width){if(width<901)await page.getByRole('button',{name:'메뉴 열기',exact:true}).click();}
async function navigate(page,width,path){await openMenu(page,width);await page.locator(`nav a[href="${path}"]`).click();await page.waitForURL(base+path);}
async function chooser(page,width){await openMenu(page,width);await page.getByRole('button',{name:'쇼츠 스타일 고르기',exact:true}).click();await page.getByRole('dialog',{name:'쇼츠 스타일 고르기',exact:true}).waitFor();}
async function manual(page){await page.locator('main > section:not([hidden]) h1').waitFor();const button=page.locator('main > section:not([hidden])').getByRole('button',{name:'직접 조정',exact:true});if(await button.count())await button.click();}
async function geometry(page,selector){return page.locator(selector).evaluateAll(elements=>elements.filter(e=>e.checkVisibility()).map(e=>{const r=e.getBoundingClientRect();return {name:e.getAttribute('aria-label')||e.textContent.trim(),width:r.width,height:r.height,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth};}));}
let browser,currentPage;
try{
 browser=await chromium.launch({executablePath:browserPath,headless:true,args:['--no-sandbox','--disable-background-networking']});report.browser=browser.version();
 for(const [width,height] of [[320,740],[390,844],[1440,900]]){
  const context=await browser.newContext({viewport:{width,height},serviceWorkers:'block'});let presets=[clean,custom].map(p=>({...p})),ttsPayload=null,readbackMode='ok',heldReadback=null;const localCalls=[];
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
   else if(path==='/api/presets'&&method==='POST'){const saved={...body,id:(presets.length+1).toString(16).padStart(32,'0')};presets.push(saved);data=saved;}
   else if(path==='/api/presets'&&method==='GET'){
    if(readbackMode==='hold'){heldReadback=()=>route.fulfill({json:{items:presets}});return;}
    if(readbackMode==='stale')return route.fulfill({json:{items:presets.map(p=>({...p,caption_style:'box',title_style:'banner'}))}});
    data={items:presets};
   } else if(path==='/api/projects'||path==='/api/library')data={items:[]};
   else{report.blocked.push({path,method});return route.abort();}
   return route.fulfill({json:data});
  });
  const page=await context.newPage();currentPage=page;page.on('pageerror',e=>report.errors.push({width,error:e.message}));page.on('dialog',d=>d.accept());
  await page.goto(base+'/studio');await manual(page);await page.getByLabel('화면에 표시할 제목',{exact:false}).fill('보존할 제목');await page.getByLabel('대본 · 자막',{exact:true}).fill('보존할 대본 두 줄\n이 내용은 바뀌지 않습니다');await page.getByRole('button',{name:'기능 확인용 예제',exact:true}).click();await page.getByText('기능 확인용 예제를 생성했습니다.',{exact:true}).waitFor();
  await page.getByLabel('대본 음성 읽기',{exact:true}).selectOption('gemini');await page.getByLabel('읽기 속도',{exact:true}).selectOption('1.2');await page.getByLabel('대본을 Google Gemini에 전송하는 데 동의합니다').check();await page.getByRole('button',{name:'음성 만들기',exact:true}).click();await page.getByText('음성 요청 결과가 확실하지 않습니다.',{exact:false}).waitFor();const receipt=JSON.stringify(ttsPayload);
  await navigate(page,width,'/presets');await page.getByText('보존할 대기 중 대화 요청',{exact:true}).waitFor();await chooser(page,width);
  const chooserDialog=page.getByRole('dialog',{name:'쇼츠 스타일 고르기',exact:true});assert.equal(await chooserDialog.locator('.shorts-starter-card').count(),6);await page.evaluate(()=>document.fonts.ready);
  const thumbnails=await geometry(page,'dialog .starter-sheet');assert.equal(thumbnails.length,6);for(const t of thumbnails)assert(Math.abs(t.width/t.height-9/16)<.005,'9:16 thumbnail '+JSON.stringify(t));
  const controls=await geometry(page,'dialog .shorts-starter-card, dialog button');for(const c of controls){assert(c.width>=44&&c.height>=44,JSON.stringify(c));assert(c.scrollWidth<=c.clientWidth+1,JSON.stringify(c));}assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);await shot(page,`${width}-chooser`);
  // Native Tab traversal reaches all cards, wraps within modal, and Escape restores usable focus.
  let tabCount=await tabTo(page,page.getByRole('button',{name:names[0]+' 선택',exact:true}));assert(await page.locator('.shorts-starter-card').first().evaluate(e=>e.matches(':focus-visible')));await shot(page,`${width}-chooser-keyboard`);
  for(let i=1;i<6;i++){await page.keyboard.press('Tab');assert(await page.getByRole('button',{name:names[i]+' 선택',exact:true}).evaluate(e=>e===document.activeElement));}
  await page.keyboard.press('Escape');assert.equal(await chooserDialog.count(),0);await page.waitForTimeout(50);assert(await page.getByRole('button',{name:width<901?'메뉴 열기':'쇼츠 스타일 고르기',exact:true}).evaluate(e=>e===document.activeElement),'modal Escape restores a visible entry point');
  const rows=[];
  for(let i=0;i<6;i++){
   await chooser(page,width);await tabTo(page,page.getByRole('button',{name:names[i]+' 선택',exact:true}));const beforePosts=localCalls.filter(c=>c.method==='POST'&&c.path==='/api/presets').length;await page.keyboard.press(i%2?'Space':'Enter');
   await page.getByRole('button',{name:'미리보기 접기',exact:true,includeHidden:true}).waitFor({state:'attached'});assert.equal(await page.locator('.preset-workspace.preview-collapsed').count(),0);assert.equal(localCalls.filter(c=>c.method==='POST'&&c.path==='/api/presets').length,beforePosts);assert.equal(await page.getByText('보존할 대기 중 대화 요청',{exact:true}).count(),1);await manual(page);
   assert.equal(await page.getByLabel('프리셋 이름',{exact:true}).inputValue(),names[i]);assert.equal(await page.locator('#preset-mode-caption-style').inputValue(),modes[i][0]);assert.equal(await page.locator('#preset-mode-title-style').inputValue(),modes[i][1]);
   const frame=page.locator('.preset-preview-frame');assert.equal(await frame.getAttribute('data-caption-style'),modes[i][0]);assert.equal(await frame.locator('.preview-title').count(),i===0?1:0);const style=await frame.locator('.preview-caption').evaluate(e=>({background:getComputedStyle(e).backgroundColor,shadow:getComputedStyle(e).textShadow,font:getComputedStyle(e).fontSize,top:getComputedStyle(e).top}));assert.equal(style.background==='rgba(0, 0, 0, 0)',modes[i][0]!=='box');await shot(page,`${width}-style-${i+1}`);
   if(i===0){
    await page.getByLabel('프리셋 이름',{exact:true}).fill('보존할 미저장 변경');await chooser(page,width);await page.getByRole('button',{name:names[1]+' 선택',exact:true}).click();await page.getByRole('dialog',{name:'저장하지 않은 변경이 있습니다'}).getByRole('button',{name:'계속 편집'}).click();assert.equal(await page.getByLabel('프리셋 이름',{exact:true}).inputValue(),'보존할 미저장 변경');await page.getByLabel('프리셋 이름',{exact:true}).fill(names[0]);
    // Held readback blocks apply and duplicate writes until exact GET arrives.
    readbackMode='hold';await page.getByRole('button',{name:'프리셋 저장',exact:true}).click();await page.getByRole('button',{name:'저장 확인 중…',exact:true}).waitFor();assert(await page.getByRole('button',{name:'저장 확인 중…',exact:true}).isDisabled());assert(await page.getByLabel('프리셋 이름',{exact:true}).isDisabled());for(let wait=0;wait<100&&!heldReadback;wait++)await page.waitForTimeout(20);assert(heldReadback);readbackMode='ok';await heldReadback();await page.getByRole('button',{name:'이 스타일로 영상 만들기',exact:true}).waitFor();
   }
   if(i===1){
    readbackMode='stale';await page.getByRole('button',{name:'프리셋 저장',exact:true}).click();await page.getByText('저장 결과를 아직 확인하지 못했습니다.',{exact:false}).waitFor();const writes=localCalls.filter(c=>c.method==='POST'&&c.path==='/api/presets').length;
    await chooser(page,width);await page.getByRole('button',{name:names[2]+' 선택',exact:true}).click();await page.getByRole('dialog',{name:'저장하지 않은 변경이 있습니다'}).getByRole('button',{name:'계속 편집'}).click();readbackMode='ok';await page.getByRole('button',{name:'프리셋 저장',exact:true}).click();await page.getByRole('button',{name:'이 스타일로 영상 만들기',exact:true}).waitFor();assert.equal(localCalls.filter(c=>c.method==='POST'&&c.path==='/api/presets').length,writes);
   }
   await page.getByRole('button',{name:i<2?'이 스타일로 영상 만들기':'저장하고 적용',exact:true}).click();await page.waitForURL(base+'/studio');await manual(page);
   assert.equal(await page.getByLabel('화면에 표시할 제목',{exact:false}).inputValue(),'보존할 제목');assert.equal(await page.getByLabel('대본 · 자막',{exact:true}).inputValue(),'보존할 대본 두 줄\n이 내용은 바뀌지 않습니다');assert.equal(await page.getByLabel('선택한 원본 영상 재생').getAttribute('src'),asset.url);assert.equal(await page.getByLabel('읽기 속도',{exact:true}).inputValue(),'1.2');assert(await page.getByLabel('대본을 Google Gemini에 전송하는 데 동의합니다').isChecked());assert.equal(JSON.stringify(ttsPayload),receipt);
   await page.getByRole('button',{name:'기존 음성 요청 상태 확인',exact:true}).click();assert.equal(localCalls.filter(c=>c.path==='/api/tts/requests'&&c.method==='POST').length,1);
   const saved=presets.at(-1);assert.equal(saved.caption_style,modes[i][0]);assert.equal(saved.title_style,modes[i][1]);rows.push({name:names[i],saved,preview:style,noPostOnChoose:true,receiptPreserved:true});
   await navigate(page,width,'/presets');
  }
  // Both new controls work in Studio; title-only/plain is manual, not a starter.
  await navigate(page,width,'/studio');await manual(page);await page.getByText('스타일 세부 조정',{exact:false}).click();await page.locator('#studio-mode-title-style').selectOption('plain');await page.locator('#studio-mode-caption-style').selectOption('plain');assert.equal(await page.locator('.preview-frame .preview-title').count(),1);assert.equal(await page.locator('.preview-frame .preview-accent').count(),0);const modeControls=await geometry(page,'.style-mode-fields select');assert(modeControls.every(c=>c.width>=44&&c.height>=44));await shot(page,`${width}-studio-manual-modes`);
  // Saving is durable in the fixture, while pre-existing entries and history remain byte-equal.
  assert.deepEqual(presets.slice(0,2),[clean,custom]);assert.equal(JSON.stringify(conversation.turns[0].context),JSON.stringify(chatContext));assert.equal(presets.length,8);assert.equal(localCalls.filter(c=>c.path==='/api/presets'&&c.method==='POST').length,6);
  await page.reload();await navigate(page,width,'/presets');for(let i=0;i<6;i++){await openMenu(page,width);await page.getByRole('button',{name:names[i]+' 프리셋 열기',exact:true}).click();await manual(page);assert.equal(await page.locator('#preset-mode-caption-style').inputValue(),modes[i][0]);assert.equal(await page.locator('#preset-mode-title-style').inputValue(),modes[i][1]);}assert.equal(localCalls.filter(c=>c.path==='/api/presets'&&c.method==='POST').length,6);await shot(page,`${width}-reloaded`);
  report.rows.push({width,height,thumbnails,controls,tabCount,rows,modeControls,assertions:{sixSavedReloaded:true,legacyPreserved:true,pendingChatContextPreserved:true,pendingTtsExactIdGetOnly:true,dirtyGuard:true,staleReadbackGuard:true,heldReadback:true,noAutomaticWrite:true,newTargets44px:true,keyboard:true}});await flush();await context.close();
 }
 assert.equal(report.rows.length,3);assert.deepEqual(report.errors,[]);assert.deepEqual(report.blocked,[]);report.passed=true;await flush();console.log(JSON.stringify({passed:true,viewports:report.rows.length,recipesEach:6,screenshots:report.screenshots.length,browser:report.browser}));
}catch(error){if(currentPage){await shot(currentPage,'failure');await writeFile(join(out,'failure-dom.txt'),await currentPage.locator('body').innerText());}report.passed=false;report.failure=error.stack;await flush();throw error;}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
