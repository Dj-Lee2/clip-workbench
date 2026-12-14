// Compiled UI + synthetic API/WAV only. No provider, credentials, or real render.
// node tests/verify_tts_browser.mjs <playwright-core path> <browser> <out> [scratch-build]
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {resolve,join} from 'node:path';
import {createHash} from 'node:crypto';
const [modulePath,browserPath,outArg,buildArg]=process.argv.slice(2);
const {chromium}=await import(modulePath);const out=resolve(outArg);await mkdir(out,{recursive:true});
const root=resolve(buildArg || 'clipworkbench/static');
const server=createServer(async(req,res)=>{try {const file=req.url.startsWith('/assets/')?join(root,req.url):join(root,'index.html');const data=await readFile(file);res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':file.endsWith('.woff2')?'font/woff2':'text/html');res.end(data);}catch{res.writeHead(404);res.end();}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
const wav=Buffer.alloc(44+24000*2*2);wav.write('RIFF');wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(24000,24);wav.writeUInt32LE(48000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(wav.length-44,40);for(let i=0;i<48000;i++)wav.writeInt16LE(Math.round(1500*Math.sin(2*Math.PI*220*i/24000)),44+i*2);
const preset={id:'clean',name:'기본 스타일',description:'synthetic fixture',background:'#f2f4f8',title_color:'#223344',caption_color:'#ffffff',accent:'#446699',font_size:36,caption_y:.78,fit:'contain'};
const asset={id:'b'.repeat(32),name:'synthetic-source.mp4',duration:6,width:1280,height:720,has_audio:false,size:1000,url:'/api/media/'+'b'.repeat(32)};
const status={available:true,default_voice_id:'Despina',voices:['Despina','Algieba','Kore'].map(id=>({id,name:id})),tempos:[.9,1,1.1,1.2],limits:{max_script_chars:600,max_seconds:180},notice:'synthetic fixture'};
const complete=p=>({...p,consent:undefined,status:'completed',audio_id:'a'.repeat(32),audio_url:'/api/tts/audio/'+'a'.repeat(32),duration_seconds:2,error:null});
const rows=[],screenshots=[],errors=[];let browser,currentPage;
const save=async(page,name)=>{const file=join(out,name+'.png');await page.screenshot({path:file,fullPage:true});screenshots.push({path:file,sha256:createHash('sha256').update(await readFile(file)).digest('hex')});return file;};
const geometry=async page=>page.evaluate(()=>({width:innerWidth,documentWidth:document.documentElement.scrollWidth,controls:[...document.querySelectorAll('.studio-voice select,.studio-voice button,.studio-voice summary,.studio-voice .tts-consent')].filter(e=>e.checkVisibility()).map(e=>({name:e.id||e.textContent.trim(),width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height,border:getComputedStyle(e).borderColor})),duplicates:[...document.querySelectorAll('[id]')].map(e=>e.id).filter((id,i,a)=>a.indexOf(id)!==i)}));
try{
 browser=await chromium.launch({executablePath:browserPath,headless:true,args:['--no-sandbox']});
 for(const [width,height] of [[1440,900],[390,844],[320,740]])for(const manual of [false,true]){
  const context=await browser.newContext({viewport:{width,height}});const calls=[],records=new Map();let failNext=false,missing=false;
  await context.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url());if(url.origin!==base){await route.abort();throw new Error('External network forbidden: '+url.origin);}
   if(!url.pathname.startsWith('/api/'))return route.continue();
   const path=url.pathname,method=req.method(),body=req.postData()&&req.headers()['content-type']?.includes('application/json')?req.postDataJSON():null;calls.push({path,method,body});
   let data;
   if(path==='/api/session')data={token:'synthetic-only'};
   else if(path==='/api/bootstrap')data={app_name:'클립작업실',version:'synthetic',platform:'Linux',ffmpeg_ready:true,capcut_detected:false,capcut_dir:null,voices:[],presets:[preset],library:[],projects:[],limits:{upload_mb:300,max_seconds:180},notice:'synthetic fixture'};
   else if(path==='/api/chat/status')data={enabled:false,limits:{},remaining:{},privacy_notice:'synthetic disabled: independent chat regression covered separately'};
   else if(path.startsWith('/api/chat/conversations'))data={items:[]};
   else if(path==='/api/tts/status'){if(missing)return route.fulfill({status:404,json:{detail:'synthetic absent'}});data=status;}
   else if(path==='/api/tts/requests'){
    assert.equal(method,'POST');assert.equal(body.consent,true);assert.match(body.request_id,/^[0-9a-f]{32}$/);assert.deepEqual(Object.keys(body).sort(),['consent','request_id','script','tempo','voice_id']);assert(!records.has(body.request_id),'duplicate inference');records.set(body.request_id,complete(body));if(failNext){failNext=false;return route.abort('failed');}data=records.get(body.request_id);
   }
   else if(path.startsWith('/api/tts/requests/')){data=records.get(path.split('/').at(-1));if(!data)return route.fulfill({status:404,json:{detail:'synthetic absent'}});}
   else if(path.startsWith('/api/tts/audio/'))return route.fulfill({body:wav,contentType:'audio/wav',headers:{'Cache-Control':'no-store'}});
   else if(path==='/api/media'||path==='/api/media/demo')data=asset;
   else if(path.startsWith('/api/media/'))return route.fulfill({body:Buffer.alloc(0),contentType:'video/mp4'});
   else if(path==='/api/jobs'){assert.equal(body.tts_audio_id,'a'.repeat(32));data={id:'c'.repeat(32),status:'queued',progress:0,message:'synthetic accepted'};}
   else if(path.startsWith('/api/jobs/'))data={id:'c'.repeat(32),status:'failed',progress:0,message:'synthetic renderer not executed',error:'synthetic renderer not executed',result:null,downloads:null};
   else return route.fulfill({status:404,json:{detail:'unexpected synthetic route '+path}});
   await route.fulfill({json:data});
  });
  const page=currentPage=await context.newPage();page.on('pageerror',e=>errors.push(e.message));await page.goto(base+'/studio');await page.getByRole('heading',{name:'영상 제작',exact:true}).waitFor();
  assert.equal(calls.filter(c=>c.path==='/api/tts/requests').length,0);
  if(manual)await page.getByRole('button',{name:'직접 조정',exact:true}).click();
  else {await save(page,`${width}-chat-collapsed`);await page.locator('.studio-voice summary').click();}
  await page.getByLabel('대본 음성 읽기',{exact:true}).selectOption('gemini');
  const script=page.getByLabel(manual?'대본 · 자막':'음성 대본 · 자막',{exact:true});await script.fill('브라우저 검증용 합성 대본입니다.');
  assert(await page.getByRole('button',{name:'음성 만들기',exact:true}).isDisabled());
  assert.equal(await page.getByLabel('Google 음성',{exact:true}).inputValue(),'Despina');
  const consent=page.getByLabel('대본을 Google에 전송하는 데 동의합니다');
  // Real tab focus and Space activation starting from the preceding speed selector.
  await page.getByLabel('읽기 속도',{exact:true}).click();await page.keyboard.press('Escape');await page.keyboard.press('Tab');assert(await consent.evaluate(e=>document.activeElement===e));await page.keyboard.press('Space');assert(await consent.isChecked());await page.keyboard.press('Tab');assert(await page.getByRole('button',{name:'음성 만들기',exact:true}).evaluate(e=>document.activeElement===e));await page.keyboard.press('Enter');
  const audio=page.getByLabel('생성된 Google 음성 미리듣기');await audio.waitFor();await page.waitForFunction(()=>document.querySelector('.tts-preview audio')?.readyState>=2);await audio.evaluate(async e=>{await e.play();});await page.waitForFunction(()=>document.querySelector('.tts-preview audio')?.currentTime>0);await audio.evaluate(e=>e.pause());
  assert(await page.getByRole('button',{name:'영상 만들기',exact:true}).isDisabled(),'no-source guard');
  const ax=await(await context.newCDPSession(page)).send('Accessibility.getFullAXTree');const names=ax.nodes.map(n=>n.name?.value).filter(Boolean);for(const name of ['대본 음성 읽기','Google 음성','읽기 속도','대본을 Google에 전송하는 데 동의합니다','음성 만들기','생성된 Google 음성 미리듣기'])assert(names.includes(name),'missing AX name '+name);
  await audio.scrollIntoViewIfNeeded();const metrics=await geometry(page);assert.equal(metrics.documentWidth,width);assert.deepEqual(metrics.duplicates,[]);assert(metrics.controls.every(c=>c.height>=44));await save(page,`${width}-${manual?'manual':'chat'}-audio-ready`);
  // Edits invalidate without additional synthesis. Lost response recovers original ID with GET only.
  await page.getByLabel('읽기 속도',{exact:true}).selectOption('1.2');assert.equal(await audio.count(),0);assert.equal(calls.filter(c=>c.path==='/api/tts/requests').length,1);
  failNext=true;await page.getByRole('button',{name:'음성 만들기',exact:true}).click();await page.getByText('음성 요청 결과가 확실하지 않습니다.',{exact:false}).waitFor();const lost=calls.filter(c=>c.path==='/api/tts/requests').at(-1).body;
  await page.getByRole('button',{name:'기존 음성 요청 상태 확인',exact:true}).click();await audio.waitFor();assert.equal(calls.filter(c=>c.path==='/api/tts/requests').length,2);assert.equal(calls.filter(c=>c.path.startsWith('/api/tts/requests/')).at(-1).path,`/api/tts/requests/${lost.request_id}`);
  // Upload fixture then selected range too short; no synthesis or job is issued.
  await page.locator('#video-file').setInputFiles({name:'synthetic.mp4',mimeType:'video/mp4',buffer:Buffer.from('synthetic fixture')});await page.getByText('내 영상 파일을 불러왔습니다.',{exact:true}).waitFor();
  if(!manual)await page.getByRole('button',{name:'직접 조정',exact:true}).click();
  await page.getByLabel('종료 시간 (초)',{exact:true}).fill('1');assert(await page.getByRole('button',{name:'영상 만들기',exact:true}).isDisabled());await page.getByText('실제 출력 구간 1.000초에 음성을 모두 담을 수 없습니다.',{exact:false}).waitFor();
  await page.getByLabel('종료 시간 (초)',{exact:true}).fill('5');if(!manual)await page.getByRole('button',{name:'AI 대화로 돌아가기',exact:true}).click();await page.getByRole('button',{name:'영상 만들기',exact:true}).click();await page.waitForFunction(()=>document.body.textContent.includes('synthetic renderer not executed'));const job=calls.find(c=>c.path==='/api/jobs');assert.equal(job.body.tts_tempo,1.2);assert.equal(job.body.voice_id,'Despina');assert.equal(job.body.tts_mode,'gemini');assert.equal(calls.filter(c=>c.path==='/api/tts/requests').length,2);
  // Missing new API remains backward compatible with old server.
  missing=true;await page.reload();await page.getByRole('button',{name:'직접 조정',exact:true}).click();await page.getByText('Google 음성 연결을 사용할 수 없습니다.',{exact:false}).waitFor();assert(await page.getByLabel('대본 음성 읽기',{exact:true}).isDisabled());await page.getByRole('button',{name:'기능 확인용 예제',exact:true}).click();await page.getByText('기능 확인용 예제를 생성했습니다.',{exact:true}).waitFor();assert(await page.getByRole('button',{name:'영상 만들기',exact:true}).isEnabled());
  rows.push({width,height,mode:manual?'manual':'chat',metrics,ttsPosts:2,recoveryId:lost.request_id,audioDecodedAndPlayed:true,keyboardConsentAndGenerate:true,axNamesVerified:true,missingStatusFallback:true,savedAudioJob:job.body});await writeFile(join(out,'report.json'),JSON.stringify({kind:'synthetic API/PCM WAV compiled browser; not Gemini or backend render evidence',browser:browser.version(),rows,screenshots,pageErrors:errors},null,2));await context.close();
 }
 assert.equal(rows.length,6);assert.deepEqual(errors,[]);console.log(JSON.stringify({rows:rows.length,screenshots:screenshots.length,pageErrors:errors,browser:browser.version()}));
}catch(e){if(currentPage&&!currentPage.isClosed()){await save(currentPage,'failure');await writeFile(join(out,'failure-dom.txt'),await currentPage.locator('body').innerText());}await writeFile(join(out,'failure.txt'),e.stack);throw e;}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
