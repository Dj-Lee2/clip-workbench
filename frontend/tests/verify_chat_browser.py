"""Synthetic API-only compiled UI acceptance. No real provider/render claims."""
import functools,http.server,json,threading,argparse,base64
from pathlib import Path
from playwright.sync_api import sync_playwright
p=argparse.ArgumentParser();p.add_argument('--static',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--browser',required=True);p.add_argument('--media',type=Path);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
class Handler(http.server.SimpleHTTPRequestHandler):
 def do_GET(self):
  if not self.path.startswith('/assets/'):self.path='/index.html'
  super().do_GET()
 def log_message(self,*args):pass
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(a.static.resolve())));threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
preset=dict(id='clean',name='기본 스타일',description='synthetic fixture',background='#f2f4f8',title_color='#223344',caption_color='#ffffff',accent='#446699',font_size=36,caption_y=.78,fit='contain')
asset=dict(id='1'*32,name='synthetic-source.mp4',duration=6,width=1280,height=720,has_audio=False,size=10000,url='/api/media/'+'1'*32)
job=dict(id='2'*32,status='completed',progress=100,message='Synthetic completed fixture',error=None,result=dict(video_file='video.mp4',subtitles_file='subtitles.srt',duration=6,width=720,height=1280,timing_mode='estimated',capcut_folder='fixture',warnings=[]),downloads=dict(video='/api/jobs/'+'2'*32+'/files/video.mp4',subtitles='/api/jobs/'+'2'*32+'/files/subtitles.srt',capcut='/api/jobs/'+'2'*32+'/files/capcut.zip'),created_at='2026-11-14T00:00:00Z',title='Synthetic result',asset_id=asset['id'])
png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1kAAAAASUVORK5CYII=')
rows=[];errors=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path=a.browser,headless=True,args=['--no-sandbox'])
 for width,height in [(1440,900),(1366,768),(390,844),(320,740),(390,420),(320,420)]:
  context=browser.new_context(viewport=dict(width=width,height=height));conversations={};items=[dict(preset)];calls=[];enabled=[True];job_reads=[0]
  def api(route):
   path=route.request.url.split(base)[-1];method=route.request.method;body=route.request.post_data_json if method=='POST' and 'application/json' in route.request.headers.get('content-type','') else None;calls.append(dict(path=path,method=method,body=body))
   if path=='/api/session':data={'token':'synthetic-browser-fixture'}
   elif path=='/api/bootstrap':data=dict(app_name='클립작업실',version='synthetic',deployment_mode='web',platform='Linux',ffmpeg_ready=True,capcut_detected=False,capcut_dir=None,voices=[],presets=items,library=[],projects=[job] if any(c['job_ids'] for c in conversations.values()) else [],limits=dict(upload_mb=300,max_seconds=180),notice='synthetic fixture')
   elif path=='/api/chat/status':data=dict(enabled=enabled[0],provider='OpenAI',model='synthetic-model',limits=dict(global_requests_per_day=100,session_requests_per_day=20,ip_requests_per_day=30,max_message_chars=3000,max_attachments=2),remaining=dict(global_requests=99,session_requests=19),privacy_notice='synthetic fixture')
   elif path.startswith('/api/chat/conversations?'):data={'items':[dict((k,v) for k,v in c.items() if k!='turns') for c in conversations.values() if c['mode']==path.split('=')[-1]]}
   elif path=='/api/chat/conversations':
    cid=f'{len(conversations)+10:032x}';data=dict(id=cid,title='Synthetic '+body['mode'],mode=body['mode'],revision=0,created_at='2026-11-14T00:00:00Z',updated_at='2026-11-14T00:00:00Z',job_ids=[],turns=[]);conversations[cid]=data
   elif path.startswith('/api/chat/conversations/'):
    cid=path.split('/')[4];c=conversations[cid]
    if path.endswith('/messages'):
     assert body['consent'] is True and 'id' not in body['context']['preset'];assert len(body['request_id'])==32
     t=dict(id=body['request_id'],user_text=body['message'],assistant_text='합성 테스트 응답: 배경과 제목을 제안합니다.',state='completed',error=None,proposal=dict(preset_patch={'background':'#224466'},draft_patch={'title':'합성 제안 제목'},suggest_render=True),context=body['context'],attachments=[dict(id='3'*32,url='/api/chat/attachments/'+'3'*32,name='reference.png',bytes=100,width=1,height=1)] if body['attachment_ids'] else [],created_at='2026-11-14T00:00:00Z');c['turns'].append(t);c['revision']+=1;data=dict(conversation=c,turn=t)
    elif path.endswith('/jobs'):
     if body['job_id'] not in c['job_ids']:c['job_ids'].append(body['job_id']);c['revision']+=1
     data=c
    else:data=c
   elif path=='/api/chat/attachments':data=dict(id='3'*32,url='/api/chat/attachments/'+'3'*32,name='reference.png',bytes=100,width=1,height=1)
   elif path.startswith('/api/chat/attachments/'):
    route.fulfill(body=png,content_type='image/png');return
   elif path=='/api/presets' and method=='POST':data={**body,'id':'4'*32};items.append(data)
   elif path=='/api/presets':data={'items':items}
   elif path in ['/api/library','/api/projects']:data={'items':[]}
   elif path in ['/api/media','/api/media/demo']:data=asset
   elif path=='/api/jobs':data=dict(id=job['id'],status='queued',progress=0,message='synthetic queued')
   elif path==f"/api/jobs/{job['id']}":
    job_reads[0]+=1;data={**job,'status':'running','progress':37,'message':'Synthetic server progress 37%','result':None,'downloads':None} if job_reads[0]<=2 else job
   elif path.startswith('/api/media/') or path.endswith('/files/video.mp4'):
    if a.media:route.fulfill(path=str(a.media),content_type='video/mp4')
    else:route.fulfill(body=b'',content_type='video/mp4')
    return
   else:route.fulfill(status=404,json={'detail':'missing synthetic route '+path});return
   route.fulfill(json=data)
  context.route('**/api/**',api);page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(base+'/presets');page.get_by_role('heading',name='프리셋 작업실',exact=True).wait_for();page.get_by_role('button',name='대화 시작',exact=True).click();panel=page.get_by_role('region',name='프리셋 AI 대화')
  field=panel.get_by_label('AI에게 요청할 내용');field.fill('배경을 바꿔 주세요');assert panel.get_by_role('button',name='보내기',exact=True).is_disabled()
  panel.get_by_label('참고 이미지 첨부').set_input_files(dict(name='reference.png',mimeType='image/png',buffer=png));panel.get_by_alt_text('reference.png').wait_for()
  panel.get_by_label('외부 AI 전송에 동의합니다').check();panel.get_by_role('button',name='보내기',exact=True).click();panel.get_by_role('button',name='제안 반영',exact=True).wait_for();panel.get_by_role('button',name='제안 반영',exact=True).click();assert page.locator('.preset-preview-frame').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(34, 68, 102)'
  assert page.locator('.preset-preview-frame .preview-title').inner_text()=='합성 제안 제목'
  assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
  page.screenshot(path=str(a.out/f'{width}x{height}-preset-chat.png'),full_page=True)
  page.get_by_role('button',name='직접 조정',exact=True).click();page.locator('#preset-description').fill('수동 편집 유지');page.locator('#preset-description').scroll_into_view_if_needed();assert page.locator('#preset-description').input_value()=='수동 편집 유지'
  page.get_by_role('button',name='AI 대화로 돌아가기',exact=True).click();page.get_by_role('button',name='복사본 저장',exact=True).click();page.get_by_text('프리셋을 저장했습니다.',exact=True).wait_for()
  page.goto(base+'/studio');page.get_by_role('heading',name='영상 제작',exact=True).wait_for();panel=page.get_by_role('region',name='영상 제작 AI 대화');panel.get_by_role('button',name='대화 시작',exact=True).click()
  page.locator('#video-file').set_input_files(dict(name='synthetic.mp4',mimeType='video/mp4',buffer=b'synthetic server fixture only'))
  page.get_by_role('button',name='영상 만들기',exact=True).click();panel.get_by_role('progressbar',name='영상 제작 진행률').wait_for();panel.get_by_role('progressbar',name='영상 제작 진행률').scroll_into_view_if_needed();page.screenshot(path=str(a.out/f'{width}x{height}-studio-progress.png'),full_page=True);panel.get_by_role('link',name='MP4 다운로드',exact=True).wait_for();assert panel.locator('video[aria-label="완성된 세로 영상"]').count()==1
  panel.get_by_role('link',name='MP4 다운로드',exact=True).scroll_into_view_if_needed()
  if width>900:
   assert panel.locator('.chat-composer').bounding_box()['y']+panel.locator('.chat-composer').bounding_box()['height']<=height, 'desktop composer escaped viewport'
  page.screenshot(path=str(a.out/f'{width}x{height}-studio-job.png'),full_page=True)
  page.reload();panel=page.get_by_role('region',name='영상 제작 AI 대화');panel.get_by_role('link',name='MP4 다운로드',exact=True).wait_for();assert any(c['path'].endswith('/jobs') and c['method']=='POST' for c in calls)
  for path in ['/explore','/library','/projects','/settings']:
   page.goto(base+path);page.locator('main > section:not([hidden]) h1').wait_for();assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
  enabled[0]=False;page.goto(base+'/presets');page.get_by_role('region',name='프리셋 AI 대화').get_by_text('AI 연결을 사용할 수 없습니다.',exact=False).wait_for();assert page.get_by_role('button',name='보내기',exact=True).is_disabled();page.get_by_role('button',name='직접 조정',exact=True).click();assert page.locator('#editor-preset-name').is_visible()
  rows.append(dict(viewport=[width,height],passed=True,requests=len(calls),message_posts=sum(c['path'].endswith('/messages') for c in calls)));context.close()
 browser.close()
server.shutdown();assert not errors,errors
(a.out/'report.json').write_text(json.dumps(dict(kind='synthetic compiled UI fixture, NOT live AI/render evidence',rows=rows,pageerrors=errors),ensure_ascii=False,indent=2));print(json.dumps(dict(passed=len(rows),pageerrors=errors)))
