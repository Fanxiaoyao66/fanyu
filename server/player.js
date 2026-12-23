'use strict'
window.fanyuPlayer=function({$,esc,art,byid,remote,toWatch,leaveWatch,onResolve,access,linked,toast,resync}){
 const paths={
  play:'M7 4l13 8-13 8Z',pause:'M8 5v14M16 5v14',next:'M5 5l10 7-10 7ZM19 5v14',prev:'M19 5L9 12l10 7ZM5 5v14',
  volume:'M3 9h4l5-5v16l-5-5H3ZM16 8q4 4 0 8M19 5q7 7 0 14',mute:'M3 9h4l5-5v16l-5-5H3ZM16 10l5 5m0-5-5 5',
  full:'M3 9V4h6M15 4h6v5M3 15v5h6M15 20h6v-5',pip:'M3 4h18v16H3ZM12 11h6v6h-6Z',
  external:'M10 5H4v15h15v-6M14 4h6v6m0-6L10 14',exit:'M6 6l12 12M6 18 18 6',
  list:'M3 5h18M3 12h9M3 19h9M16 10l6 4-6 4Z',clock:'M12 3a9 9 0 1 0 .01 0M12 7v5l3 2',
  left:'M15 5l-7 7 7 7',right:'M9 5l7 7-7 7',sub:'M2 5h20v14H2zM6 11h2M12 11h6M6 15h7M16 15h2',
  mark:'M4 13l5 5L20 6',settings:'M4 7h7m4 0h5M4 17h3m4 0h9M11 4v6m-4 4v6',
  retry:'M3 11a9 9 0 1 1 2 7M3 5v6h6'
 }
 const svg=k=>'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[k]+'"'+(k==='play'?' fill="currentColor"':'')+'/></svg>'
 const btn=(id,label,k,extra='')=>'<button type="button" id="vp'+id+'" aria-label="'+label+'" title="'+label+'" '+extra+'>'+svg(k)+'</button>'
 const fmt=t=>{if(!Number.isFinite(t)||t<0)t=0;return (t>=3600?Math.floor(t/3600)+':':'')+String(Math.floor(t/60)%60).padStart(2,'0')+':'+String(Math.floor(t%60)).padStart(2,'0')}
 const get=(key,fallback='')=>{try{return localStorage.getItem('fy.watch.'+key)??fallback}catch{return fallback}}
 const save=(key,v)=>{try{localStorage.setItem('fy.watch.'+key,v)}catch{}}
 const sel=id=>$('vp'+id)
 const deck=document.createElement('main'),home=document.createElement('section'),jump=document.createElement('dialog')
 deck.id='watchDeck';deck.hidden=true;deck.setAttribute('aria-label','番屿播放器')
 jump.id='jfOpen';jump.setAttribute('aria-label','使用 Jellyfin 打开')
 home.id='keepWatching';home.hidden=true;$('library').before(home)
 document.body.append(deck,jump)
 home.innerHTML='<div class="kwLine"><h2>继续观看</h2><small>Jellyfin</small><div>'+btn('Left','向左浏览','left')+btn('Right','向右浏览','right')+'</div></div><div id="kwStrip"></div>'
 for(const [b,n] of [['Left',-1],['Right',1]])sel(b).onclick=()=>$('kwStrip').scrollBy({left:n*Math.max(235,$('kwStrip').clientWidth*.78),behavior:'smooth'})
 let seq=0,opts=null,meta=null,hls=null,ass=null,caption=null,stream=null,changing=false,active=false,reportSeq=0,lastReport=0,pending=null,swap=0,autoTimer,hideTimer,noteTimer,stallTimer,homeStamp='',busyHome=false,homeData=[],lastRead=0,finish=false,lastGood=0,failCount=0,captionReq=null,activeTrack=false
 async function call(action,data={},exiting=false){
  const k=access()
  if(!k)throw Error('请先连接个人片库')
  const headers={'Content-Type':'application/json'}
  if(!remote)headers['X-Shelf-Key']=k
  const r=await fetch('/api/player',{method:'POST',headers,cache:'no-store',body:JSON.stringify({action,...data}),keepalive:exiting,signal:AbortSignal.timeout(24000)})
  if(action==='libraryImage'&&r.ok)return r.blob()
  if(r.status===401)throw Error('登录已过期，请刷新后重新登录')
  const d=await r.json().catch(()=>({}))
  if(!r.ok)throw Error(d.error||'播放服务暂时不可用')
  return d
 }
 const libraryLoads={}
 function loadJS(file,check){
  if(window[check])return Promise.resolve()
  if(libraryLoads[file])return libraryLoads[file]
  return libraryLoads[file]=new Promise((resolve,reject)=>{
   const el=document.createElement('script')
   el.src=file
   el.onload=()=>window[check]?resolve():reject(Error('播放器组件不可用'))
   el.onerror=()=>{delete libraryLoads[file];reject(Error('播放器组件加载失败'))}
   document.head.append(el)
  })
 }
 function homeVisible(){
  home.hidden=!linked()||$('hero').hidden||!homeData.length
 }
 function drawRecent(){
  $('kwStrip').innerHTML=homeData.map(r=>{
   const w=byid.get(+r.k),poster=w?.poster&&!(w.mask??w.lvl>=2)&&/^[a-f0-9]{24}$/.test(w.poster)?'<img alt="" loading="lazy" src="'+esc(art(w.poster))+'">':''
   const ep=r.ep?((!w&&r.sn?'S'+r.sn+' · ':'')+'第 '+r.ep+' 集'):'电影'
   return '<button class="kwCard" data-view="'+esc(r.k)+'" data-ve="'+r.ep+'" data-vs="'+r.sn+'"><span class="kwPoster">'+poster+svg('play')+'</span><span class="kwCopy"><strong>'+esc(w?.n||r.title)+'</strong><small>'+ep+' · '+(r.pos?fmt(r.pos):'接着看')+'</small><span class="kwTrack"><i style="width:'+Math.min(100,r.pos*100/Math.max(1,r.duration))+'%"></i></span></span></button>'
  }).join('')
  homeVisible()
 }
 async function refresh(force=false){
  if(!linked()){homeData=[];homeStamp='';lastRead=0;drawRecent();return}
  homeVisible()
  if(busyHome||!force&&Date.now()-lastRead<25000||document.hidden)return
  busyHome=true;lastRead=Date.now()
  try{
   const row=await call('recent')
   if(!linked())return
   const stamp=JSON.stringify(row.recent)
   if(homeStamp!==stamp){homeStamp=stamp;homeData=row.recent;drawRecent()}
  }catch{}finally{busyHome=false}
 }
 new MutationObserver(homeVisible).observe($('hero'),{attributes:true,attributeFilter:['hidden']})
 const afterWatch=()=>{
  if(!linked())return
  resync(true)
  for(const ms of [2600,7800])setTimeout(()=>{if(!linked()||!deck.hidden)return;resync(false);refresh(true)},ms)
 }
 function startButton(k,l,compact=false){
  if(!l||!(l.movie||l.episodes?.length||l.seasons))return ''
  const where=l.episodes?.filter(p=>p[3]>0).sort((a,b)=>b[0]-a[0])[0]
  const label=compact?'播放':l.done?'重新播放':where||l.start?'继续观看':'立即播放'
  return '<button type="button" class="'+(compact?'textbtn':'nasBtn')+' watchStart" data-view="'+esc(k)+'">'+svg('play')+label+'</button>'+(compact?'':'<button type="button" class="textbtn jfLink" data-jfopen="'+esc(k)+'">'+svg('external')+'使用 Jellyfin 打开</button>')
 }
 function jfOpen(link){
  if(!/^web\/#\/details\?id=[a-f0-9]{32}(?:&serverId=[a-f0-9]{32})?$/i.test(link))return
  const lan='http://'+location.hostname+':8096/'
  const base=get(remote?'remote':'lan',remote?'':lan)
  const safe=raw=>{const u=new URL(raw);if(!['http:','https:'].includes(u.protocol)||u.username||u.password||u.search||u.hash)throw Error();u.pathname=u.pathname.replace(/\/web\/?$/,'/').replace(/\/?$/,'/');return u.href}
  const draw=()=>{
   let url=''
   try{url=safe(sel('Origin').value.trim())+link}catch{}
   sel('External').hidden=!url
   sel('External').href=url
  }
  jump.innerHTML='<div class="jfHead"><h3>使用 Jellyfin 打开</h3>'+btn('ExitJF','关闭','exit')+'</div><p>将打开对应分集或电影。请使用同一个 Jellyfin 账号登录。</p><label>Jellyfin 网页地址<input id="vpOrigin" type="url" placeholder="https://…" autocomplete="off"></label><small>仅保存在此浏览器。外网可填自己的 HTTPS 地址，内网可用 NAS 地址。</small><div class="jfBtns"><button id="vpLocal" class="markBtn">使用本站主机名</button><a id="vpExternal" class="nasBtn" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">前往 Jellyfin '+svg('external')+'</a></div>'
  sel('Origin').value=base;sel('Origin').oninput=draw;draw()
  sel('Local').onclick=()=>{sel('Origin').value=lan;draw()}
  sel('ExitJF').onclick=()=>jump.close()
  sel('External').onclick=()=>{save(remote?'remote':'lan',safe(sel('Origin').value.trim()));jump.close()}
  if(!jump.open)jump.showModal()
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('[data-view],[data-jfopen]')
  if(!b)return
  const d=b.dataset
  if(d.jfopen)call('link',{k:d.jfopen}).then(r=>jfOpen(r.link)).catch(err=>toast(err.message))
  else toWatch(d.view,+(d.ve??-1),+(d.vs??-1))
 })
 deck.innerHTML=`<header class="vpHead"><button type="button" id="vpExit" aria-label="返回上一页" title="返回上一页">`+svg('left')+`<span>返回</span></button><div class="vpBrand"><img src="mark.svg" alt="">番屿</div><div class="vpWork"><h2 id="vpTitle"></h2><p id="vpEpisode"></p></div>
 <button type="button" id="vpFold" aria-controls="vpSide" hidden>`+svg('list')+`<span>收起选集</span></button><button id="vpJf" title="使用 Jellyfin 打开" aria-label="使用 Jellyfin 打开">`+svg('external')+`<span>使用 Jellyfin 打开</span></button></header>
 <div class="vpLayout"><div class="vpLeft"><div class="vpBox" id="vpBox">
 <video id="vpVideo" playsinline preload="metadata" disableRemotePlayback></video><div id="vpASS"></div>
 <div class="vpShade"></div><div id="vpNote" role="status" hidden></div>
 <div id="vpBusy"><i></i><span>正在连接 Jellyfin…</span></div>
 <div id="vpFail" hidden><strong></strong><div><button id="vpRetry">`+svg('retry')+`重试</button><button id="vpCompatible">兼容播放</button><button id="vpJump">Jellyfin</button></div></div>
 <button id="vpCenter" aria-label="播放" hidden>`+svg('play')+`</button>
 <button id="vpSkip" hidden></button>
 <div id="vpBar"><div class="vpTimeLine"><span id="vpNow">00:00</span><input id="vpSeek" type="range" min="0" max="100" value="0" step=".05" aria-label="播放进度"><span id="vpTotal">00:00</span></div>
 <div class="vpTools">`+btn('Prev','上一集','prev')+btn('Play','播放或暂停（空格）','play')+btn('Next','下一集','next')+btn('Mute','静音（M）','volume')+`<input type="range" min="0" max="1" step=".02" id="vpVolume" aria-label="音量"><div class="vpGrow"></div>
 <select id="vpRate" aria-label="倍速">`+[.5,.75,1,1.25,1.5,1.75,2,2.5,3].map(r=>'<option value="'+r+'">'+r+'×</option>').join('')+`</select>
 <select id="vpQuality" aria-label="画质"><option value="auto">自动</option><option value="original">原画优先</option><option value="1080">1080p</option><option value="720">720p</option><option value="480">480p</option><option value="safe">兼容模式</option></select>`+btn('Subs','音轨与字幕','sub').replace('</button>','<span id="vpSubBadge">字幕</span></button>')+btn('Pip','画中画（P）','pip')+btn('Full','全屏（F）','full')+`</div></div>
 <div id="vpTracks" hidden><button id="vpCloseTracks" type="button" aria-label="关闭音轨与字幕">关闭</button><strong>音轨与字幕</strong><label>音轨<select id="vpAudio"></select></label><label>字幕<select id="vpSub"></select></label>
 <div class="vpSubLine"><span id="vpCaptionState" role="status"></span><button id="vpRetrySub" hidden>重试字幕</button></div><label id="vpBurnRow"><input type="checkbox" id="vpBurn"> 使用 Jellyfin 烧录字幕</label><small>复杂特效或字体异常时可开启，将使用转码。</small></div>
 </div><div class="vpFoot"><span class="vpLive" id="vpMode">Jellyfin</span><span id="vpStatus" aria-live="polite"></span><button id="vpWatched"></button><label id="vpAutoRow"><input type="checkbox" id="vpAuto"> 自动连播</label></div></div>
 <aside id="vpSide"><div class="vpListTitle">`+svg('list')+`选集 <span id="vpCount"></span></div><div id="vpList"></div></aside></div>`
 const video=sel('Video'),box=sel('Box')
 sel('Quality').insertAdjacentHTML('beforeend','<option disabled value="economy">节流 480p</option>')
 let desiredPlay=true
 const net=fanyuNetwork({$,call,get,save,linked,box,sel,
  canChange:()=>!!meta&&!finish&&!deck.hidden,
  change:()=>{
   const pos=changing?lastGood:video.currentTime||lastGood
   const auto=changing?desiredPlay:!video.paused
   failCount=0
   note(net.headline()+(net.economy()?' · 热点节流':'')+' · 保留进度')
   prepare(pos,auto)
  }})
 const status=t=>{sel('Status').textContent=t}
 function note(t){clearTimeout(noteTimer);sel('Note').textContent=t;sel('Note').hidden=false;noteTimer=setTimeout(()=>sel('Note').hidden=true,2700)}
 function busy(on,msg='正在缓冲…'){sel('Busy').hidden=!on;sel('Busy').lastElementChild.textContent=msg;if(on)sel('Center').hidden=true}
 function fail(t){clearTimeout(stallTimer);busy(false);sel('Fail').hidden=false;sel('Fail').firstElementChild.textContent=t;sel('Center').hidden=true;box.classList.remove('vpRest')}
 function moveControls(){
  box.classList.remove('vpRest');clearTimeout(hideTimer)
  hideTimer=setTimeout(()=>{if(!video.paused&&sel('Tracks').hidden&&sel('Fail').hidden&&!sel('Bar').matches(':hover'))box.classList.add('vpRest')},2900)
 }
 function paintMeta(){
  const r=meta
  sel('Title').textContent=byid.get(+r.k)?.n||r.title
  sel('Episode').textContent=[r.movie?'电影':(r.sn?'S'+String(r.sn).padStart(2,'0')+' · ':'')+'第 '+r.ep+' 集',r.movie?'':r.episode,fmt(r.duration)].filter(Boolean).join('  ·  ')
  sel('Total').textContent=fmt(r.duration)
  sel('Count').textContent=r.parts.length+' 集已入库'
  sel('Side').hidden=sel('AutoRow').hidden=sel('Next').hidden=sel('Prev').hidden=r.movie
  deck.classList.toggle('vpMovie',r.movie);arrangeSide(r.movie);onResolve(r)
  sel('List').innerHTML=r.parts.map((p,i)=>{
   const label=p.done?'已看':p.pos?fmt(p.pos):''
   const playing=p.ep===r.ep&&p.sn===r.sn
   return '<button type="button" data-vp-pick="'+i+'" aria-current="'+playing+'"><b>'+(playing?svg('play'):String(p.ep).padStart(2,'0'))+'</b><span>'+(p.sn!==r.sn?'S'+p.sn+' · ':'')+esc(p.title||'第 '+p.ep+' 集')+'</span><small>'+esc(label)+'</small></button>'
  }).join('')
  requestAnimationFrame(()=>{const el=sel('List').querySelector('[aria-current=true]');if(el)sel('List').scrollTop=Math.max(0,el.offsetTop-Math.floor(sel('List').clientHeight/2)+el.offsetHeight/2)})
  sel('Next').disabled=!neighbor(1);sel('Prev').disabled=!neighbor(-1)
  sel('Watched').textContent=r.parts.find(p=>p.same)?.done?'标为未看':'标为已看'
  sel('Watched').disabled=false;sel('Jf').disabled=false;sel('Jump').hidden=false;sel('Compatible').hidden=false
  const opt=t=>'<option value="'+t.index+'">'+esc(t.name||t.codec)+'</option>'
  sel('Audio').innerHTML=r.audio.map(opt).join('')||'<option value="-1">无音轨</option>'
  sel('Audio').value=r.defaultAudio??r.audio[0]?.index??-1
  if(sel('Audio').selectedIndex<0)sel('Audio').selectedIndex=0
  sel('Sub').innerHTML='<option value="-1">关闭字幕</option>'+r.subs.map(opt).join('')
  sel('Sub').value=defaultSub(r)
  sel('Sub').disabled=!r.subs.length
  if(!r.subs.length)sel('Sub').options[0].textContent='无独立字幕'
  subStatus('正在准备字幕…','loading','字幕')
  const priorAudio=r.audio.find(t=>t.name===get('audio.'+r.k))
  if(priorAudio)sel('Audio').value=priorAudio.index
  sel('Burn').checked=get('burn.'+r.k)==='1'
  sel('Quality').value=get('quality','auto')
  if(!sel('Quality').value)sel('Quality').value='auto'
  sel('Auto').checked=get('auto','1')==='1'
  net.qualityUI()
  sel('Rate').value=get('rate','1');if(!sel('Rate').value)sel('Rate').value='1'
  sel('Pip').hidden=!(document.pictureInPictureEnabled&&video.requestPictureInPicture)
  sel('Jf').onclick=sel('Jump').onclick=async()=>{video.pause();if(document.fullscreenElement)await document.exitFullscreen().catch(()=>{});jfOpen(r.link)}
 }
 function neighbor(dir){
  if(!meta)return null
  const i=meta.parts.findIndex(p=>p.ep===meta.ep&&p.sn===meta.sn)
  for(let n=i+dir;n>=0&&n<meta.parts.length;n+=dir)if(!meta.parts[n].same)return meta.parts[n]
  return null
 }

 function report(kind,force=false){
  if(!meta||!stream||!active||finish||changing&&!force)return Promise.resolve(false)
  const ref=meta.sid,mark=++reportSeq
  const pos=kind==='ended'?video.duration||meta.duration:(video.currentTime||lastGood||0)
  if(!Number.isFinite(pos))return Promise.resolve(false)
  const final=['stop','ended'].includes(kind)
  const message={sid:ref,ps:stream.ps,event:kind,seq:mark,pos,paused:video.paused,rate:video.playbackRate,textSub:stream.sub}
  lastReport=Date.now()
  if(final){finish=true;active=false}
  const send=()=>call('event',message,final||kind==='pause')
  const resp=send().catch(async e=>{if(final&&document.visibilityState==='visible'){await new Promise(done=>setTimeout(done,380));return send()}throw e})
  return resp.then(data=>{
   net.meter(ref,data.bytes)
   if(meta?.sid===ref&&reportSeq===mark)status(kind==='ended'?'已看完 · 已同步':'已同步 '+fmt(pos))
   return true
  }).catch(()=>{if(meta?.sid===ref)status('同步失败，请检查连接');return false})
 }
 function clearVideo(){
  clearTimeout(stallTimer);clearTimeout(autoTimer)
  activeTrack=false;video.onloadedmetadata=video.onerror=video.oncanplay=null
  if(hls){hls.destroy();hls=null}
  clearCaption()
  video.pause();video.removeAttribute('src');video.load()
 }
 async function stop(){
  ++swap;changing=true
  const prior=meta?.sid
  net.stop()
  const saved=active&&!finish?report('stop',true):meta&&!finish?call('close',{sid:prior},true).then(d=>{net.meter(prior,d.bytes);return true}).catch(()=>false):Promise.resolve(true)
  active=false;clearVideo()
  meta=stream=null;sel('Skip').hidden=true;sel('Tracks').hidden=true
  sel('Jf').disabled=true;sel('Watched').disabled=true;sel('Jump').hidden=true;sel('Compatible').hidden=true
  return saved
 }
 async function open(k,ep=-1,sn=-1){
  if(!linked()){toast('请先连接个人片库');return}
  const id=++seq,was=!!meta
  const done=stop();clearTimeout(noteTimer);sel('Note').hidden=true
  opts={k,ep,sn}
  if(deck.hidden)loading(k)
  sel('Retry').onclick=()=>open(opts.k,opts.ep,opts.sn)
  moveControls();sel('Fail').hidden=true
  sel('Title').textContent=byid.get(+k)?.n||'番屿'
  sel('Episode').textContent='';sel('List').replaceChildren();sel('Count').textContent=''
  sel('Mode').textContent='Jellyfin';sel('Now').textContent=sel('Total').textContent='00:00'
  sel('Seek').value=0;sel('Seek').style.setProperty('--at','0%')
  status('');busy(true,'正在连接 Jellyfin…')
  try{
   if(was&&!(await done))note('上一集进度未能确认，请检查网络')
   if(id!==seq)return
   const r=await call('info',opts)
   if(id!==seq||deck.hidden){call('close',{sid:r.sid}).catch(()=>{});return}
   meta=r;stream=null;reportSeq=lastReport=failCount=0;active=finish=false;lastGood=r.pos
   paintMeta()
   busy(true,'正在检测播放线路…')
   await net.start(r.sid)
   if(id!==seq||deck.hidden)return
   await prepare(r.pos,true)
  }catch(e){if(id===seq)fail(e.message)}
 }
 function supportsHEVC(){
  try{
   const mime='video/mp4; codecs="'+(meta?.depth===10?'hvc1.2.4.L153.B0':'hvc1.1.6.L120.B0')+'"'
   return !!(video.canPlayType(mime)||window.MediaSource?.isTypeSupported(mime))
  }catch{return false}
 }
 // Prefer a simplified dialogue track inside the video when Jellyfin also
 // advertises the same translation from a sidecar subtitle container.
 const subType=t=>{
  if(!t)return ''
  const s=[t.name,t.title,t.lang].join(' ')
  if(/弹幕|彈幕|danmu|danmaku/i.test(s))return 'danmu'
  if(/简体|簡體|简中|簡中|简日|簡日|日简|日簡|简繁|(?:^|[^a-z])(?:chs|sc|gb(?:2312)?|hans|zh[-_. ]?cn|zhs)(?![a-z])/i.test(s))return 'chs'
  if(/繁体|繁體|繁中|繁日|日繁|(?:^|[^a-z])(?:cht|tc|big5|hant|zh[-_. ]?(?:tw|hk)|zht)(?![a-z])/i.test(s))return 'cht'
  if(/中文|中字|双语|雙語|汉语|漢語|中日|日中|chinese|\b(?:zh|chi|zho)\b/i.test(s))return 'zh'
  return (t.lang||'und').toLowerCase()
 }
 const isZh=c=>['chs','zh','cht'].includes(c)
 const external=t=>t.external??/外部|外挂|外掛|external/i.test(t.name)
 const scoreSub=(t,r)=>{
  const kind=subType(t)
  const base={chs:500,zh:400,cht:300}[kind]??(t.default||t.index===r.defaultSub?160:100)
  return base+(external(t)?0:32)+(t.text?15:0)+(t.default?4:0)+(t.index===r.defaultSub?3:0)
    -(t.forced||/\b(?:signs?|forced|songs?|commentary)\b|仅特效|仅歌词|强制字幕/i.test(t.name)?240:0)
 }
 function sortedSubs(r){
  return r.subs.filter(t=>subType(t)!=='danmu').sort((a,b)=>scoreSub(b,r)-scoreSub(a,r))
 }
 function defaultSub(r){
  const pref=get('sub.'+r.k)
  if(pref==='off')return -1
  const sorted=sortedSubs(r)
  const chosen=r.subs.find(t=>t.name===pref)
  const preferred=sorted.find(t=>isZh(subType(t)))||sorted.find(t=>t.default||t.index===r.defaultSub)|| (sorted.length===1&&subType(sorted[0])==='und'?sorted[0]:null)
  return chosen?.index??preferred?.index??-1
 }
 let textEpoch=0
 function subLabel(t){
  return ({chs:'简中',zh:'中文',cht:'繁中',danmu:'弹幕'})[subType(t)]||'字幕'
 }
 function subStatus(msg,state='on',label='字幕'){
  sel('CaptionState').textContent=msg;sel('CaptionState').dataset.state=state
  sel('SubBadge').textContent=label
  sel('Subs').dataset.state=state
  sel('Subs').title='音轨与字幕 · '+msg
  sel('RetrySub').hidden=state!=='error'
 }
 function clearCaption(){
  ++textEpoch;captionReq?.abort();captionReq=null
  if(ass){try{ass.destroy()}catch{}ass=null}
  if(caption){caption.track.mode='disabled';caption.remove();caption=null}
  sel('ASS').replaceChildren()
 }
 function vttTrack(url,t,signal){
  return new Promise((ok,bad)=>{
   const node=document.createElement('track')
   node.kind='subtitles';node.label=t.name;node.srclang=isZh(subType(t))?'zh':t.lang||'und'
   const tm=setTimeout(()=>settle(false),12000)
   const cancel=()=>settle(false)
   function settle(good){
    clearTimeout(tm);node.onload=node.onerror=null;signal.removeEventListener('abort',cancel)
    if(!good){node.track.mode='disabled';node.remove();bad(Error('未读取到字幕'));return}
    caption=node;node.track.mode='showing';ok()
   }
   node.onload=()=>settle(!signal.aborted&&node.track.cues?.length>0)
   node.onerror=cancel
   signal.addEventListener('abort',cancel,{once:true})
   node.src=url;video.append(node);node.track.mode='hidden'
  })
 }
 async function assTrack(url,signal){
  const controller=new AbortController(),cancel=()=>controller.abort()
  const tm=setTimeout(cancel,11000)
  signal.addEventListener('abort',cancel,{once:true})
  try{
   const [body]=await Promise.all([fetch(url,{signal:controller.signal,cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.text()}),loadJS('ass.min.js','ASS')])
   if(signal.aborted||controller.signal.aborted||!/\[Events\]/i.test(body)||!/^Dialogue:\s*[^,]*,[\d:.]+,[\d:.]+,/mi.test(body))throw Error()
   ass=new window.ASS(body,video,{container:sel('ASS'),resampling:'video_width'})
  }finally{clearTimeout(tm);signal.removeEventListener('abort',cancel)}
 }
 async function subtitle(st,n){
  if(n!==swap||!meta||!st)return
  clearCaption()
  const turn=textEpoch
  const selected=meta.subs.find(t=>t.index===+sel('Sub').value)
  sel('BurnRow').hidden=!selected?.text
  if(!selected){subStatus(meta.subs.length?'字幕已关闭':'没有独立字幕轨，字幕可能已压在画面中','off',meta.subs.length?'关':'无轨');return}
  if(st.burn){subStatus('Jellyfin 正在烧录字幕','on',subLabel(selected));return}
  const matching=sortedSubs(meta).filter(t=>t.index!==selected.index&&t.text&&subType(t)!=='danmu'&&
   (isZh(subType(t))&&isZh(subType(selected))||subType(t)===subType(selected)&&!['danmu','und'].includes(subType(t))))
  const candidates=[selected,...matching.slice(0,4)]
  const tries=[]
  for(const t of candidates){
   const urls=st.captions?.[t.index]||(t===selected&&st.subUrl?{[st.fmt]:st.subUrl}:{})
   for(const fmt of ['ass','vtt'])if(urls[fmt])tries.push({t,fmt,url:urls[fmt]})
  }
  // Try equivalent ASS streams before sacrificing the typesetting. Use
  // a different Chinese translation only if the same script is unavailable.
  const rank=({t,fmt})=>(subType(t)===subType(selected)?0:10)+(t===selected?0:1)+(fmt==='vtt'&&['ass','ssa'].includes(selected.codec)?2:0)
  tries.sort((a,b)=>rank(a)-rank(b))
  const req=captionReq=new AbortController()
  const stale=()=>req.signal.aborted||turn!==textEpoch||n!==swap
  subStatus('正在加载字幕…','loading','加载')
  for(const {t,fmt,url} of tries){
   if(stale())return
   try{
    if(fmt==='ass')await assTrack(url,req.signal)
    else await vttTrack(url,t,req.signal)
    if(stale())return
    const changed=t!==selected||fmt==='vtt'&&['ass','ssa'].includes(selected.codec)
    sel('Sub').value=t.index;st.sub=t.index
    const title=(changed?'已自动切换 · ':'')+subLabel(t)+' · '+(external(t)?'外挂':'内嵌')+' · '+(fmt==='ass'?'ASS':'WebVTT')
    subStatus(title,'on',subLabel(t))
    if(changed)note(title)
    return
   }catch{
    if(stale())return
    sel('ASS').replaceChildren()
   }
  }
  if(!stale()){
   subStatus('字幕加载失败，可重试或开启烧录','error','重试')
   note('字幕暂未加载，请在字幕菜单重试或开启烧录')
  }
 }
 sel('RetrySub').onclick=()=>subtitle(stream,swap)


 function recover(n,reason){
  if(n!==swap||deck.hidden||!meta||finish)return
  clearTimeout(stallTimer)
  if(net.economy()){changing=true;clearVideo();fail(reason||'节流播放失败，可关闭节流后重试');return}
  if(!failCount&&sel('Quality').value!=='safe'){
   failCount++;sel('Quality').value='safe'
   note('当前设备无法直接播放，正在切换兼容模式')
   prepare(video.currentTime||lastGood,true);return
  }
  changing=true;clearVideo();fail(reason||'暂时无法播放，请检查连接或改用 Jellyfin')
 }
 async function prepare(pos=0,auto=true){
  if(!meta||finish)return
  const n=++swap,id=meta.sid
  desiredPlay=auto
  changing=true;lastGood=pos;clearVideo()
  sel('Skip').hidden=sel('Fail').hidden=true
  busy(true,'正在准备播放…');moveControls()
  const quality=net.value(sel('Quality').value),sub=+sel('Sub').value
  const t=meta.subs.find(t=>t.index===sub)
  sel('BurnRow').hidden=!t?.text
  try{
   const st=await call('stream',{sid:id,quality,hevc:supportsHEVC(),audio:+sel('Audio').value,sub,burn:sel('Burn').checked})
   if(n!==swap)return
   stream=st
   const native=!!video.canPlayType('application/vnd.apple.mpegurl')&&(!window.MediaSource||/iPad|iPhone|iPod/.test(navigator.userAgent))
   const mode={DirectPlay:'原画直放',DirectStream:'转封装',Transcode:'转码播放'}[st.mode]
   sel('Mode').textContent=(quality==='economy'?'节流 480p':mode)+(st.burn?' · 字幕烧录':'')
   if(st.mode!=='DirectPlay'&&!native)await loadJS('hls.min.js','Hls')
   if(n!==swap)return
   let attached=false
   const begin=async()=>{
    if(n!==swap||attached)return
    attached=true
    if(pos>0&&Number.isFinite(video.duration)&&pos<video.duration-1){
     video.currentTime=pos
     if(!active)note('已续播至 '+fmt(pos))
    }
    video.playbackRate=+sel('Rate').value
    if(!auto){clearTimeout(stallTimer)}
    changing=false
    subtitle(st,n);updateTime()
    if(auto){
     try{await video.play()}
     catch(e){
      if(n!==swap)return
      if(e.name==='NotAllowedError'||e.name==='AbortError'){busy(false);sel('Center').hidden=false;status('点击播放')}
      else recover(n)
     }
    }else{busy(false);sel('Center').hidden=false}
   }
   video.onloadedmetadata=begin
   video.onerror=()=>recover(n)
   stallTimer=setTimeout(()=>recover(n,'读取超时，请检查网络'),33000)
   if(st.mode==='DirectPlay'||native){video.src=st.url;video.load()}
   else if(window.Hls.isSupported()){
    hls=new window.Hls({enableWorker:false,backBufferLength:net.economy()?8:35,maxBufferLength:net.economy()?5:18,maxMaxBufferLength:net.economy()?9:36,maxBufferSize:net.economy()?1200000:18000000,startPosition:pos||0,capLevelToPlayerSize:true,enableWebVTT:false})
    let recovered=false
    hls.on(window.Hls.Events.ERROR,(_,d)=>{
     if(!d.fatal||n!==swap)return
     if(!recovered&&d.type===window.Hls.ErrorTypes.MEDIA_ERROR){recovered=true;hls.recoverMediaError();return}
     recover(n)
    })
    hls.attachMedia(video)
    hls.loadSource(st.url)
   }else if(video.canPlayType('application/vnd.apple.mpegurl')){video.src=st.url;video.load()}
   else fail('浏览器不支持此格式，请使用 Jellyfin 打开')
  }catch(e){if(n===swap)fail(e.message)}
 }
 function go(p){if(p&&meta)open(meta.k,p.ep,p.sn)}
 function updateTime(){
  if(!meta)return
  const len=Number.isFinite(video.duration)&&video.duration>0?video.duration:meta.duration
  const t=video.currentTime||0
  if(!changing&&video.readyState>0&&(!video.seeking||t>0))lastGood=t
  if(!activeTrack){
   sel('Seek').max=len||1;sel('Seek').value=t
   sel('Seek').style.setProperty('--at',(100*t/(len||1))+'%')
   sel('Now').textContent=fmt(t)
  }
  sel('Total').textContent=fmt(len)
  const skip=meta.segments.find(q=>t>=q.start&&t<q.end-.3)
  sel('Skip').hidden=!skip
  if(skip){
   sel('Skip').textContent='跳过'+({Intro:'片头',Outro:'片尾',Recap:'回顾',Preview:'预告'}[skip.type]||'片段')+' ›'
   sel('Skip').onclick=()=>{video.currentTime=Math.min(skip.end,len)}
  }
 }
 function toggle(){
  if(finish&&meta){open(meta.k,meta.ep,meta.sn);return}
  if(!stream||changing)return
  if(video.paused)video.play().catch(()=>{sel('Center').hidden=false})
  else video.pause()
 }
 video.onplaying=()=>{
  if(changing||!stream||finish)return
  clearTimeout(stallTimer);busy(false)
  sel('Center').hidden=true;sel('Play').innerHTML=svg('pause')
  const was=active;active=true
  report(was?'progress':'start')
  moveControls()
 }
 video.onpause=()=>{
  sel('Play').innerHTML=svg('play')
  if(!stream||changing||video.ended||finish)return
  busy(false);clearTimeout(stallTimer);sel('Center').hidden=false
  moveControls();report('pause')
 }
 video.onwaiting=()=>{if(!changing&&!video.paused&&!finish){busy(true);clearTimeout(stallTimer);const n=swap;stallTimer=setTimeout(()=>recover(n),34000)}}
 video.oncanplaythrough=()=>{if(!changing&&!video.paused){busy(false);clearTimeout(stallTimer)}}
 video.onended=async()=>{
  if(changing||!meta||finish)return
  const id=seq
  moveControls();busy(false);sel('Center').hidden=false;sel('Play').innerHTML=svg('play')
  const ok=await report('ended')
  if(id!==seq||!meta)return
  net.stop()
  if(ok){sel('Watched').textContent='标为未看';afterWatch()}
  const next=neighbor(1)
  if(next&&sel('Auto').checked&&!net.economy()){
   note('即将播放第 '+next.ep+' 集')
   autoTimer=setTimeout(()=>{if(id===seq&&sel('Auto').checked)go(next)},2400)
  }else status(ok?'已看完 · 已同步':'同步失败，请检查连接')
 }
 video.ontimeupdate=()=>{updateTime();if(!video.paused&&!video.ended&&Date.now()-lastReport>=10000)report('progress')}
 video.onseeked=()=>{if(!changing&&!finish){updateTime();if(!video.ended)report(video.paused?'pause':'progress')}}
 video.onclick=()=>{if(box.classList.contains('vpRest')&&matchMedia('(pointer:coarse)').matches)moveControls();else toggle()}
 video.ondblclick=()=>full()
 const seek=sel('Seek')
 seek.oninput=()=>{activeTrack=true;sel('Now').textContent=fmt(+seek.value);seek.style.setProperty('--at',100*seek.value/seek.max+'%')}
 seek.onchange=()=>{activeTrack=false;if(meta&&!changing)video.currentTime=+seek.value}
 seek.onblur=()=>activeTrack=false
 const volume=sel('Volume')
 video.onvolumechange=()=>{volume.value=video.muted?0:video.volume;volume.style.setProperty('--at',volume.value*100+'%');sel('Mute').innerHTML=svg(video.muted||!video.volume?'mute':'volume');save('volume',video.volume)}
 video.volume=Math.min(1,Math.max(0,Number(get('volume','0.88'))||0));volume.value=video.volume
 volume.oninput=()=>{video.muted=false;video.volume=+volume.value}
 sel('Mute').onclick=()=>{video.muted=!video.muted;if(!video.muted&&!video.volume)video.volume=.6}
 sel('Rate').onchange=()=>{video.playbackRate=+sel('Rate').value;save('rate',video.playbackRate);note(video.playbackRate+'×')}
 sel('Auto').onchange=()=>{save('auto',+sel('Auto').checked);if(!sel('Auto').checked)clearTimeout(autoTimer)}
 for(const field of ['Audio','Sub','Quality','Burn'])sel(field).onchange=()=>{
  if(!meta||finish)return
  const el=sel(field)
  if(field==='Quality')save('quality',el.value)
  else if(field==='Burn')save('burn.'+meta.k,+el.checked)
  else save(field.toLowerCase()+'.'+meta.k,el.value==='-1'?'off':el.selectedOptions[0].textContent)
  if(field==='Sub'&&stream?.captions&&!stream.burn&&!changing&&!sel('Burn').checked){
   const idx=+el.value
   if(idx===-1||stream.captions[idx]){
    stream.sub=idx
    subtitle(stream,swap)
    return
   }
  }
  failCount=0;prepare(video.currentTime||lastGood,!video.paused)
 }
 sel('Subs').onclick=()=>{sel('Tracks').hidden=!sel('Tracks').hidden;moveControls()}
 box.addEventListener('click',e=>{if(!e.target.closest('#vpTracks,#vpSubs'))sel('Tracks').hidden=true})
 function full(){
  if(document.fullscreenElement)document.exitFullscreen().catch(()=>{})
  else if(box.requestFullscreen)box.requestFullscreen().catch(()=>note('当前浏览器未允许全屏'))
  else if(video.webkitEnterFullscreen)video.webkitEnterFullscreen()
  else box.classList.toggle('vpMax')
 }
 async function pip(){
  try{if(document.pictureInPictureElement)await document.exitPictureInPicture()
  else {await video.requestPictureInPicture();if(stream?.subUrl)note('画中画需要烧录字幕才能显示特效字幕')}}
  catch{note('当前浏览器未允许画中画')}
 }
 sel('Full').onclick=full;sel('Pip').onclick=pip
 sel('Center').onclick=sel('Play').onclick=toggle
 sel('Prev').onclick=()=>go(neighbor(-1));sel('Next').onclick=()=>go(neighbor(1))
 sel('List').onclick=e=>{const b=e.target.closest('[data-vp-pick]');if(b&&meta&&b.getAttribute('aria-current')!=='true')go(meta.parts[+b.dataset.vpPick])}
 sel('Retry').onclick=()=>open(opts.k,opts.ep,opts.sn)
 sel('Compatible').onclick=()=>{sel('Quality').value='safe';if(meta&&!finish)prepare(lastGood,true);else open(opts.k,opts.ep,opts.sn)}
 sel('Watched').onclick=async()=>{
  if(!meta)return
  video.pause()
  const row=meta,done=!(finish||row.parts.find(x=>x.same)?.done)
  if(!confirm('将本'+(row.movie?'片':'集')+'在 Jellyfin 中标为'+(done?'已看':'未看')+'？现有续播位置会被清除。'))return
  const key=++seq
  if(!await stop()){status('请稍后重试');leaveWatch();return}
  try{
   await call('mark',{k:row.k,ep:row.ep,sn:row.sn,done,confirm:true})
   toast('Jellyfin 已标为'+(done?'已看':'未看'))
  }catch(e){toast(e.message)}
  if(key===seq)leaveWatch()
  afterWatch()
 }
function loading(k){
  deck.hidden=false;deck.tabIndex=-1;deck.focus({preventScroll:true})
  sel('Title').textContent=byid.get(+k)?.n||'番屿'
  sel('Episode').textContent='';sel('List').replaceChildren();sel('Count').textContent=''
  sel('Mode').textContent='Jellyfin';sel('Now').textContent=sel('Total').textContent='00:00'
  sel('Seek').value=0;sel('Seek').style.setProperty('--at','0%')
  sel('Jf').disabled=sel('Watched').disabled=true
  sel('Fail').hidden=true
  sel('Watched').textContent='';sel('Status').textContent=''
  sel('Side').hidden=sel('Fold').hidden=sel('AutoRow').hidden=true
  deck.classList.add('vpMovie')
  busy(true,'正在读取片库…')
 }
 function arrangeSide(movie){
  sel('Fold').hidden=movie
  deck.classList.toggle('vpWide',!movie&&get('collapse','0')==='1')
  const open=!movie&&!deck.classList.contains('vpWide')
  sel('Fold').setAttribute('aria-expanded',String(open))
  sel('Fold').title=open?'收起选集':'展开选集'
  sel('Fold').querySelector('span').textContent=sel('Fold').title
 }
 sel('Fold').onclick=()=>{
  save('collapse',deck.classList.contains('vpWide')?'0':'1')
  arrangeSide(false)
  if(!deck.classList.contains('vpWide')){
   const current=sel('List').querySelector('[aria-current=true]')
   if(current)sel('List').scrollTop=Math.max(0,current.offsetTop-sel('List').clientHeight/2)
  }
 }
 sel('Exit').onclick=leaveWatch
 sel('CloseTracks').onclick=()=>{sel('Tracks').hidden=true;sel('Subs').focus({preventScroll:true});moveControls()}
 async function closePage(){
  if(deck.hidden)return
  deck.hidden=true
  if(jump.open)jump.close()
  if(document.fullscreenElement===box)document.exitFullscreen().catch(()=>{})
  ++seq;clearTimeout(noteTimer);box.classList.remove('vpMax');sel('Note').hidden=true
  if(document.pictureInPictureElement)document.exitPictureInPicture().catch(()=>{})
  const watched=active||finish,ok=await stop()
  if(watched){afterWatch();if(!ok)toast('未能确认播放进度，请检查网络')}
 }
 function problem(message){
  if(deck.hidden)return
  busy(false)
  sel('Fail').hidden=false;sel('Fail').firstElementChild.textContent=message
  sel('Compatible').hidden=true;sel('Jump').hidden=true
  sel('Retry').onclick=()=>{if(linked()&&opts)open(opts.k,opts.ep,opts.sn);else resync(false)}
 }
 async function cover(k){
  const blob=await call('libraryImage',{k})
  if(!blob||!blob.size||blob.size>650000||blob.type!=='image/jpeg')return ''
  return new Promise(resolve=>{
   const file=new FileReader()
   file.onload=()=>resolve(file.result)
   file.onerror=()=>resolve('')
   file.readAsDataURL(blob)
  })
 }

 box.addEventListener('pointermove',moveControls)
 box.addEventListener('touchstart',moveControls,{passive:true})
 document.addEventListener('keydown',e=>{
  if(deck.hidden||jump.open||net.busy()||e.ctrlKey||e.metaKey||e.altKey)return
  if(e.key==='Escape'){
   if(document.fullscreenElement||document.querySelector('dialog[open]'))return
   e.preventDefault();e.stopPropagation()
   if(!sel('Tracks').hidden)sel('Tracks').hidden=true
   else if(box.classList.contains('vpMax'))box.classList.remove('vpMax')
   else leaveWatch()
   return
  }
  if(e.target.matches('select,input')||e.key==='Enter'&&e.target.matches('button')){e.stopPropagation();return}
  const k=e.key.toLowerCase()
  e.stopPropagation()
  if(k===' '||k==='k')toggle()
  else if(k==='f')full()
  else if(k==='p')pip()
  else if(k==='m')sel('Mute').click()
  else if(k==='n')go(neighbor(1))
  else if(k==='arrowleft'||k==='arrowright'){video.currentTime=Math.max(0,video.currentTime+(k==='arrowleft'?-10:10));moveControls()}
  else if(k==='arrowdown'||k==='arrowup'){video.volume=Math.max(0,Math.min(1,video.volume+(k==='arrowdown'?-.1:.1)));video.muted=false;note('音量 '+Math.round(video.volume*100)+'%')}
  else return
  e.preventDefault()
 },true)
 window.addEventListener('pagehide',()=>{if(!deck.hidden)closePage()})
 document.addEventListener('visibilitychange',()=>{if(document.hidden)report(video.paused?'pause':'progress');else if(deck.hidden&&linked()){afterWatch();refresh(true)}})
 setInterval(()=>{if(meta&&!deck.hidden&&!finish&&video.paused)call('alive',{sid:meta.sid}).catch(()=>{})},40000)
 return {startButton,refresh,svg,loading,open,close:closePage,cover,problem}
}


