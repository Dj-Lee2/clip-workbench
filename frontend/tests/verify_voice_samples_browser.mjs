// Focused compiled /voices browser verification; fixtures + Audio mock ONLY.
// No provider, backend, SSH, real speech, or production access.
// node frontend/tests/verify_voice_samples_browser.mjs <playwright/index.mjs> <browser> <scratch-build> <evidence-out>
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {resolve, join, extname, dirname} from 'node:path';
import {createHash} from 'node:crypto';
const [modulePath, browserPath, buildArg, outArg] = process.argv.slice(2);
const {chromium} = await import(modulePath);
const out=resolve(outArg), root=resolve(buildArg); await mkdir(out,{recursive:true});
const ids=['Despina','Algieba','Kore'];
const script='안녕하세요. 클립작업실입니다. 오늘의 이야기를 쉽고 또렷하게 전해 드립니다. 같은 문장을 듣고, 영상에 어울리는 목소리를 골라 보세요.';
const manifest={schema_version:1,model:'gemini-3.8-flash-tts',script,tempo:1,voices:ids.map((id,i)=>({id,audio_url:`/assets/voice-samples/v1/${id}.wav`,duration_seconds:12+i,sha256:'0'.repeat(64)}))};
const preset={id:'clean',name:'기본 스타일',description:'synthetic fixture',background:'#f2f4f8',title_color:'#223344',caption_color:'#ffffff',accent:'#446699',font_size:36,caption_y:.78,fit:'contain'};
const status={available:true,default_voice_id:'Despina',voices:ids.map(id=>({id,name:id})),tempos:[.9,1,1.1,1.2],limits:{max_script_chars:600,max_seconds:180},notice:'synthetic fixture'};
const report={kind:'Compiled frontend; synthetic API + manifest; instrumented Audio MOCK, NOT real audio playback/decoding/speech evidence',rows:[],screenshots:[],calls:[],blocked:[],pageErrors:[],consoleErrors:[],limitations:['No real sample bytes, voice quality, backend allowlist, synthesis, production, physical mobile, or screen-reader certification.','Manifest sha256 fields are placeholder fixture metadata, not audio integrity evidence.','Only the focused /voices route and its studio selection bridge are tested.']};
const flush=()=>writeFile(join(out,'report.json'),JSON.stringify(report,null,2));
const server=createServer(async(req,res)=>{try{
 if(req.method!=='GET'||req.url.startsWith('/api/')||req.url.startsWith('/assets/voice-samples/')){res.writeHead(403);res.end('fixture interception required');return;}
 const pathname=new URL(req.url,'http://localhost').pathname;
 const file=pathname.startsWith('/assets/')?resolve(root,'.'+pathname):join(root,'index.html');
 if(!file.startsWith(root+'/')){res.writeHead(403);res.end();return;}
 const data=await readFile(file);res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.woff2':'font/woff2','.png':'image/png'})[extname(file)]||'text/html');res.end(data);
 }catch{res.writeHead(404);res.end();}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
const save=async(page,name,fullPage=true)=>{const path=join(out,name+'.png');await page.screenshot({path,fullPage});report.screenshots.push({name,path,fullPage,sha256:createHash('sha256').update(await readFile(path)).digest('hex')});};
const metrics=page=>page.evaluate(()=>({width:innerWidth,documentWidth:document.documentElement.scrollWidth,documentHeight:document.documentElement.scrollHeight,title:document.title,h1:document.querySelector('.voice-gallery h1')?.textContent,controls:[...document.querySelectorAll('.voice-gallery button,.studio-voice .voice-gallery-link,.sidebar a[href="/voices"]')].filter(e=>e.checkVisibility()).map(e=>{const r=e.getBoundingClientRect();return {name:e.getAttribute('aria-label')||e.textContent.trim(),tag:e.tagName,x:r.x,y:r.y,width:r.width,height:r.height,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth};}),duplicates:[...document.querySelectorAll('[id]')].map(e=>e.id).filter((x,i,a)=>a.indexOf(x)!==i)}));
const checkMetrics=m=>{assert.equal(m.documentWidth,m.width,'horizontal document overflow');assert.deepEqual(m.duplicates,[]);assert(m.controls.length>=6);for(const c of m.controls){assert(c.width>=44&&c.height>=44,JSON.stringify(c));assert(c.scrollWidth<=c.clientWidth+1,'control content clipping: '+JSON.stringify(c));}};
async function tabTo(page,locator,limit=60){for(let i=0;i<limit;i++){await page.keyboard.press('Tab');if(await locator.evaluate(e=>e===document.activeElement))return i+1;}throw new Error('Native Tab did not reach '+await locator.getAttribute('aria-label'));}
let browser;
try{
 browser=await chromium.launch({executablePath:browserPath,headless:true,args:['--no-sandbox','--disable-background-networking','--disable-component-update']});
 report.browser=browser.version();report.playwright=JSON.parse(await readFile(join(dirname(modulePath),'package.json'),'utf8')).version;
 for(const [width,height] of [[320,740],[390,844],[1440,900]]){
  const context=await browser.newContext({viewport:{width,height},serviceWorkers:'block'});let manifestMode='ok';
  await context.addInitScript(()=>{
   window.__audioLog=[];window.__audioObjects=[];window.__rejectNextAudio=false;
   window.Audio=class MockAudio {
    constructor(src){this.src=src;this.currentTime=0;this.paused=true;this.onended=null;this.onerror=null;this.serial=window.__audioObjects.length;window.__audioObjects.push(this);window.__audioLog.push({event:'construct',src,serial:this.serial});}
    play(){window.__audioLog.push({event:'play',src:this.src,serial:this.serial,time:this.currentTime,rate:this.playbackRate});if(window.__rejectNextAudio){window.__rejectNextAudio=false;return Promise.reject(new Error('Synthetic audio failure'));}this.paused=false;return Promise.resolve();}
    pause(){this.paused=true;window.__audioLog.push({event:'pause',serial:this.serial});}
    removeAttribute(key){if(key==='src')this.src='';}
    load(){window.__audioLog.push({event:'load',serial:this.serial});}
   };
  });
  await context.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
   if(url.origin!==base||method!=='GET'){report.blocked.push({width,path,origin:url.origin,method});return route.abort('blockedbyclient');}
   if(path==='/assets/voice-samples/v1/manifest.json'){
    report.calls.push({width,path,method,fixture:manifestMode});
    return manifestMode==='error'?route.fulfill({status:503,json:{detail:'synthetic manifest failure'}}):route.fulfill({json:manifest});
   }
   if(path.startsWith('/assets/voice-samples/')){report.blocked.push({width,path,method,reason:'Audio is mocked; unexpected real asset request'});return route.abort();}
   if(!path.startsWith('/api/'))return route.continue();
   report.calls.push({width,path,method});let data;
   if(path==='/api/session')data={token:'synthetic-only'};
   else if(path==='/api/bootstrap')data={app_name:'클립작업실',version:'synthetic',deployment_mode:'web',platform:'Linux',ffmpeg_ready:true,capcut_detected:false,capcut_dir:null,voices:[],presets:[preset],library:[],projects:[],limits:{upload_mb:300,max_seconds:180},notice:'synthetic fixture'};
   else if(path==='/api/chat/status')data={enabled:false,limits:{},remaining:{},privacy_notice:'synthetic disabled'};
   else if(path==='/api/chat/conversations'||path==='/api/library'||path==='/api/projects')data={items:[]};
   else if(path==='/api/tts/status')data=status;
   else {report.blocked.push({width,path,method,reason:'unlisted API'});return route.abort();}
   return route.fulfill({json:data});
  });
  const page=await context.newPage();page.on('pageerror',e=>report.pageErrors.push({width,message:e.message}));page.on('console',m=>{if(m.type()==='error')report.consoleErrors.push({width,text:m.text()});});
  await page.goto(base+'/voices');await page.getByRole('button',{name:'Kore 미리듣기',exact:true}).waitFor();await page.evaluate(()=>document.fonts.ready);
  assert.equal(await page.title(),'클립작업실 · Google 음성');
  const nav=page.locator('.sidebar a[href="/voices"]');assert.equal(await nav.getAttribute('aria-current'),'page');assert.equal((await nav.textContent()).trim(),'Google 음성');
  const initial=await metrics(page);checkMetrics(initial);await save(page,`${width}-gallery`);
  if(width<901){await page.getByRole('button',{name:'메뉴 열기',exact:true}).click();await nav.waitFor({state:'visible'});await nav.scrollIntoViewIfNeeded();const box=await nav.boundingBox();assert(box.width>=44&&box.height>=44);await save(page,`${width}-sidebar`);await page.keyboard.press('Escape');assert.equal(await page.getByRole('button',{name:'메뉴 열기',exact:true}).getAttribute('aria-expanded'),'false');}else{await nav.scrollIntoViewIfNeeded();await save(page,`${width}-sidebar`);}
  const first=page.getByRole('button',{name:'Despina 미리듣기',exact:true});const tabCount=await tabTo(page,first);await page.keyboard.press('Enter');await page.getByRole('button',{name:'Despina 일시정지',exact:true}).waitFor();
  await page.evaluate(()=>window.__audioObjects.at(-1).currentTime=2.25);await page.keyboard.press('Space');await first.waitFor();await page.keyboard.press('Enter');await page.getByRole('button',{name:'Despina 일시정지',exact:true}).waitFor();assert.equal(await page.evaluate(()=>window.__audioObjects.at(-1).currentTime),2.25);
  await page.keyboard.press('Tab');assert(await page.locator('.voice-sample-list').getByRole('button',{name:'Despina 이 음성 사용',exact:true}).evaluate(e=>e===document.activeElement));await page.keyboard.press('Tab');assert(await page.getByRole('button',{name:'Algieba 미리듣기',exact:true}).evaluate(e=>e===document.activeElement));await page.keyboard.press('Space');await page.getByRole('button',{name:'Algieba 일시정지',exact:true}).waitFor();assert.equal(await page.evaluate(()=>window.__audioObjects.filter(a=>!a.paused).length),1);
  await page.keyboard.press('Tab');await page.keyboard.press('Tab');assert(await page.getByRole('button',{name:'Kore 미리듣기',exact:true}).evaluate(e=>e===document.activeElement));await page.keyboard.press('Enter');await page.getByRole('button',{name:'Kore 일시정지',exact:true}).waitFor();assert.equal(await page.evaluate(()=>window.__audioObjects.filter(a=>!a.paused).length),1);
  const keyboardFocus=await page.evaluate(()=>{const e=document.activeElement,s=getComputedStyle(e),r=e.getBoundingClientRect();return {name:e.getAttribute('aria-label'),focusVisible:e.matches(':focus-visible'),outline:s.outline,bounds:{x:r.x,y:r.y,width:r.width,height:r.height}};});assert(keyboardFocus.focusVisible);await save(page,`${width}-keyboard-playing`);await save(page,`${width}-keyboard-viewport`,false);keyboardFocus.skipLink=await page.locator('.skip-link').evaluate(e=>({focused:e===document.activeElement,top:e.getBoundingClientRect().top,bottom:e.getBoundingClientRect().bottom}));assert(keyboardFocus.skipLink.bottom<0,'unfocused skip link must remain outside viewport');
  await page.evaluate(()=>window.__audioObjects.at(-1).onended());await page.getByRole('button',{name:'Kore 미리듣기',exact:true}).waitFor();assert.equal(await page.evaluate(()=>window.__audioObjects.filter(a=>!a.paused).length),0);
  // Real native keyboard selection; route transfer must not consent or synthesize.
  await page.keyboard.press('Tab');assert(await page.locator('.voice-sample-list').getByRole('button',{name:'Kore 이 음성 사용',exact:true}).evaluate(e=>e===document.activeElement));await page.keyboard.press('Enter');await page.waitForURL(base+'/studio');await page.getByLabel('Google 음성',{exact:true}).waitFor({state:'attached'});if(!(await page.getByLabel('Google 음성',{exact:true}).isVisible()))await page.locator('.studio-voice summary').click();await page.getByLabel('Google 음성',{exact:true}).waitFor();
  assert.equal(await page.getByLabel('Google 음성',{exact:true}).inputValue(),'Kore');assert.equal(await page.getByLabel('대본 음성 읽기',{exact:true}).inputValue(),'gemini');assert.equal(await page.title(),'클립작업실 · 영상 제작');assert(!(await page.getByLabel('대본을 Google에 전송하는 데 동의합니다').isChecked()));assert(await page.getByRole('button',{name:'음성 만들기',exact:true}).isDisabled());
  const draft=page.getByLabel('음성 대본 · 자막',{exact:true});await draft.fill('보존할 브라우저 합성 테스트 대본');await page.getByLabel('읽기 속도',{exact:true}).selectOption('1.2');await page.getByLabel('대본을 Google에 전송하는 데 동의합니다').check();
  const bridge=page.locator('.studio-voice .voice-gallery-link');const bridgeBox=await bridge.boundingBox();assert(bridgeBox.height>=44&&bridgeBox.width>=44);await tabTo(page,bridge);await page.keyboard.press('Enter');await page.waitForURL(base+'/voices');await page.getByRole('button',{name:'Kore 미리듣기',exact:true}).waitFor();
  // Playback failure and stored-only retry, with real error-state geometry.
  await page.evaluate(()=>window.__rejectNextAudio=true);await tabTo(page,page.getByRole('button',{name:'Despina 미리듣기',exact:true}));await page.keyboard.press('Enter');const retry=page.getByRole('button',{name:'Despina 저장된 예시 다시 듣기',exact:true});await retry.waitFor();const errorMetrics=await metrics(page);checkMetrics(errorMetrics);await save(page,`${width}-audio-error`);await tabTo(page,retry);await page.keyboard.press('Enter');await page.getByRole('button',{name:'Despina 일시정지',exact:true}).waitFor();
  const choice=ids[width===320?0:width===390?1:2];await tabTo(page,page.locator('.voice-sample-list').getByRole('button',{name:`${choice} 이 음성 사용`,exact:true}));await page.keyboard.press('Space');await page.waitForURL(base+'/studio');await page.getByLabel('Google 음성',{exact:true}).waitFor({state:'attached'});if(!(await page.getByLabel('Google 음성',{exact:true}).isVisible()))await page.locator('.studio-voice summary').click();await page.getByLabel('Google 음성',{exact:true}).waitFor();assert.equal(await page.getByLabel('Google 음성',{exact:true}).inputValue(),choice);assert.equal(await draft.inputValue(),'보존할 브라우저 합성 테스트 대본');assert.equal(await page.getByLabel('읽기 속도',{exact:true}).inputValue(),'1.2');assert(!(await page.getByLabel('대본을 Google에 전송하는 데 동의합니다').isChecked()),'an explicit new voice selection resets consent without creating a request');assert.equal(await page.evaluate(()=>window.__audioObjects.filter(a=>!a.paused).length),0);await save(page,`${width}-studio-selected`);await page.getByLabel('Google 음성',{exact:true}).scrollIntoViewIfNeeded();await save(page,`${width}-studio-voice-viewport`,false);
  // Manifest failure must expose an explicit keyboard retry, no automatic retry.
  manifestMode='error';await bridge.click();await page.getByText('음성 예시 목록을 불러오지 못했습니다.',{exact:false}).waitFor();assert.equal(await page.locator('.voice-sample-card').count(),0);await save(page,`${width}-manifest-error`);const manifestRetry=page.locator('.voice-gallery').getByRole('button',{name:'다시 시도',exact:true});const retryBox=await manifestRetry.boundingBox();assert(retryBox.width>=44&&retryBox.height>=44);await tabTo(page,manifestRetry);manifestMode='ok';await page.keyboard.press('Enter');await page.getByRole('button',{name:'Kore 미리듣기',exact:true}).waitFor();
  const audioLog=await page.evaluate(()=>window.__audioLog);for(const e of audioLog.filter(x=>x.event==='play')){assert.match(e.src,/^\/assets\/voice-samples\/v1\/(Despina|Algieba|Kore)\.wav$/);assert.equal(e.rate,1);}
  const ax=await(await context.newCDPSession(page)).send('Accessibility.getFullAXTree');const names=ax.nodes.map(n=>n.name?.value).filter(Boolean);for(const id of ids)for(const suffix of ['미리듣기','이 음성 사용'])assert(names.includes(`${id} ${suffix}`));
  assert.equal(report.calls.filter(c=>c.width===width&&c.path==='/assets/voice-samples/v1/manifest.json').length,4,'one manifest request per mount, one manual retry');
  report.rows.push({width,height,initial,errorMetrics,keyboardFocus,tabCount,bridgeBox,manifestRetryBox:retryBox,choice,audioLog,assertions:{titleSidebar:true,allNewControls44px:true,noDocumentOverflow:true,keyboardEnterSpaceTab:true,mockPauseResumeSwitchEnd:true,mockAudioFailureRetry:true,selectionNavigation:true,draftTempoPreserved:true,consentNotGrantedBySelection:true,selectionResetsConsent:true,unmountStopsMockAudio:true,manifestFailureRetry:true,axButtonNames:true}});await flush();await context.close();
 }
 assert.equal(report.rows.length,3);assert.deepEqual(report.blocked,[]);assert.deepEqual(report.pageErrors,[]);assert.equal(report.calls.filter(c=>c.method!=='GET').length,0);report.passed=true;await flush();console.log(JSON.stringify({passed:true,rows:report.rows.length,screenshots:report.screenshots.length,blocked:report.blocked.length,pageErrors:report.pageErrors.length,browser:report.browser,playwright:report.playwright}));
}catch(e){report.passed=false;report.failure=e.stack;await flush();await writeFile(join(out,'failure.txt'),e.stack);throw e;}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