// Count only media bytes relayed by this instance. No remote network probes.
function fanyuNetwork({$,call,get,save,linked,box,sel,canChange,change}){
 let sid='',timer=null,saveData=get('economy','0')==='1',speed=0
 const sessions=new Map()
 const short=b=>b>=1e9?(b/1e9).toFixed(2)+' GB':b>=1e6?(b/1e6).toFixed(2)+' MB':b>=1000?Math.round(b/1000)+' KB':Math.round(b)+' B'
 const dates=()=>{const d=new Date(),month=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0');return [month+'-'+d.getDate(),month]}
 const counter=k=>Math.max(0,Number(get('net.'+k,0))||0)

 const waves='<svg viewBox="0 0 24 24" class="icon" aria-hidden="true"><path d="M4 18v1m5-6v6m5-10v10m5-15v15" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2.6"/></svg>'
 const menu=document.createElement('button')
 menu.id='fyNet';menu.className='iconbutton';menu.title='播放流量与节流';menu.setAttribute('aria-label',menu.title)
 menu.innerHTML=waves
 $('theme').before(menu)
 const ribbon=document.createElement('button')
 ribbon.id='vpPath';ribbon.type='button';ribbon.setAttribute('aria-label','查看播放流量')
 ribbon.innerHTML=waves+'<b id="vpPathName"></b><span id="vpSpeed"></span><span id="vpSpent"></span><strong id="vpEco" hidden>节流</strong><i>›</i>'
 box.append(ribbon)
 const panel=document.createElement('dialog')
 panel.id='fyNetwork'
 panel.setAttribute('aria-labelledby','fnHeading')
 panel.innerHTML='<header><h2 id="fnHeading">播放流量与节流</h2><button id="fnClose" aria-label="关闭流量面板">×</button></header>'+
 '<section class="fnTop"><div>'+waves+'<b id="fnLive"></b><span id="fnTime"></span></div><p id="fnDesc"></p><div class="fnGrid"><div>当前速度<b id="fnRate"></b></div><div><span id="fnUsageTitle"></span><b id="fnUsage"></b></div><div>本月累计<b id="fnMonth"></b></div></div><small id="fnSplit"></small></section>'+
 '<section><label class="fnFlex" for="fnSave"><b>热点节流</b><input id="fnSave" type="checkbox" role="switch"></label><p>限制到 480p，目标约 1 Mbps，减少预加载并暂停自动连播。约 440 MB／小时，实际用量随片源变化。</p></section>'+
 '<footer>按本浏览器、本站点估算视频、字幕和播放清单用量，含预加载和重试。不含协议开销。浏览器无法可靠识别手机热点，请手动开启节流。</footer>'
 document.body.append(panel)
 const put=(id,t)=>{if($(id).textContent!==t)$(id).textContent=t}
 function qualityUI(){
  sel('Quality').disabled=saveData
  sel('Auto').disabled=saveData
  sel('Auto').checked=!saveData&&get('auto','1')==='1'
  sel('Quality').value=saveData?'economy':get('quality','auto')
  if(!sel('Quality').value)sel('Quality').value='auto'
 }
 function render(){
  const bytes=sessions.get(sid)?.bytes||0
  const [day,month]=dates()
  const rate=short(speed)+'/s'
  put('vpPathName','番屿');put('vpSpent',short(bytes));put('vpSpeed',rate)
  sel('Eco').hidden=!saveData
  menu.classList.toggle('saving',saveData)
  $('fnSave').checked=saveData
  if(!panel.open)return
  put('fnLive',sid?'Jellyfin · 番屿':'未在播放')
  put('fnDesc','通过当前番屿服务播放，流量按浏览器记录。')
  put('fnRate',sid?rate:'—');put('fnUsageTitle',sid?'本次播放':'今日累计')
  put('fnUsage',short(sid?bytes:counter(day)));put('fnMonth',short(counter(month)))
  put('fnSplit','今日累计 '+short(counter(day)))
 }
 function meter(id,value){
  const row=sessions.get(id)
  if(!row||!Number.isFinite(value)||value<row.bytes)return
  const delta=value-row.bytes,now=performance.now()
  if(id===sid&&now-row.at>=900){
   speed=(value-row.last)*1000/(now-row.at)
   row.at=now;row.last=value
  }
  row.bytes=value
  if(delta)for(const key of dates())save('net.'+key,counter(key)+delta)
  render()
 }
 function stop(){
  clearInterval(timer);timer=null;sid='';speed=0
  if(panel.open)panel.close()
  render()
 }
 function start(id){
  stop();sid=id
  if(sessions.size>=8)sessions.delete(sessions.keys().next().value)
  sessions.set(id,{at:performance.now(),bytes:0,last:0})
  let pending=false
  timer=setInterval(async()=>{
   if(pending||!linked()||document.hidden)return
   pending=true
   try{meter(id,(await call('usage',{sid:id})).bytes)}catch{}finally{pending=false}
  },3000)
  render()
 }
 menu.onclick=ribbon.onclick=()=>{panel.showModal();render()}
 $('fnClose').onclick=()=>panel.close()
 panel.onclick=e=>{
  if(e.target!==panel)return
  const r=panel.getBoundingClientRect()
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)panel.close()
 }
 $('fnSave').onchange=()=>{
  saveData=$('fnSave').checked;save('economy',saveData?'1':'0')
  qualityUI();render()
  if(sid&&canChange())change()
 }
 render()
 return {start,stop,meter,qualityUI,busy:()=>panel.open,economy:()=>saveData,
  headline:()=>saveData?'已启用节流':'已恢复画质',value:q=>saveData?'economy':q}
}
