(()=>{
const remote=!!window.FANYU_MANAGED||location.protocol==="https:"
let key=remote?'session':''
if(remote){
 if(location.hash&&!/^#\/(?:library|watch|saved|history|picks|updates)(?:\/|$)/.test(location.hash))history.replaceState(null,'',location.pathname+location.search)
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
 window.addEventListener('storage',e=>{if(e.key==='fanyu.signedout')location.replace('/login')})
}
if(!remote)try{
 const token=new URLSearchParams(location.hash.slice(1)).get('access')
 if(token){key=token;history.replaceState(null,'',location.pathname+location.search)}
 else key=localStorage.getItem('fanyu.access')||''
}catch{}
window.createShelfTools=function({refreshDiscovery,$,esc,art,icon,byid,items,render,show,present,toast,refreshSeries,activity,navigate,getSection}){
 let state=null,panel=false,active='watched',q='',cur=null,lastError='',poll,ticket=0,sending=false
 const output={version_missing:'指定版本已失效，请重新预览',switching:'正在切换片源',current:'已是最新',nosource:'片源暂缺',partial:'部分完成',probing:'正在核对片源',saving:'夸克转存中',downloading:'正在下载',verifying:'校验文件中',extracting:'正在解压',subtitles:'正在匹配字幕',queued:'已排队',running:'正在处理',checking:'待核对入库',stored:'已下载至 NAS',owned:'已在 NAS 上',library:'已入库',expired:'分享失效或不可用',ambiguous:'未确认目标版本',conflict:'请重新核对片源和目录',movie_conflict:'目标目录已有视频',unsafe_directory:'目标目录异常',source_changed:'片源或保存位置已变，请重新预览',unavailable:'暂时无法同步',unconfirmed:'未确认下载成功',space:'NAS 可用空间不足',failed:'下载失败',cancelled:'已取消',denied:'资源校验失败',following:'夸克追更中'}
 const pending=j=>['queued','running','checking','following','owned','stored'].includes(j?.stage)
 // A platform movie ID can describe a multi-part special. Use the verified format.
 const limited=x=>x?.segment||x?.auditOnly
 const catalogMovie=x=>!x?.segment&&(x?.fmt==='MOVIE'||(!x?.auditOnly&&!!x?.ids?.[3]?.startsWith('movie/')))
 function item(id){
  const l=state?.library[id],x=byid.get(+id)
  return l&&limited(x)&&!!l.movie!==catalogMovie(x)?{...l,movie:catalogMovie(x)}:l
 }
 const manual=id=>!!state?.manual[id],seen=id=>!!(manual(id)||item(id)?.done)
 function match(x,mode){
  if(!state)return false
  const id=x.id,v=item(id)
  return {seen:seen(id),unseen:!seen(id),start:!seen(id)&&v?.start,own:!!v,missing:!v,gaps:!!v?.missing?.length,manual:manual(id),jobs:!!state.jobs[id]}[mode]
 }
 const watch=window.fanyuPlayer?.({$,esc,art,byid,remote,toWatch,leaveWatch,onResolve,access:()=>key,linked:()=>!!state&&!!key,toast,resync:force=>{if(force&&key)request('playbackChanged',{}).catch(()=>{});else if(key)run('status')}})
 // The UI and all download requests use part-local numbers. Only labels show TMDB numbers.
 const partRange=x=>x?.segment&&[x.seasonNo,x.partStart,x.ep].every(n=>Number.isInteger(n)&&n>0)&&x.ep<=3000
 const pad=n=>String(n).padStart(2,'0')
 const partCode=(x,n)=>partRange(x)&&n>=1&&n<=x.ep?'S'+pad(x.seasonNo)+'E'+pad(x.partStart+n-1):''
 function partMap(x,compact=false){
  if(!partRange(x)||x.infoOnly)return ''
  const local=x.ep===1?'01':'01–'+pad(x.ep)
  const tmdb=partCode(x,1)+(x.ep===1?'':'–'+partCode(x,x.ep))
  const policy=compact||!x.coverage?.length?'':'<span>仅手动下载已匹配的分集，不自动追更或补源</span>'
  return '<small class="partMap"><b>本篇 '+local+' → '+tmdb+'</b>'+policy+'</small>'
 }
 function sourceBlock(x){
  if(x?.segment){
   if(x.infoOnly||!partRange(x))return state?.blocked?.[x.id]||'分篇集号待核对，暂不能下载'
   if(!x.coverage?.some(n=>allowedEpisode(x,n)))return '本篇暂无已匹配的片源'
  }
  if(x?.infoOnly)return x.manualUnavailable?'手动收录的片源已不可用，暂停下载':'片源待核对，暂不能下载'
  return ''
 }
 function allowedEpisode(x,n){
  if(x?.infoOnly)return false
  if(x?.segment&&(!partRange(x)||!Number.isInteger(n)||n<1||n>x.ep))return false
  return !limited(x)||!!x.coverage?.includes(n)
 }
 function request(action,body){
  const x=byid.get(Number(body?.id))
  if((x?.audit||limited(x))&&['download','repair','episode'].includes(action))body={...body,auto:false}
  if(limited(x)||x?.infoOnly){
   if(['waitStart','waitResume','waitAuto','sourceAdd'].includes(action))throw Error('仅支持手动下载已核对的片源')
   if(['download','repair','episode','versions','speedTest','switchVersion','preview'].includes(action)){
    const reason=sourceBlock(x)
    if(reason)throw Error(reason)
    if(!x.coverage?.length||body.ep!=null&&!allowedEpisode(x,Number(body.ep)))throw Error('尚未核对到该集的片源')
   }
  }
  const headers={'Content-Type':'application/json'}
  if(!remote)headers['X-Shelf-Key']=key
  return fetch('/api/personal',{method:'POST',headers,cache:'no-store',keepalive:action==='activity',body:JSON.stringify({...body,action}),signal:AbortSignal.timeout(['manualConfirm','manualUndo','mediaTrash','mediaRestore','mediaPurge','speedTest','switchVersion'].includes(action)?90000:14000)})
 }
 async function reviewRequest(action,body){
  if(!key){mine('connect');return null}
  const who=key,res=await request(action,body)
  if(who!==key)throw Error('登录状态发生变化，请重新连接。')
  if(res.status===401){if(remote)location.replace('/login');else mine('connect');return null}
  const result=await res.json().catch(()=>null)
  if(!res.ok||!result)throw Error(result?.error||'暂时无法核对，请刷新页面后重试。')
  return result
 }
 // The QR is only requested by a foreground personal page after the NAS
 // has confirmed expiry. No credentials or QR images go into web storage.
 const loginDialog=document.createElement('dialog')
 loginDialog.id='quarkDialog'
 loginDialog.setAttribute('aria-labelledby','quarkTitle')
 loginDialog.setAttribute('aria-describedby','quarkHint')
 loginDialog.innerHTML='<div class="quarkBody"><div class="quarkWord"><img alt="" src="mark.svg" width="23" height="23">番屿 · 夸克网盘</div><h2 id="quarkTitle">夸克登录已过期</h2><p id="quarkHint">请用手机夸克扫描二维码，用原账号确认登录。</p><img id="quarkCode" hidden alt="夸克网盘登录二维码" draggable="false"><div id="quarkStatus" role="status"></div><div class="quarkActions"><button type="button" id="quarkRetry" class="nasBtn" hidden>刷新二维码</button><button type="button" id="quarkClose">稍后再说</button></div></div>'
 document.body.appendChild(loginDialog)
 let shown='',qrTimer,qrSeq=0,qrActive='',qrSaved=false
 const incident=()=>state?.quark?.incident||''
 function clearImage(){
  $('quarkCode').hidden=true
  $('quarkCode').removeAttribute('src')
 }
 function dismissQR(){
  ++qrSeq;clearTimeout(qrTimer);clearImage()
  qrActive='';qrSaved=false
  if(loginDialog.open)loginDialog.close()
 }
 function finishQR(){
  if(!loginDialog.open||qrSaved)return
  qrSaved=true;shown='';clearImage();clearTimeout(qrTimer);++qrSeq
  if(state?.quark)state.quark.incident=''
  $('quarkTitle').textContent='夸克已重新登录'
  $('quarkHint').textContent='网盘访问已恢复。之前失败的下载可以手动重试。'
  $('quarkStatus').textContent='';$('quarkRetry').hidden=true
  $('quarkClose').textContent='完成'
  qrTimer=setTimeout(()=>{dismissQR();run('status')},2600)
  updateQuarkEntry()
 }
 function updateQuarkEntry(){
  if($('quarkEntry'))$('quarkEntry').hidden=!incident()
  $('account').classList.toggle('quarkExpired',!!incident())
 }
 function quarkState(){
  updateQuarkEntry()
  if(!state||!key){shown='';dismissQR();return}
  if(!incident()){
   shown=''
   if(qrActive)finishQR()
  }else if(document.visibilityState==='visible'&&incident()!==shown&&!loginDialog.open)openQR()
 }
 async function qrPoll(start=false){
  if(!qrActive||!key||qrSaved||!loginDialog.open)return
  const id=++qrSeq,session=key
  clearTimeout(qrTimer)
  let next=0,restart=false
  try{
   const r=await request(start?'quarkOpen':'quarkPoll',{})
   if(id!==qrSeq||session!==key)return
   if(r.status===401){dismissQR();run('status');return}
   if(!r.ok)throw Error()
   const data=await r.json()
   if(id!==qrSeq||session!==key)return
   if(data.phase==='valid')return finishQR()
   const code=$('quarkCode'),status=$('quarkStatus'),retry=$('quarkRetry')
   retry.hidden=true
   if(data.phase==='qr'&&data.image){
    const src='data:image/png;base64,'+data.image
    if(code.getAttribute('src')!==src)code.src=src
    code.hidden=false
    status.textContent='请勿转发二维码 · '+data.seconds+' 秒后失效'
    next=1800
   }else{
    clearImage()
    const text={checking:'正在核对网盘登录状态…',starting:'正在获取二维码…',verifying:'正在核对账号和网盘目录…',mismatch:'账号与 NAS 原账号不一致，未切换账号。',timeout:'二维码已失效，请刷新后重新扫码。',changed:'网盘配置已更新，请重新检查登录状态。',expired:'请刷新二维码后扫码。'}
    status.textContent=text[data.phase]||'暂时无法完成验证，请稍后重试。'
    if(['checking','starting','verifying'].includes(data.phase)){
     next=1200;restart=data.phase==='checking'
    }else retry.hidden=false
   }
  }catch{
   if(id!==qrSeq)return
   clearImage();$('quarkStatus').textContent='连接暂时中断，正在重试…'
   next=4500;restart=start
  }
  if(next&&id===qrSeq)qrTimer=setTimeout(()=>qrPoll(restart),next)
 }
 function openQR(){
  if(!incident()||!key)return
  shown=qrActive=incident();qrSaved=false
  clearImage()
  $('quarkTitle').textContent='夸克登录已过期'
  $('quarkHint').textContent='请用手机夸克扫描二维码，用原账号确认登录。'
  $('quarkStatus').textContent='正在获取二维码…'
  $('quarkRetry').hidden=true;$('quarkClose').textContent='稍后再说'
  if(!loginDialog.open)loginDialog.showModal()
  qrPoll(true)
 }
 $('quarkClose').onclick=dismissQR
 $('quarkRetry').onclick=openQR
 loginDialog.addEventListener('cancel',e=>{e.preventDefault();dismissQR()})
 loginDialog.addEventListener('keydown',e=>e.stopPropagation())
 window.addEventListener('pagehide',()=>{shown='';dismissQR()})
 function checkDownload(action){
  if(!incident()||!['episode','download','repair'].includes(action))return true
  openQR();return false
 }

 async function browse(body){
  if(!key||!state)throw Error('未连接')
  const which=key,r=await request('activity',body)
  if(which!==key)throw Error('连接状态已变更')
  if(r.status===401){
   activity?.detach();state=null;quarkState()
   if(remote){key='';location.replace('/login')}
  }
  if(!r.ok)throw Error('个人记录暂时无法同步')
  return r.json()
 }
 async function api(action,body={}){
  if(!checkDownload(action))return false
  const n=++ticket
  const r=await request(action,body)
  if(remote&&r.status===401){key='';state=null;location.replace('/login');return false}
  const data=await r.json()
  if(n!==ticket)return false
  if(r.status===401){state=null;activity?.detach();quarkState();throw Error('连接码无效，请使用个人入口重新连接。')}
  if(!r.ok&&state&&data.quark?.incident){state.quark=data.quark;openQR();return false}
  if(!r.ok)throw Error(data.error||'未能连接番屿')
  const first=!state
  state=data;lastError='';quarkState();if(first||action==='sync')activity?.link();return true
 }
 function showError(e){lastError=e.name==='TimeoutError'||e.name==='TypeError'?'连接 NAS 失败，稍后将重试。':e.message}
 function status(k){
  if(!state)return ''
  const l=item(k),j=state.jobs[k]
  if(stopping(k,j))return '正在取消'
  if(j?.stage==='running')return j.progress?.rate?speed(j.progress.rate):'正在处理'
  if(j?.stage==='queued')return '已排队'
  if(l?.missing?.length)return '缺 '+l.missing.length+' 集'
  if(seen(k))return '看过'
  if(l?.start)return l.movie?'在看':'在看 '+l.count+'/'+l.total
  if(l)return '已入库'
  if(priorConflict(j)||j?.stage==='owned'&&destination(k))return destination(k)?.title||'上次下载未完成'
  if(j&&j.stage!=='cancelled')return output[j.stage]||'待核对'
  if(state.following.includes(String(k)))return '追更中'
  return ''
 }
 function badge(id){
  let t=status(id)
  return t?'<span class="watchtag '+(seen(id)?'done':'')+'">'+icon(seen(id)?'eye':item(id)?'library':'download')+esc(t)+'</span>':''
 }
 function paint(){
  watch?.refresh()
  const button=$('account')
  button.classList.toggle('linked',!!state)
  button.title=state?'查看观看记录和下载队列':'连接个人片库'
  let tray=$('liveTransfer')
  const entries=Object.entries(state?.jobs||{}).filter(([,v])=>v.stage==='running'||v.stage==='queued')
  const live=entries.find(([k,j])=>j.stage==='running'&&!stopping(k,j))||entries[0]
  const c=state?.cron
  if(live||c?.name){
   if(!tray){tray=document.createElement('button');tray.id='liveTransfer';tray.dataset.account='jobs';document.body.appendChild(tray)}
   const rate=(c?.rate||0)+entries.reduce((sum,[k,j])=>sum+(stopping(k,j)?0:j.progress?.rate||0),0)
   const name=entries.filter(([,j])=>j.stage==='running').length>1?'多部作品下载中':live?byid.get(+live[0])?.n||'番屿下载':c.name
   const v=live?.[1]?.progress||c||{}
   let text=live&&stopping(...live)?'正在取消':rate?speed(rate):live?.[1].stage==='queued'?'排队中':output[v.stage]||'处理中'
   tray.innerHTML=icon('download')+'<span>'+esc(name)+'</span><b>'+esc(text)+'</b>'+(v.total?'<progress max="100" value="'+Math.min(100,(v.bytes||0)*100/v.total)+'"></progress>':'')
   tray.title='查看下载任务'
  }else tray?.remove()
  const selector=$('f-watch')
  if(selector)selector.disabled=!state
  for(const el of document.querySelectorAll('.card .openCard,.profile #profileArt')){
   const id=el.dataset.open||cur?.id
   const cover=el.querySelector('.cover')
   if(cover){cover.querySelector('.watchtag')?.remove();cover.insertAdjacentHTML('beforeend',badge(id))}
  }
  const hero=$('slide').querySelector('[data-open]')?.dataset.open
  const target=$('slide').querySelector('.heroActions')
  if(target){
   target.querySelector('.heroSeen')?.remove()
   if(state&&hero&&seen(hero))target.insertAdjacentHTML('beforeend','<span class="heroSeen">'+icon('eye')+'看过</span>')
  }
 }
 function markBtn(k){
  if(item(k)?.done&&!manual(k))return '<span class="sourceChecked">'+icon('eye')+'Jellyfin 已看过</span>'
  return '<button class="markBtn '+(manual(k)?'marked':'')+'" data-watch="'+k+'">'+icon('eye')+(manual(k)?'取消手动标记':'标记看过')+'</button>'
 }
 const taps=new Map()
 function flagSubmit(button){
  button.disabled=true
  button.querySelector('span').textContent='提交中'
  button.className='epCell loading'
 }
 function episodeError(message){
  const box=($('dialog').open&&$('personal'))||$('mineState')
  if(!box)return toast(message)
  box.querySelector('.episodeError')?.remove()
  const el=document.createElement('small');el.className='episodeError actionError';el.textContent=message
  box.prepend(el)
 }
 // Bind the visible control to one job revision. A stale click must not stop its replacement.
 const cancelTags=new Map(),cancelPending=new Map()
 let nextCancelTag=0
 const cancellable=t=>!!t&&['running','queued'].includes(t.stage)&&!t.cancelling&&typeof t.cancelId==='string'&&!!t.cancelId
 function stopping(id,j,p){
  if(!j||!['running','queued'].includes(j.stage))return false
  const sent=cancelPending.get(String(id))
  return !!(j.cancelling||p?.cancelling||sent&&(!sent.ep||sent.ep===p?.ep))
 }
 function stopControl(id,j,p=null,group=false){
  if(!id)return ''
  const t=p||j,ep=p?.ep||0,queue=t.stage==='queued',prefix=queue&&ep?'第 '+ep+' 集 · ':''
  if(!cancellable(t)||stopping(id,j,p))return prefix?'<span>'+prefix+(stopping(id,j,p)?'撤回中':'排队中')+'</span>':''
  const scope=id+':'+ep,old=cancelTags.get(scope)
  if(!old||old.token!==t.cancelId||old.stage!==t.stage)cancelTags.set(scope,{token:t.cancelId,stage:t.stage,tag:++nextCancelTag})
  const action=group?(queue?'全部撤回':'取消全部'):queue?(ep?'撤回':'撤回下载'):ep?'取消本集':'取消下载'
  const label=(ep?'第 '+ep+' 集 · ':'')+action
  return '<button type="button" class="stopTask'+(queue?' stopQueued':'')+'" data-cancel="'+esc(id)+'" data-cancel-tag="'+cancelTags.get(scope).tag+'"'+(ep?' data-stop-ep="'+ep+'"':'')+' aria-label="'+label+'" '+(cancelPending.has(String(id))?'disabled':'')+'>'+prefix+action+'</button>'
 }
 async function cancelDownload(b){
  const id=String(b.dataset.cancel),ep=Number(b.dataset.stopEp||0)
  if(!key||!state||b.disabled||cancelPending.has(id))return
  const job=state.jobs[id],units=job?.progress?.items
  const t=ep?units?.find(v=>v.ep===ep):job
  const marker=cancelTags.get(id+':'+ep)
  if(!cancellable(t)||stopping(id,job,t)||marker?.token!==t.cancelId||marker.stage!==t.stage||marker.tag!==+b.dataset.cancelTag){
   repaint();episodeError('任务状态已变化，请重新确认。');return
  }
  const queued=t.stage==='queued',action=queued?'撤回':'取消'
  const target=ep?'第 '+ep+' 集的下载':units?.length?'当前所有未完成的单集下载':job.mode==='repair'?'本次补集':'本次下载'
  const note=ep?'仅取消本集，已完成的集数会保留。':'已完成的集数会保留。'
  if(!confirm('确认'+action+'《'+titleFor(id)+'》'+target+'？\n'+note+(job.auto?'本作品会停止追更。':'')+action+'后不会自动重试。'))return
  const who=key,data={id,cancelId:t.cancelId}
  if(ep)data.ep=ep
  cancelPending.set(id,data)
  b.disabled=true
  repaint()
  let error=''
  try{
   const result=await reviewRequest('cancel',data)
   if(!result||who!==key||!state)return
   const current=state.jobs[id]
   if(result.jobs?.[id]&&(current===job||current?.cancelId===job.cancelId))state.jobs[id]=result.jobs[id]
  }catch(e){
   error=e.name==='TimeoutError'||e.name==='TypeError'?'未收到取消结果，请检查最新任务状态。':e.message
  }finally{
   if(who===key&&!sending&&!taps.size)await run('status')
   cancelPending.delete(id)
   if(who===key&&state){
    repaint()
    if(error)episodeError(error)
   }
  }
 }
 async function submitEpisode(b,id,ep){
  const ref=id+'-'+ep
  if(!key||taps.has(ref)||b.disabled||!checkDownload('episode'))return
  const session=key
  const prefs={...settings(id)}
  taps.set(ref,true)
  flagSubmit(b)
  clearTimeout(poll)
  let error=''
  try{
   const response=await request('episode',{id,ep,...prefs})
   if(session!==key)return
   if(remote&&response.status===401){key='';location.replace('/login');return}
   const data=await response.json()
   if(!response.ok&&state&&data.quark?.incident){state.quark=data.quark;openQR();return}
   if(!response.ok)throw Error(data.error||'提交失败，请重试')
   // Requests can finish out of order. Reconcile once the last reply arrives.
   if(taps.size===1&&!sending){state=data;lastError=''}
  }catch(e){
   error=e.name==='TimeoutError'||e.name==='TypeError'?'未收到确认，正在核对任务':e.message
  }finally{
   taps.delete(ref)
   if(key&&session===key){
    if(error)tapErrors.push('第 '+ep+' 集 · '+error)
    if(!taps.size){
     repaint()
     if(!sending)await run('status')
     else later()
     if(tapErrors.length)episodeError(tapErrors.splice(0).join(' / '))
    }
   }
  }
 }
 const tapErrors=[]
 // Switching is explicit and pinned to one transfer and one task.
 const switchRequests=new Map()
 const jobActive=j=>['running','queued'].includes(j?.stage)
 function transferState(id,ep){
  const job=state?.jobs?.[id],v=job?.progress
  const stream=v?.transfers?.find(t=>t.ep===ep)
  const unit=v?.items?.find(u=>u.ep===ep)
  const target=v?.items?.length?unit:job
  const ref=String(id)+':'+ep,token=target?.cancelId
  const current=stream?.versionId||''
  const local=switchRequests.get(ref)
  const active=jobActive(job)
  const signature=token&&current?token+':'+current:''
  if(local&&(local.until<Date.now()||local.signature!==signature||!active||stream?.switching))switchRequests.delete(ref)
  const switching=!!(stream?.switching||switchRequests.has(ref))
  const cancelling=stopping(id,job,unit)
  const allowed=job?.stage==='running'&&target?.stage==='running'&&stream?.canSwitch&&!!signature&&!switching&&!cancelling
  return {active,stream,signature,ref,current,token,allowed,switching,cancelling}
 }
 function transferRows(j,id,episode){
  if(!id||j?.stage!=='running')return ''
  const movie=catalogMovie(byid.get(+id))
  return (j.progress?.transfers||[]).filter(t=>episode==null||t.ep===episode).map(t=>{
   const x=transferState(id,t.ep)
   if(x.cancelling)return ''
   const label=movie?'影片':episode==null?'第 '+t.ep+' 集':'本集'
   const low=t.slow&&!x.switching
   const detail=low?'低于 5 MB/s · 平均 '+speed(t.average):''
   const text=label+(x.switching?(t.switching?' · 正在换源':' · 换源申请已提交'):low?' · 持续低速 '+duration(Math.floor(t.seconds)):' · '+speed(t.rate))
   return '<div class="transferLine'+(low?' isSlow':'')+'"><div><b>'+esc(text)+'</b>'+
    (detail?'<small>'+esc(detail)+'</small>':'')+(low&&!x.allowed?'<small>当前暂无可切换版本。</small>':'')+
    '</div>'+(x.switching?'':'<button type="button" class="textbtn" data-versions="'+esc(id)+'" data-transfer-ep="'+t.ep+'">'+(x.allowed?'手动换源':'查看版本')+icon('right')+'</button>')+'</div>'
  }).join('')
 }
 function episodeProgress(j,id){
  const v=j.progress,rows=v.items
  const active=rows.filter(p=>p.stage==='running'),waiting=rows.filter(p=>p.stage==='queued')
  const pendingRows=[...active,...waiting]
  const allStopping=stopping(id,j)
  const pendingCount=pendingRows.filter(p=>stopping(id,j,p)).length
  const cancelled=rows.filter(p=>p.stage==='cancelled').map(p=>p.ep).sort((a,b)=>a-b)
  const whole=pendingRows.length>1||pendingRows.length===1&&!cancellable(pendingRows[0])&&!pendingCount
  const counts=[active.length>pendingCount?'处理中 '+(active.length-pendingCount):'',pendingCount?'取消中 '+pendingCount:'',waiting.length?'排队 '+waiting.length:'',v.done?.length?'完成 '+v.done.length:'',v.failed?.length?'失败 '+v.failed.length:'',cancelled.length?'已取消 '+cancelled.length:''].filter(Boolean)
  let html='<div class="dlLive unitJobs"><div class="dlHeader"><strong>'+(allStopping?'单集下载 · 正在取消':'单集下载')+'</strong>'+(whole?stopControl(id,j,null,true):'')+'</div><small>'+esc(counts.join(' · '))+'</small>'
  for(const p of active){
   const pct=p.total>0?Math.min(100,100*p.bytes/p.total):0
   const cancelling=stopping(id,j,p)
   const phase=cancelling?'正在取消':output[p.phase]||'准备中'
   html+='<div class="unitRow"><div class="dlHeader"><b>第 '+p.ep+' 集 · '+esc(phase)+'</b><div class="taskControls">'+(!cancelling&&p.rate?'<strong>'+speed(p.rate)+'</strong>':'')+stopControl(id,j,p)+'</div></div>'
   if(!cancelling&&p.total)html+='<progress value="'+pct+'" max="100"></progress><div class="dlMeta"><span>'+pct.toFixed(1)+'% · '+size(p.bytes)+' / '+size(p.total)+'</span><span>'+(p.rate&&p.total>p.bytes?'约剩 '+duration(Math.ceil((p.total-p.bytes)/p.rate)):'')+'</span></div>'
   html+=transferRows(j,id,p.ep)
   html+='</div>'
  }
  if(waiting.length)html+='<div class="unitQueue">'+waiting.map(p=>stopControl(id,j,p)).join('')+'</div>'
  if(cancelled.length)html+='<small>第 '+short(cancelled)+' 集 · 已取消，不会自动重试</small>'
  for(const [field,label] of [['stored','已写入 NAS，等待索引'],['current','NAS 已有'],['owned','NAS 已有'],['checking','核对中'],['library','已入库']]){
   const list=rows.filter(p=>p.stage===field).map(p=>p.ep).sort((a,b)=>a-b)
   if(list.length)html+='<small>第 '+short(list)+' 集 · '+label+'</small>'
  }
  for(const p of rows.filter(p=>p.stage!=='cancelled'&&(v.failed?.includes(p.ep)||v.absent?.includes(p.ep))))html+='<small class="actionError">第 '+p.ep+' 集 · '+esc(output[p.stage]||'下载未完成')+'，可单独重试</small>'
  for(const p of rows){
   if(p.switches)html+='<small>第 '+p.ep+' 集 · 已换源 '+p.switches+' 次</small>'
   if(p.unpacked)html+='<small>第 '+p.ep+' 集 · 解压与视频校验通过</small>'
   if(p.issue==='archive')html+='<small class="actionError">第 '+p.ep+' 集 · 压缩包未通过校验，请检查密码或更换片源。</small>'
  }
  return html+'</div>'
 }


 // Tokens and private file names live only in the open sheet.
 const mediaDesk=createMediaDesk()
 function createMediaDesk(){
  const dialog=document.createElement('dialog')
  dialog.id='mediaDesk';dialog.setAttribute('aria-labelledby','mdTitle')
  document.body.append(dialog)
  let serial=0,locked=false,view=null,retry=null,sessionKey=''
  const trashIcon='<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M3 6h18m-12 0V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M5 6l1 13a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-13M10 10v7m4-7v7"/></svg>'
  const manageIcon='<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M3 6h3m4 0h11M3 12h3m4 0h5M3 18h3m4 0h3m3-2 4-4 2 2-4 4-3 1z"/></svg>'
  const button=(act,text,css='')=>'<button type="button" data-md="'+act+'" class="'+css+'">'+text+'</button>'
  const canManage=()=>!!key&&state?.mediaManage===true
  const available=id=>{
   const l=item(id)
   return canManage()&&l&&(l.movie?l.manageable:l.manageableEpisodes?.length||Object.values(l.manageableSeasons||{}).some(v=>v?.length))
  }
  function control(id,compact=false){
   if(!available(id))return ''
   const movie=item(id).movie,t=movie?'删除影片':'管理分集'
   return '<button type="button" class="'+(compact?'mdManage':'textbtn mdEntry')+(movie?' mdMovie':' mdEpisodes')+'" data-manage-media="'+esc(id)+'" aria-label="'+t+' · '+esc(titleFor(id))+'" title="'+t+'">'+(movie?trashIcon:manageIcon)+(compact?'':t)+'</button>'
  }
  const label=r=>[r.title,r.sn?'第 '+r.sn+' 季':'',+r.episode?'第 '+r.episode+' 集':''].filter(Boolean).join(' · ')
  const active=n=>dialog.open&&serial===n&&sessionKey===key
  const fail=e=>e.name==='TimeoutError'||e.name==='TypeError'?'与 NAS 的连接中断。请重新查看状态后再操作。':e.message
  function display(title,body,foot='',data=null){
   serial++;view=data;retry=null;sessionKey=key
   dialog.innerHTML='<div class="mdWrap"><header><h2 id="mdTitle">'+esc(title)+'</h2><button type="button" aria-label="关闭面板" data-md="close">'+icon('x')+'</button></header>'+
    '<div id="mdBody">'+body+'</div><p id="mdError" role="alert" hidden></p>'+(foot?'<footer>'+foot+'</footer>':'')+'</div>'
   if(!dialog.open)dialog.showModal()
   dialog.querySelector('[data-md="close"]').focus({preventScroll:true})
   return serial
  }
  function showError(text,again){
   retry=again
   $('mdError').hidden=false
   $('mdError').innerHTML=esc(text)+(again?button('retry','重新读取'):'')
  }
  function busy(v){
   locked=v
   dialog.querySelector('.mdWrap').inert=v
   dialog.setAttribute('aria-busy',String(v))
  }
  async function read(title,requestData,render,again){
   const n=display(title,'<p class="mdEmpty" role="status">正在核对 NAS 中的文件…</p>')
   try{
    const r=await requestData()
    if(!active(n))return
    if(!r){dialog.close();return}
    render(r)
   }catch(e){
    if(!active(n))return
    $('mdBody').innerHTML='<p>未能读取文件信息。</p>'
    showError(fail(e),again)
   }
  }
  function entry(id,sn=0){
   if(!available(id))return
   const l=item(id)
   if(l.movie)return preview(id,0)
   const choices=Object.keys(l.manageableSeasons||{}).map(Number).filter(n=>Number.isInteger(n)&&l.manageableSeasons[n]?.length).sort((a,b)=>a-b)
   sn=choices.includes(sn)?sn:choices[0]
   const allowed=(sn==null?l.manageableEpisodes:l.manageableSeasons[sn])||[]
   const titles=new Map((sn==null?l.episodes||[]:l.seasons?.[sn]||[]).map(v=>[v[0],v]))
   const episodes=allowed.filter(Number.isInteger).map(n=>titles.get(n)||[n])
   const picker=sn==null?'':'<label class="mdPick">季号<select id="mdSeason">'+choices.map(n=>'<option value="'+n+'" '+(n===sn?'selected':'')+'>第 '+n+' 季</option>').join('')+'</select></label>'
   const body='<div class="mdIntro"><strong>'+esc(titleFor(id))+'</strong><p>选择要删除的分集，核对文件后再确认。</p></div>'+picker+
    '<div class="mdRows">'+episodes.map(v=>'<div class="mdRow"><div><b>第 '+v[0]+' 集</b><small>'+esc(v[4]||'已入库')+'</small></div><button type="button" data-md="episode" data-num="'+v[0]+'" aria-label="删除第 '+v[0]+' 集">删除…</button></div>').join('')+'</div>'
   display('管理分集',body,button('list','回收站')+button('close','完成','mdPrimary'),{id,sn})
  }
  function preview(id,ep,sn){
   if(!available(id))return
   const req={id:String(id),ep}
   if(sn!=null)req.sn=sn
   return read('核对删除内容',()=>reviewRequest('mediaPreview',req),r=>{
    if(!r.token||!r.name||+r.episode!==ep)throw Error('文件已变化，请重新核对。')
    verify({...r,sn},req)
   },()=>preview(id,ep,sn))
  }
  function files(r){
   const side=r.sidecars||[]
   return '<div class="mdFile"><strong>'+esc(r.name)+'</strong><small>'+size(r.size)+'</small></div>'+
    (side.length?'<div class="mdSubs"><b>随附文件 · '+side.length+' 个</b>'+side.map(f=>'<small>'+esc(f)+'</small>').join('')+'</div>':'')
  }
  function verify(r,req){
   const restore=!req
   const title=restore?'确认恢复文件':'确认移入回收站'
   const body='<div class="mdIntro"><strong>'+esc(label(r))+'</strong><p>'+(restore?'恢复视频及随附文件到原位置。':'只移动以下 NAS 文件。可在「我的片库 → 回收站」恢复，仍会占用磁盘空间。')+'</p></div>'+files(r)+
    (r.warning?'<p class="mdCaution">'+esc(r.warning)+'</p>':'')+
    (restore?'':'<label class="mdCheck"><input type="checkbox" id="mdConsent">我已核对文件，确认移入回收站</label>')
   display(title,body,button(restore?'list':'close','取消')+button('apply',restore?'确认恢复':'移入回收站',restore?'mdPrimary':'mdDanger'),{r,req})
   dialog.querySelector('[data-md="apply"]').disabled=!restore
  }
  function purgePreview(item){
   if(!canManage()||!item?.trashId)return
   const trashId=item.trashId
   return read('核对永久删除内容',()=>reviewRequest('mediaPurgePreview',{trashId}),r=>{
    if(!canManage()||!r.token||r.trashId!==trashId||!r.name||r.name!==item.name||r.size!==item.size)throw Error('回收站内容已变化，请返回列表重新核对。')
    const body='<div class="mdIntro"><strong>'+esc(label(r))+'</strong><p class="mdIrreversible">彻底删除后无法恢复。以下视频和随附文件将从 NAS 永久删除。</p></div>'+files(r)+
     '<label class="mdVerify">请键入「永久删除」四个字，再点击确认。<input id="mdPurgeText" type="text" autocomplete="off" spellcheck="false" aria-label="键入永久删除以确认"></label>'
    display('确认彻底删除',body,button('list','取消')+button('apply','确认彻底删除','mdDanger'),{r,purge:true})
    dialog.querySelector('[data-md="apply"]').disabled=true
   },list)
  }
  function list(){
   if(!canManage())return
   return read('回收站',()=>reviewRequest('mediaList',{}),r=>{
    const items=r.items||[]
    const rows=items.map((v,i)=>{
     const date=new Date(v.at*1000).toLocaleString('zh-CN',{hour12:false})
     return '<section class="mdTrash"><div class="mdRow"><div><b>'+esc(label(v))+'</b><small>'+esc(date)+' · '+size(v.size)+'</small></div><div class="mdRecordButtons"><button type="button" data-md="restore" data-index="'+i+'">恢复…</button><button type="button" data-md="purge" data-index="'+i+'">彻底删除…</button></div></div>'+
      '<details><summary>查看文件'+(v.sidecars?.length?' · 含 '+v.sidecars.length+' 个随附文件':'')+'</summary>'+files(v)+'</details></section>'
    }).join('')
    display('回收站',items.length?'<p>共 '+items.length+' 项，可恢复到原位置。回收站内的文件仍占用 NAS 空间。</p>'+rows:'<p class="mdEmpty">回收站是空的</p>','',{items})
   },list)
  }
  async function apply(){
   if(!canManage()||!view?.r)return
   const {req,r,purge}=view,n=serial
   if(purge&&($('mdPurgeText')?.value!=='永久删除'||$('mdPurgeText').disabled))return
   if(req&&!$('mdConsent')?.checked)return
   const b=dialog.querySelector('[data-md="apply"]')
   b.disabled=true;b.textContent='正在处理…'
   busy(true)
   try{
    const action=purge?'mediaPurge':req?'mediaTrash':'mediaRestore'
    const params=purge?{trashId:r.trashId,token:r.token,confirm:$('mdPurgeText').value}:req?{...req,token:r.token}:{trashId:r.trashId}
    const result=await reviewRequest(action,params)
    if(!active(n))return
    if(!result){dialog.close();return}
    display(purge?'已彻底删除':req?'已移入回收站':'已恢复文件','<div class="mdIntro"><strong>'+esc(label(r))+'</strong><p role="status">'+esc(result.message||'片库状态将在同步后更新。')+'</p></div>',button('list','查看回收站')+button('close','完成','mdPrimary'))
   }catch(e){
    if(!active(n))return
    b.textContent='未完成'
    if($('mdConsent'))$('mdConsent').disabled=true
    if($('mdPurgeText'))$('mdPurgeText').disabled=true
    showError(fail(e),req?()=>preview(req.id,req.ep,req.sn):list)
   }finally{
    if(dialog.open)busy(false);else locked=false
    run('status')
   }
  }
  // One user-initiated probe at a time. Status polling never starts a new probe.
  const tests=new Map(),testTTL=600000
  let currentTest=null,testExpiry
  const testKey=(id,ep,versionId)=>[id,ep,versionId].join(':')
  function cacheTest(k,data){
   const now=Date.now()
   const age=data.stamp?Math.max(0,now-Number(data.stamp)*1000):0
   const until=now+(data.status==='done'?testTTL:12000)-age
   if(until>now)tests.set(k,{...data,until})
  }
  function clearTests(){
   currentTest=null;clearTimeout(testExpiry);tests.clear()
  }
  function drawTests(){
   clearTimeout(testExpiry)
   if(!dialog.open||!view?.options||sessionKey!==key)return
   const {id,ep,items}=view,now=Date.now()
   let due=Infinity
   for(const [k,data] of tests)if(data.until<=now)tests.delete(k)
   for(const b of dialog.querySelectorAll('[data-md="test"]')){
    const v=items[+b.dataset.index],k=testKey(id,ep,v.versionId)
    const data=tests.get(k),same=currentTest?.k===k,small=v.size<96*1024*1024
    const done=data?.status==='done'
    const note=b.previousElementSibling
    if(data)due=Math.min(due,data.until)
    const desc=done?['平均 '+speed(data.rate),'峰值 '+speed(data.peak),data.connections?data.connections+' 路':'',(data.bytes/1048576).toFixed(1)+' MiB',Number(data.seconds||0).toFixed(1)+' 秒'].filter(Boolean).join(' · '):''
    const text=same?'正在测速，结果仅供参考':done?desc:small?'不足 96 MiB，无法测速':data?.status==='error'?data.message||'测速失败，请稍后再试':currentTest?'另一版本正在测速':''
    if(note.textContent!==text)note.textContent=text
    note.className=same?'testing':done?'tested':data?.status==='error'?'mdTestError':''
    b.textContent=same?'测速中…':done?'已测速':data?.status==='error'?'重试测速':'测速'
    b.disabled=!!currentTest||small||done
   }
   if(due!==Infinity)testExpiry=setTimeout(drawTests,Math.max(100,due-now+100))
  }
  async function probe(id,ep,versionId,resume=false){
   if(currentTest||!key)return
   const args={id:String(id),ep,versionId},k=testKey(id,ep,versionId)
   if(!resume){
    if(tests.get(k)?.status==='done'&&tests.get(k).until>Date.now())return
    if(!confirm('仅测速此版本。夸克可能先转存，云端副本会保留。\nNAS 临时读取约 192 MiB 或 10 秒即停止，实际略有浮动，不会入库。测速可能影响正在下载的速度。'))return
   }
   const test={k,key,started:Date.now()}
   currentTest=test
   tests.delete(k);drawTests()
   try{
    let action=resume?'speedStatus':'speedTest'
    while(test===currentTest&&key===test.key){
     if(Date.now()-test.started>390000)throw Error('测速耗时较长，请稍后重新打开版本列表。')
     const result=await reviewRequest(action,args)
     if(!result||test!==currentTest||test.key!==key)return
     if(result.status!=='running'){
      cacheTest(k,result)
      break
     }
     action='speedStatus'
     await new Promise(resolve=>setTimeout(resolve,1200))
    }
   }catch(e){
    if(test===currentTest&&test.key===key)cacheTest(k,{status:'error',message:fail(e)})
   }finally{
    if(test===currentTest){currentTest=null;drawTests()}
   }
  }
  function loadTests(id,ep,items,speeds){
   for(const v of items){
    const k=testKey(id,ep,v.versionId),data=speeds?.[v.versionId]
    if(!data||currentTest?.k===k)continue
    if(data.status==='running')probe(id,ep,v.versionId,true)
    else cacheTest(k,data)
   }
   drawTests()
  }
  async function versions(id,selected=0,refresh=false,forTask=false){
   id=String(id)
   const x=byid.get(+id)
   if(!x||!key||!state)return
   if(sourceBlock(x))return toast(sourceBlock(x))
   const movie=catalogMovie(x)
   const wasActive=forTask||jobActive(state.jobs[id])
   const prior=selected?transferState(id,selected):null
   const options={quality:settings(id).quality||'auto',group:settings(id).group.trim()}
   const n=display(wasActive?'查看下载版本':'选择下载版本','<div class="mdIntro"><strong>'+esc(x.n)+'</strong></div><p class="mdEmpty" role="status">正在核对片源，暂不会下载…</p>')
   try{
    let p=state.preview?.[id]
    const matched=()=>p?.quality===options.quality&&p?.group===options.group
    const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
    const deadline=Date.now()+510000
    for(let pass=0;pass<2;pass++){
     if(!p?.loading&&(refresh||!matched()||p.error)){
      if(sending&&sending!=='status')throw Error('正在处理其他操作，请稍后再试。')
      await run('preview',{id,...options})
      if(!active(n))return
      if(lastError)throw Error(lastError)
      p=state?.preview?.[id]
     }
     while(p?.loading){
      if(Date.now()>deadline)throw Error('片源核对超时，请稍后重试。')
      await wait(350)
      if(!active(n))return
      p=state?.preview?.[id]
     }
     if(matched())break
    }
    if(!matched()||p.error)throw Error(p?.error||'片源偏好已变化，请重新预览。')
    const lib=item(id),j=state.jobs[id]
    const used=new Set([...(lib?.disk||[]),...(lib?.episodes||[]).map(v=>v[0]),...(['stored','partial','running'].includes(j?.stage)?j?.progress?.done||[]:[])])
    const episodes=[...new Set(p.available||[])].filter(ep=>allowedEpisode(x,ep)&&!used.has(ep)&&(!movie||ep===1)).sort((a,b)=>a-b)
    if(!episodes.length)throw Error(p.available?.some(ep=>allowedEpisode(x,ep))?'已匹配的版本均已入库。':'暂时没有可用的版本。')
    if(forTask&&selected&&!episodes.includes(selected))throw Error('当前集号已不在片源列表中，请返回任务查看最新状态。')
    const current=j?.progress?.transfers?.find(t=>episodes.includes(t.ep))
    const ep=episodes.includes(selected)?selected:current?.ep||episodes[0]
    const task=wasActive||jobActive(j)
    const signature=prior&&selected===ep?prior.signature:transferState(id,ep).signature
    const result=await reviewRequest('versions',{id:String(id),ep,...options})
    if(!active(n))return
    if(!result){dialog.close();return}
    const items=(result.items||[]).filter(r=>r.versionId)
    if(!items.length)throw Error('本集未找到可选版本，请重新核对片源。')
    const chooser=movie?'':'<label class="mdPick">选择集号<select id="mdEpisode">'+episodes.map(v=>'<option value="'+v+'" '+(ep===v?'selected':'')+'>第 '+v+' 集'+(x.segment?' · '+partCode(x,v):'')+(p.alternatives?.[v]?' · '+p.alternatives[v]+' 个版本':'')+'</option>').join('')+'</select></label>'
    const cards=items.map((v,i)=>{
     const sub=v.external?['外挂字幕',(v.subtitle||'').replace(/^外挂(字幕)?/,'')].filter(Boolean).join(' · '):v.subtitle
     const flags=[v.resolution,v.hdr,v.sourceType,v.codec,v.bitrate,v.audio].filter(Boolean).join(' · ')
     return '<article class="mdVersion"><label class="mdChoice"><input type="radio" name="mdVersion" value="'+i+'"><span><span class="mdTop"><b class="mdCurrent" hidden>当前下载</b>'+(v.recommended?'<b>推荐</b>':'')+'<strong>'+esc(v.label||v.resolution||'版本 '+(i+1))+'</strong><em>'+size(v.size)+'</em></span>'+
      (flags?'<small>'+esc(flags)+'</small>':'')+'<span class="mdTags"><span>片源 '+esc(v.sourceNo||1)+'</span>'+(sub?'<span class="'+(v.external?'mdExternal':'')+'">'+esc(sub)+'</span>':'<span>字幕未知</span>')+
      (v.kind==='archive'?'<span class="mdPacked">压缩包</span>':'')+'</span><small class="mdFilename">'+esc(v.file)+'</small></span></label>'+
      '<div class="mdProbe"><small role="status"></small><button type="button" data-md="test" data-index="'+i+'" aria-label="测速第 '+(i+1)+' 个版本">测速</button></div></article>'
    }).join('')
    const body='<div class="mdIntro"><strong>'+esc(x.n)+'</strong><p>画质优先，测速不改变排序。测速结果保留 10 分钟，下载中不会自动换源。</p></div><p class="mdCaution" id="mdDestination" hidden></p>'+chooser+
     '<div class="mdChoices">'+cards+'</div>'
    display(task?'查看下载版本':'选择下载版本',body,'<small id="mdChoiceNote">请选择一个版本</small>'+button('close','取消')+button('submit',task?'手动换源':'下载此版本','mdPrimary'),{id,ep,items,movie,options,task,signature})
    loadTests(id,ep,items,result.speeds)
    updateVersionAccess()
   }catch(e){
    if(!active(n))return
    $('mdBody').innerHTML='<div class="mdIntro"><strong>'+esc(x.n)+'</strong></div>'
    showError(fail(e),()=>versions(id,selected,true,wasActive))
   }
  }
  function updateVersionAccess(){
   if(!dialog.open||locked||!view?.options)return
   const note=$('mdChoiceNote'),submit=dialog.querySelector('[data-md="submit"]')
   const {id,ep,task,signature,items}=view
   const check=destination(id),job=transferState(id,ep)
   let reason=''
   if(job.cancelling)reason='任务正在取消。'
   else if(job.switching)reason='正在换源，请等待本次申请完成。'
   else if(task&&(!job.active||signature!==job.signature))reason='下载任务或当前版本已变化，请重新打开版本列表。'
   else if(task&&!job.allowed)reason=job.stream?'当前任务暂时无法更换版本。':'该集未在下载，可查看版本和测速。'
   else if(!task&&job.active)reason='此作品已有下载任务，请从任务进度中选择手动换源。'
   else if(check?.blocked)reason=check.title+' · '+check.note
   else if(task&&!items.some(v=>v.versionId!==job.current))reason='没有其他可选版本。'
   const blocked=!!reason
   for(const r of dialog.querySelectorAll('[name="mdVersion"]')){
    const current=items[+r.value].versionId===job.current&&job.active
    const mark=r.parentElement.querySelector('.mdCurrent')
    mark.hidden=!current
    r.parentElement.closest('.mdVersion').classList.toggle('currentFile',current)
    if(current||blocked)r.checked=false
    r.disabled=blocked||current
   }
   const choice=dialog.querySelector('[name="mdVersion"]:checked')
   const v=choice&&items[+choice.value]
   $('mdDestination').hidden=!blocked
   $('mdDestination').textContent=reason
   note.textContent=blocked?'仅供查看':!v?task?'请选择其他版本':'请选择一个版本':v.kind==='archive'?'仅解压单视频包，不运行 EXE。':(view.movie?'影片':'第 '+ep+' 集')+' · '+size(v.size)
   submit.disabled=blocked||!v||dialog.querySelector('.mdChoices').inert
   submit.hidden=blocked
  }
  async function submitVersion(){
   const {id,ep,items,movie,options,task,signature}=view
   updateVersionAccess()
   const b=dialog.querySelector('[data-md="submit"]')
   const choice=dialog.querySelector('[name="mdVersion"]:checked')
   const v=choice&&items[+choice.value]
   if(!v||b.disabled||b.hidden)return
   const live=transferState(id,ep)
   if(task&&(!live.allowed||live.signature!==signature||v.versionId===live.current))return
   if(!task&&live.active)return
   const act=movie?'download':'episode'
   if(!checkDownload(act)){dialog.close();return}
   const n=serial
   if(task&&!confirm('确认将《'+titleFor(id)+'》'+(movie?'':'第 '+ep+' 集')+'切换到以下版本？\n'+v.file+'\n当前文件将从头下载，已完成的集数会保留，其他集不受影响。'))return
   b.disabled=true;b.textContent='正在提交…';busy(true)
   try{
    const data={id:String(id),...options,auto:false,versionId:v.versionId}
    if(!movie)data.ep=ep
    const reply=task?await reviewRequest('switchVersion',{id:String(id),ep,versionId:v.versionId,fromVersion:live.current,cancelId:live.token}):await reviewRequest(act,data)
    if(!active(n))return
    if(!reply){dialog.close();return}
    if(task){
     if(reply.ok!==true)throw Error(reply.message||'未确认换源申请，请核对任务状态。')
     switchRequests.set(live.ref,{signature,until:Date.now()+15000})
     dialog.close();repaint()
     toast('已提交换源申请，等待 NAS 处理')
     return
    }
    if(reply.jobs?.[id]?.stage==='version_missing')throw Error(output.version_missing)
    dialog.close()
    toast((movie?'已提交影片':'已提交第 '+ep+' 集')+' · '+size(v.size))
   }catch(e){
    if(!active(n))return
    dialog.querySelector('.mdChoices').inert=true
    b.textContent='未提交'
    showError(fail(e),()=>versions(id,ep,true,task))
   }finally{
    if(dialog.open)busy(false);else locked=false
    run('status')
   }
  }
  dialog.addEventListener('keydown',e=>e.stopPropagation())
  dialog.oncancel=e=>{if(locked)e.preventDefault()}
  dialog.onclose=()=>{
   if(dialog.open)return
   serial++;locked=false;view=null;retry=null;sessionKey=''
   clearTimeout(testExpiry)
   dialog.replaceChildren()
  }
  dialog.oninput=e=>{
   const t=e.target
   if(!view?.purge||locked||t.id!=='mdPurgeText')return
   dialog.querySelector('[data-md="apply"]').disabled=t.disabled||t.value!=='永久删除'||!canManage()||key!==sessionKey
  }
  dialog.onchange=e=>{
   if(locked||key!==sessionKey)return
   const t=e.target
   if(t.id==='mdConsent')dialog.querySelector('[data-md="apply"]').disabled=t.disabled||!t.checked
   if(t.id==='mdSeason')entry(view.id,+t.value)
   if(t.id==='mdEpisode')versions(view.id,+t.value,false,view.task)
   if(t.name==='mdVersion')updateVersionAccess()
  }
  dialog.onclick=e=>{
   const b=e.target.closest('[data-md]')
   if(!b||locked||b.disabled)return
   const d=b.dataset
   if(d.md==='close'||key!==sessionKey){dialog.close();return}
   if(d.md==='retry')retry?.()
   if(d.md==='list')list()
   if(d.md==='episode')preview(view.id,+d.num,view.sn)
   if(d.md==='apply')apply()
   if(d.md==='restore'&&canManage())verify(view.items[+d.index])
   if(d.md==='purge')purgePreview(view.items[+d.index])
   if(d.md==='test'){
    const v=view.items?.[+d.index]
    if(v?.size>=96*1024*1024)probe(view.id,view.ep,v.versionId)
   }
   if(d.md==='submit')submitVersion()
  }
  window.addEventListener('pagehide',()=>{clearTests();if(dialog.open)dialog.close()})
  window.addEventListener('popstate',()=>{if(dialog.open&&!locked)dialog.close()})
  window.addEventListener('storage',e=>{if(['fanyu.access','fanyu.signedout'].includes(e.key)){clearTests();if(dialog.open)dialog.close()}})
  return {control,entry,list,trashIcon,versions,updateVersionAccess}
 }
 const prefs={}
 const settings=id=>prefs[id]||(prefs[id]={quality:'auto',group:'',auto:false})
 const size=b=>b>=1e9?(b/1e9).toFixed(2)+' GB':(b/1e6).toFixed(1)+' MB'
 const speed=r=>r>=1e6?(r/1e6).toFixed(1)+' MB/s':Math.round((r||0)/1000)+' KB/s'
 const duration=s=>s>=3600?Math.floor(s/3600)+' 小时 '+Math.floor(s/60%60)+' 分':s>=60?Math.floor(s/60)+' 分 '+s%60+' 秒':s+' 秒'
 const short=ns=>{
  let a=[];for(let n of ns){let v=a.at(-1);if(v&&v[1]+1===n)v[1]=n;else a.push([n,n])}
  return a.map(([x,y])=>x===y?x:x+'–'+y).join('、')
 }
 const movieDestinations={
  ready:['NAS 目录可用','目标目录已通过检查。'],
  video:['目标目录已有视频','请先核对本地视频，番屿不会覆盖已有文件。'],
  unsafe:['目标目录异常','请检查 NAS 电影目录的路径和类型。'],
  unwritable:['目标目录不可写','请检查 NAS 电影目录的写入权限。']
 }
 const priorConflict=j=>['conflict','movie_conflict','unsafe_directory'].includes(j?.stage)
 function destination(id){
  const result=state?.movieChecks?.[id]
  if(!result||!Object.hasOwn(movieDestinations,result.status))return null
  const [title,defaultNote]=movieDestinations[result.status]
  return {blocked:result.status!=='ready',title,note:result.message||defaultNote}
 }
 function progress(j,id){
  const prior=priorConflict(j),check=destination(id)
  if(prior&&item(id)?.movie)return '<div class="dlLive movieNotice"><strong>影片已入库</strong></div>'
  if(!prior&&(!check||item(id)||pending(j)&&j?.stage!=='owned'||j?.stage==='library'))return transferProgress(j,id)
  const retry=prior||j?.stage==='owned'&&!!check
  const title=check&&!check.blocked?'本地检查通过':check?.title||output[j.stage]
  let note=check?.note||'请重新预览片源并核对 NAS 目录。'
  if(retry&&check&&!check.blocked&&!state.error&&!state.blocked[id]&&state.downloads!==false){
   note+=state.preview?.[id]?.available?.length===0?' 找到片源后可手动重新下载。':' 可在作品详情中手动重新下载。'
  }
  const notice='<div class="dlLive movieNotice'+(check?.blocked?' blocked':'')+'"><strong>'+esc(prior?'上次下载未完成 · '+title:title)+'</strong><small>'+esc(note)+'</small></div>'
  return (retry?'':transferProgress(j,id))+notice
 }
 function transferProgress(j,id){
  if(!j)return ''
  if(j.progress?.items?.length)return episodeProgress(j,id)
  const doneList=j.progress?.done||[]
  if(j.stage==='cancelled'||stopping(id,j))return '<div class="dlLive stoppedTask" role="status"><strong>'+(j.stage==='cancelled'?'已取消':'正在取消…')+'</strong><small>'+(doneList.length?'已保留第 '+esc(short(doneList))+' 集 · ':'')+'不会自动重试</small></div>'
  const v=j.progress||{},r=v.rate||0,b=v.bytes||0,t=v.total||0,a=v.active||[],live=j.stage==='running',done=v.done||[]
  const pct=t?Math.min(100,100*b/t):0
  const stage=live?(output[v.stage]||'核对任务中'):output[j.stage]||'待核对'
  const follow=j.auto?'<span class="tagFollow">自动追更 · 每 2 小时</span>':''
  let text=live&&a.length?' · 第 '+a.join('、')+' 集':''
  if(j.stage==='queued')text=' · 等待空闲下载位'
  let info='<div class="dlHeader"><strong>'+esc(stage+text)+'</strong>'+follow+'<div class="taskControls">'+(live?'<b>'+speed(r)+'</b>':'')+stopControl(id,j)+'</div></div>'
  if(t&&live){
   info+='<progress max="100" value="'+pct+'"></progress><div class="dlMeta"><span>'+pct.toFixed(1)+'% · '+size(b)+' / '+size(t)+'</span><span>'+(v.connections?v.connections+' 路 · ':'')+(r>0&&t>b?'约剩 '+duration(Math.ceil((t-b)/r)):'已完成 '+done.length+' / '+(v.goal?.length||'—'))+'</span></div>'
  }
  info+=transferRows(j,id)
  if(v.absent?.length)info+='<small>上次未找到第 '+short(v.absent)+' 集的可用片源</small>'
  const switched=Object.keys(v.switched||{}).map(Number)
  if(switched.length)info+='<small>已切换片源 · 第 '+short(switched)+' 集</small>'
  if(v.unpacked?.length)info+='<small>解压与视频校验通过 · 第 '+short([...v.unpacked].sort((a,b)=>a-b))+' 集</small>'
  const rejected=Object.keys(v.issues||{}).filter(k=>v.issues[k]==='archive').map(Number)
  if(rejected.length)info+='<small class="actionError">第 '+short(rejected)+' 集压缩包未通过校验，请检查密码或更换片源。</small>'
  if(v.failed?.length)info+='<small>第 '+short(v.failed)+' 集未完成，可单独重试</small>'
  if(j.stage==='stored')info+='<small>文件已写入，等待 Jellyfin 索引</small>'
  if(j.startup!=null)info+='<small>开始传输用时 '+duration(j.startup)+(j.indexed!=null?' · 写入后 '+duration(j.indexed)+' 确认入库':'')+'</small>'
  return '<div class="dlLive">'+info+'</div>'
 }
const editing=new Set(),drafts=new Map()
 const health={ok:'已匹配',expired:'分享失效',unavailable:'暂时无法访问',mismatch:'未匹配到本作品或季号',blocked:'已暂停'}
 const waitLabel={waiting:'等待补源',checking:'正在检查',paused:'已暂停',unavailable:'检查未完成',expired:'分享失效',ready:'发现新候选',need_new:'等待新版本',queued:'已提交补集',blocked:'暂时无法补集'}
 function waiting(id,w){
  const stage=w.paused?'已暂停':waitLabel[w.status]||'等待补源'
  const act=(a,t)=>'<button class="textbtn" data-wait="'+a+'" data-id="'+id+'">'+t+'</button>'
  const x=byid.get(+id)
  if(x?.segment||x?.infoOnly)return '<div class="waitBar"><b>原有等待任务</b>'+act('waitStop','取消等待')+'</div>'
  if(x?.auditOnly||x?.audit)return '<div class="waitBar"><b>已核对片源</b><small>仅支持手动下载，不再自动补源。</small>'+(!x.auditOnly?act('waitStop','取消等待'):'')+'</div>'
  const next=w.paused?'':w.next>state.now?' · 约 '+Math.ceil((w.next-state.now)/60)+' 分钟后检查':' · 即将检查'
  return '<div class="waitBar"><div><b>'+esc(stage)+'</b> <span>第 '+esc(short(w.episodes))+' 集</span></div><small>'+(w.auto?'有源自动补齐':'只检查，不下载')+next+'</small><div class="srcActions">'+act('waitAuto',w.auto?'改为只检查':'开启自动补齐')+act(w.paused?'waitResume':'waitPause',w.paused?'恢复检查':'暂停检查')+act('waitStop','取消等待')+'</div></div>'
 }
 function sources(x,p,film,busy,missing){
  const id=String(x.id),w=state.waiting?.[id],extra=state.backups?.[id]||[],info=state.preview?.[id]
  const report=info?.sources||[]
  const noSource=!!p?.available&&(film?!p.available.length:missing.length?missing.some(n=>!p.available.includes(n)):!item(id)&&x.st==='FINISHED'&&x.ep>p.available.length)
  let html='<div class="srcBox">'
  if(p?.available){
   const here=item(id),completed=state.jobs[id]?.progress
   const existing=new Set([...(here?.disk||[]),...(here?.episodes||[]).map(r=>r[0]),...(['stored','partial','running'].includes(state.jobs[id]?.stage)?completed?.done||[]:[])])
   const pending=p.available.filter(n=>!existing.has(n))
   const arc=pending.filter(n=>p.archiveEpisodes?.includes(n)),direct=pending.filter(n=>!arc.includes(n))
   const versions=pending.filter(n=>p.alternatives?.[n]>1).length
   const external=pending.filter(n=>p.externalEpisodes?.includes(n))
   const estimate=p.episodeSizes?pending.reduce((sum,n)=>sum+(p.episodeSizes[n]||0),0):p.size
   if(p.available.length)html+='<div class="srcFacts">'+(direct.length?'<span class="direct">视频文件 · 无需解压'+(film?'':' · 第 '+esc(short(direct))+' 集')+'</span>':'')+(arc.length?'<span class="packed">压缩包 · 需解压验证'+(film?'':' · 第 '+esc(short(arc))+' 集')+'</span>':'')+'</div><small class="pvText">'+(film?'':'已匹配 '+p.available.length+' 集 · ')+'预计新增 '+size(estimate)+(versions?(film?' · 可手动选择版本':' · '+versions+' 集有备选'):'')+'</small>'
   else html+='<small class="actionError">'+esc(health[p.sourceState]||'当前无可用片源')+'</small>'
   if(external.length)html+='<small class="mdSidecar">已匹配外挂字幕'+(film?'':' · 第 '+esc(short(external))+' 集')+'</small>'
   if(arc.length)html+='<small>压缩包只经 7-Zip 提取并校验视频，不运行 EXE。校验失败后可手动选择其他版本。</small>'
   if(p.releases?.length)html+='<small class="releaseNames">'+esc(p.releases.join(' / '))+'</small>'
  }
  if(limited(x)||x.verifiedExtra||x.manualConfirmed)return p?.available?html+'</div>':''
  if(!busy||extra.length||report.length){
   const expanded=editing.has(id)
   html+='<div class="srcActions">'+(!busy?'<button class="textbtn" data-edit-source="'+id+'" aria-expanded="'+expanded+'">'+(expanded?'收起添加框':'＋ 添加备用片源')+'</button>':'')
   if(!x.audit&&!w&&noSource&&!busy)html+='<button class="textbtn" data-wait="waitStart" data-id="'+id+'">等待补源（只检查）</button>'
   html+='</div>'
   if(expanded&&!busy)html+='<div class="srcForm"><input type="text" id="sourceURL" data-source-input="'+id+'" autocomplete="off" spellcheck="false" aria-label="夸克分享链接" placeholder="粘贴夸克分享链接或分享文字" maxlength="1200" value="'+esc(drafts.get(id)||'')+'"><button class="nasBtn" data-add-source="'+id+'">添加并核对</button></div><small>仅绑定当前'+(film?'影片':'季度')+'，最多 6 条。核对链接不发起下载。</small>'
   const rows=report.filter(r=>!r.extra)
   for(const key of extra)rows.push(report.find(r=>r.ref===key)||{ref:key,extra:true})
   if(extra.length||rows.length>1||rows.some(r=>r.status!=='ok')){
    let i=0,j=0
    for(const r of rows){
     const name=r.extra?'备用源 '+(++i):'默认源'+(rows.filter(a=>!a.extra).length>1?' '+(++j):'')
     const result=r.status==='ok'?(film?'影片已匹配':'第 '+short(r.episodes)+' 集'):(health[r.status]|| (info?.loading?'核对中':'待核对'))
     html+='<div class="srcRow"><b>'+name+'</b><small>'+esc(result)+'</small>'+(r.extra&&!busy?'<button class="textbtn" data-remove-source="'+esc(r.ref)+'" data-id="'+id+'">移除</button>':'')+'</div>'
    }
   }
  }
  if(w)html+=waiting(id,w)
  return html+'</div>'
 }
 function addSource(id){
  const input=$('sourceURL'),text=input?.value.trim()||''
  const match=text.match(/https:\/\/pan\.quark\.cn\/s\/[A-Za-z0-9]{12}(?![A-Za-z0-9])\/?(?:\?pwd=[A-Za-z0-9]{4,12})?(?:#\/list\/share\/[A-Za-z0-9_-]{1,64})?/)
  if(!match)return episodeError('请粘贴有效的夸克分享链接')
  let url=match[0]
  const pass=text.match(/(?:提取码|访问码)[：:\s]+([a-zA-Z0-9]{4,12})\b/)
  if(pass&&!url.includes('?pwd='))url=url.replace(/(?=#|$)/,'?pwd='+pass[1])
  input.blur()
  const pref=settings(id)
  const data={id,url,quality:pref.quality,group:pref.group}
  if(new TextEncoder().encode(JSON.stringify({action:'sourceAdd',...data})).length>300)delete data.group
  run('sourceAdd',data)
 }

 function episodes(x,l,p,j,ok){
  if(catalogMovie(x)||!limited(x)&&(l?.movie||x.verifiedExtra&&!l?.episodes?.length))return ''
  const confirmed=x.manualConfirmed?new Set(x.manualEpisodes||[]):null
  const audited=limited(x)?new Set((x.coverage||[]).filter(n=>allowedEpisode(x,n))):null
  const map=new Map((l?.episodes||[]).map(r=>[r[0],r])),nas=new Set(l?.disk||[]),gaps=new Set((l?.missing||[]).filter(n=>!confirmed||confirmed.has(n))),avail=new Set(p?.available||[])
  const v=j?.progress||{},sending=new Set(j?.stage==='running'?v.active:[])
  const units=new Map((v.items||[]).map(a=>[a.ep,a]))
  const reserved=new Set([...(v.queued||[]),...(j?.stage==='queued'&&!v.items&&j.ep?[j.ep]:[])])
  for(let n of v.done||[])if(['stored','partial','running','checking','cancelled'].includes(j?.stage))nas.add(n)
  const count=x.segment?Math.min(x.ep||0,3000):Math.min(3000,Math.max(l?.planned||x.ep||0,0,...(confirmed||[]),...map.keys(),...nas,...avail,...units.keys(),...(audited||[])))
  if(!count)return ''
  let html='',failed=new Set([...(v.failed||[]),...(v.absent||[])])
  const review=!!l?.mixed,packed=new Set(p?.archiveEpisodes||[]),wait=state.waiting?.[x.id],expired=p?.sourceState==='expired'||(!p&&j?.stage==='expired')
  const pendingSource=new Set(wait?.episodes||[])
  for(let n=1;n<=count;n++){
   if(confirmed&&!confirmed.has(n))continue
   let e=map.get(n),label='',cls='',play=false
   if(e){label=e[2]?'已看':e[3]?e[3]+'%':'已入库';cls=e[2]?'played':e[3]?'watching':'in'}
   else if(nas.has(n)){label='待索引';cls='stored'}
   else if(taps.has(x.id+'-'+n)){label='提交中';cls='loading'}
   else if((reserved.has(n)||sending.has(n))&&stopping(x.id,j,units.get(n))){label='取消中';cls='waiting'}
   else if(reserved.has(n)){label='排队中';cls='waiting'}
   else if(sending.has(n)){
    const u=units.get(n)
    label=u?.phase==='verifying'?'校验中':u?.phase==='saving'?'转存中':u?.total&&u.bytes?'↓ '+Math.min(99,Math.floor(100*u.bytes/u.total))+'%':u?.phase==='probing'?'核对中':'下载中'
    cls='loading'
   }
   else if(x.segment&&(x.infoOnly||!partRange(x))){label='待核对'}
   else if(audited&&!audited.has(n)){cls='expired';label=x.segment?'未匹配':'未核对'}
   else if(x.manualUnavailable||confirmed&&x.coverage&&!x.coverage.includes(n)){cls='expired';label='缺源'}
   else if(review){label='待核对'}
   else if(audited&&!p?.available){label='有片源';cls='direct';play=ok}
   else if(audited&&!avail.has(n)){label=expired?'源失效':'源暂缺';cls='expired'}
   else if(avail.has(n)){
    cls=packed.has(n)?'packed':'direct'
    label=packed.has(n)?'压缩包':'可下载'
    play=ok
   }
   else if((p?.available||pendingSource.has(n))&&(failed.has(n)||gaps.has(n)||pendingSource.has(n)||x.st==='FINISHED')){
    if(expired){cls='expired';label='源失效'}
    else if(p?.sourceState==='unavailable'){cls='gap';label='待核对';play=ok}
    else{cls='waitSource';label=pendingSource.has(n)?(wait.paused?'已暂停':'等补源'):'源暂缺'}
   }
   else if(failed.has(n)||gaps.has(n)){
    label=failed.has(n)?'重试':gaps.has(n)?'缺集':'可下载';cls=gaps.has(n)||failed.has(n)?'gap':'get'
    if(p?.available&&!avail.has(n))label='源暂缺'
    else play=ok
   }
   else if(x.st==='FINISHED'){label='未入库';play=ok}
   else label=x.st==='LOCAL'?'未收录':'待更新'
   const detail=['第 '+n+' 集',partCode(x,n),label,!e&&p?.externalEpisodes?.includes(n)?'匹配外挂字幕':'',cls==='packed'?'压缩包待验证':'',!e&&p?.alternatives?.[n]?p.alternatives[n]+' 个候选':'',e&&!x.segment&&e[1]!==n?'文件 E'+e[1]:'',e?.[4],play?'点击下载本集':''].filter(Boolean).join(' · ')
   html+='<button class="epCell '+cls+'" title="'+esc(detail)+'" aria-label="'+esc(detail)+'" ' + (e&&watch?'data-view="'+x.id+'" data-ve="'+n+'"':play?'data-episode="'+n+'" data-id="'+x.id+'"':'disabled')+'><b>'+(e&&watch?watch.svg('play'):'')+String(n).padStart(2,'0')+'</b><span>'+label+'</span></button>'
  }
  const unmatched=x.segment&&!x.infoOnly&&partRange(x)?Array.from({length:count},(_,i)=>i+1).filter(n=>!audited.has(n)):[]
  const hint=x.segment?(review?'两套集号混用，需核对':x.infoOnly||!partRange(x)?'':'已匹配 '+audited.size+' / '+count+' 集'):audited?'有片源 '+audited.size+(x.ep?' / '+x.ep:'')+' 集':confirmed?'手动收录 '+confirmed.size+' 集':review?'两套集号混用，已暂停自动补集':gaps.size?'缺 '+gaps.size+' 集 · '+short([...gaps]):l&&x.st==='FINISHED'&&map.size>=count?'本季已齐':x.st==='RELEASING'?'连载中 · 未更新集不计缺集':''
  return '<section class="epSheet"><div class="dlHeader"><span class="epHeading"><b>'+(map.size&&watch?'选集播放 · 分集入库':'分集入库')+'</b>'+mediaDesk.control(x.id)+'</span><small>'+esc(hint)+'</small></div><div class="epGrid">'+html+'</div>'+(x.segment?(unmatched.length&&audited.size?'<small>第 '+short(unmatched)+' 集未匹配，暂不可下载。</small>':''):ok&&audited?'<small>点击有片源的分集即可下载。未核对的分集暂不可选。</small>':ok?'<small>带播放图标的分集可直接观看。点选缺集会提交下载，同时下载 2 集。</small>':'')+'</section>'
 }
 function actions(x){
  if(!state)return '<button class="markBtn" data-account="connect">'+icon('library')+'连接个人片库，查看进度或下载</button>'+partMap(x)
  const id=x.id,l=item(id),job=state.jobs[id],reason=sourceBlock(x)||(x.auditOnly&&!x.coverage?.length?'暂无已核对片源':x.manualUnavailable?'手动收录的片源已不可用，暂停下载':state.blocked[id]),follow=state.following.includes(String(id)),pref=settings(id)
  const film=catalogMovie(x)||!limited(x)&&(x.verifiedExtra||l?.movie)
  const pv=state.preview?.[id],preview=pv?.loading||pv?.quality===pref.quality&&pv?.group===pref.group.trim()?pv:null
  const p=limited(x)&&preview?.available?{...preview,available:preview.available.filter(n=>allowedEpisode(x,n))}:preview
  const busy=['queued','running'].includes(job?.stage)
  const singles=job?.mode==='episode'&&!!job.progress?.items
  const local=destination(id)
  const previewable=state.downloads&&state.time&&!(reason||state.error||film&&(l||job?.stage==='stored'))
  const ready=previewable&&!local?.blocked
  const ok=ready&&!busy,selectable=ok||ready&&busy&&singles&&!stopping(id,job)
  const missing=(l?.missing||[]).filter(n=>(!x.manualConfirmed||x.manualEpisodes?.includes(n))&&!(['stored','partial'].includes(job?.stage)&&job?.progress?.done?.includes(n)))
  let label=l?(film?'Jellyfin · '+(l.done?'已看过':l.start?'正在看':'已入库'):'Jellyfin · 已入库 '+l.total+' 集，已看 '+l.count+' 集'+(x.manualConfirmed?'，手动收录 '+x.manualEpisodes.length+' 集':x.segment?'，本篇共 '+x.ep+' 集':l.planned?'，本季共 '+l.planned+' 集':'')):''
  if(reason&&(!l||!film||x.manualUnavailable))label+=(label?' · ':'')+reason
  if(follow)label+=' · 夸克追更中'
  if(manual(id))label+=' · 手动标记看过'
  if(!label)label=state.error||(x.manualConfirmed?'仅下载已确认的文件':x.verifiedExtra?'仅下载当前'+x.kind+'，不含同系列其他作品':film||x.segment?'':'点选即提交，可连续选择多集')
  let button='',options=''
  const available=p?.available||(x.segment?x.coverage?.filter(n=>allowedEpisode(x,n)):x.manualConfirmed||x.auditOnly?x.coverage:null)
  const fill=available?missing.filter(n=>available.includes(n)).length:missing.length
  if(limited(x)){
   const seen=new Set([...(l?.episodes||[]).map(r=>r[0]),...(l?.disk||[]),...(['stored','partial'].includes(job?.stage)?job.progress?.done||[]:[])])
   const can=(available||[]).filter(n=>!seen.has(n)&&(!film||n===1)&&(!l||missing.includes(n)))
   if(ok&&!l?.mixed&&can.length){
    const action=l?'repair':'download'
    button='<button type="button" class="nasBtn" data-'+action+'="'+id+'">'+icon('download')+(film?'下载影片':(l?'补集':x.segment?(can.length===x.ep?'下载整篇':'下载已匹配'):'下载')+' · '+can.length+' 集')+'</button>'
   }
   if(ok&&!can.length&&(!l||missing.length))label+=(label?' · ':'')+(x.segment?'当前没有可下载的新集数':'暂无可下载的核对片源')
  }
  else if(ok&&(x.audit||x.manualConfirmed)&&missing.length&&!fill)label+=' · 所选文件暂不可用'
  else if(ok&&missing.length&&!fill)button=state.waiting?.[id]?'<button class="markBtn" data-account="sources">查看等待列表</button>':'<button class="nasBtn" data-wait="waitStart" data-id="'+id+'" data-auto="yes">等源并自动补齐</button>'
  else if(ok&&missing.length)button='<button class="nasBtn" data-repair="'+id+'">'+icon('download')+(fill===missing.length?'一键补齐 '+fill:x.audit||x.manualConfirmed?'下载可用的 '+fill:'补 '+fill+' 集，等 '+(missing.length-fill))+' 集</button>'
  else if(ok&&!follow&&(!l||!film&&x.st==='RELEASING'))button='<button class="nasBtn" data-download="'+id+'">'+icon('download')+((priorConflict(job)||job?.stage==='owned')&&local?'重新下载':x.verifiedExtra?'下载'+esc(x.kind):l?'下载更新':pref.auto?'下载并追更':'下载到 NAS')+'</button>'
  if(busy&&singles)button='<span class="markBtn singleActive">'+icon('download')+(stopping(id,job)?'正在取消':'已选 '+((job.progress.active?.length||0)+(job.progress.queued?.length||0))+' 集')+'</span>'

  if(!x.auditOnly&&job?.auto)button+='<button class="markBtn" data-unfollow="'+id+'">停止追更</button>'
  if((selectable&&(button||limited(x)&&p?.available||!film&&x.st==='RELEASING'))||(previewable&&!busy&&local?.blocked)){
   const followBox=!limited(x)&&!x.audit&&!busy&&!film&&x.st==='RELEASING'&&!follow&&!job?.auto&&!missing.length?'<label><input type="checkbox" data-pref="auto" '+(pref.auto?'checked':'')+'> 自动追更</label>':''
   options='<div class="dlOpts"><select aria-label="画质偏好" data-pref="quality">'+[['auto','自动 · 画质优先'],['1080','1080p 优先'],['4k','4K 优先']].map(([a,b])=>'<option value="'+a+'" '+(pref.quality===a?'selected':'')+'>'+b+'</option>').join('')+'</select><input type="text" aria-label="偏好字幕组" data-pref="group" maxlength="32" placeholder="偏好字幕组（可选）" value="'+esc(pref.group)+'">'+followBox+'<button class="textbtn" data-preview="'+id+'" '+(p?.loading?'disabled':'')+'>'+(p?.loading?'正在核对片源…':'预览片源')+'</button><button type="button" class="textbtn mdVersionLink" data-versions="'+id+'">查看版本'+icon('right')+'</button></div>'
  }
  if(state.downloads&&!reason&&(!film||!l)&&(button||local?.blocked||!film||state.waiting?.[id]))options+=sources(x,p,film,busy,missing)
  if(ok&&!x.audit&&!limited(x)&&!x.manualConfirmed&&!film&&missing.length&&(!p?.available||fill<missing.length)&&!state.waiting?.[id])options+='<small>提交补集后，缺源集数每 2 小时自动复查，有源时补齐。可在等待补源中暂停。</small>'
  if(p?.error)options+='<small>'+esc(p.error)+'</small>'
  return '<div class="actionline">'+(watch?.startButton(id,l)||'')+markBtn(id)+button+(l?.movie?mediaDesk.control(id):'')+'<button class="queueLink textbtn" data-account="jobs">下载任务'+icon('right')+'</button></div>'+partMap(x)+(label?'<small>'+esc(label)+'</small>':'')+(singles?'':progress(job,id))+options+episodes(x,l,p,job,selectable)+(singles?progress(job,id):'')
 }

 function profile(x){cur=x;let el=$('personal')
  if(!el){el=document.createElement('div');el.id='personal';document.querySelector('.profile').after(el)}
  el.dataset.profileId=x.id
  if(!el.contains(document.activeElement)||!document.activeElement.matches('[data-pref],[data-source-input]')){
   const old=el.querySelector('.epGrid')?.scrollTop||0
   el.innerHTML=actions(x)
   if(el.querySelector('.epGrid'))el.querySelector('.epGrid').scrollTop=old
  }
  paint()
 }
 const titleFor=k=>byid.get(Number(k))?.n||filmById.get(String(k))?.n||'未知条目'
// Same-document routes work on both existing NAS entrances, including direct links.
 const root=document.querySelector('body > main.wrap'),mast=document.querySelector('body > .mast')
 const page=document.createElement('main')
 page.id='minePage';page.hidden=true;page.className='wrap';page.tabIndex=-1
 root.after(page)
 const groupsText={own:'已入库',start:'在看',watched:'看过',films:'全部电影',manual:'手动标记',gaps:'缺集',sources:'等待补源',jobs:'下载任务'}
 const mediaKey=/^(?:\d{1,12}|[ms][a-f0-9]{18})$/
 const homeTitle=document.title
 let scene='home',pendingView=null,routed=null,returnY=null
 let routeNo=0
 function parseView(){
  const hash=location.hash
  const m=hash.match(/^#\/watch\/(\d{1,12}|[ms][a-f0-9]{18})(?:\/(-1|\d{1,5})\/(-1|\d{1,5}))?$/)
  if(m)return {name:'watch',k:m[1],sn:+(m[2]??-1),ep:+(m[3]??-1)}
  if(/^#\/library(?:\/|$)/.test(hash)){
   const tab=hash.split('/')[2]
   return {name:'library',tab:Object.hasOwn(groupsText,tab)?tab:'own'}
  }
  return {name:'home',section:hash==='#/saved'?'saved':hash==='#/history'?'history':hash==='#/picks'?'picks':'all'}
 }
 const addr=h=>location.pathname+location.search+h
 const viewPath=(k,ep,sn)=>'#/watch/'+k+'/'+sn+'/'+ep
 function remember(){
  const stateData={...history.state,fy:true,fyY:window.scrollY}
  if(panel)stateData.mine={q,order:mineOrder,limit:mineLimit}
  if($('dialog').open&&cur){
   stateData.sheet={data:cur.id,tab:document.querySelector('#detail .tabline .current')?.dataset.tab||0,y:$('detail').scrollTop,epY:document.querySelector('#detail .epGrid')?.scrollTop||0}
  }else delete stateData.sheet
  history.replaceState(stateData,'',location.href)
 }
 function goPage(hash,replace=false){
  if(replace){
   history.replaceState({...history.state,fyY:0,mine:null,sheet:null},'',addr(hash))
  }else{
   remember()
   history.pushState({fy:true,inside:true,fyY:0},'',addr(hash))
  }
  route(false)
 }
 function leaveWatch(){
  if(scene!=='watch')return
  if(history.state?.inside)history.back()
  else goPage('#/library/own',true)
 }
 function toWatch(k,ep=-1,sn=-1){
  if(mediaKey.test(String(k)))goPage(viewPath(k,ep,sn),scene==='watch')
 }
 function onResolve(r){
  if(scene!=='watch')return
  const hash=viewPath(r.k,r.ep,r.sn)
  routed=hash
  if(hash!==location.hash)history.replaceState(history.state,'',addr(hash))
  document.title=(byid.get(+r.k)?.n||r.title)+(r.movie?'':' · 第 '+r.ep+' 集')+' · 番屿'
 }
 function mine(mode='own'){
  const tab=Object.hasOwn(groupsText,mode)?mode:'own'
  goPage('#/library/'+tab,scene==='library')
 }
 function catalogPage(name){
  const hash=name==='all'?'':'#/'+name
  if(scene==='home'&&getSection()===name){navigate(name);return}
  goPage(hash)
 }
 function restoreScroll(){
  if(returnY==null)return
  const y=returnY;returnY=null
  const token=routeNo
  requestAnimationFrame(()=>{if(token===routeNo)window.scrollTo(0,y)})
 }
 function loadedPages(){
  if(pendingView&&state&&key&&scene==='watch'){
   const p=pendingView;pendingView=null
   watch.open(p.k,p.ep,p.sn)
  }
  if(panel){
   if(!page.firstChild||!!$('mineList')!==!!state)drawPage()
   else if(state)update()
   else if($('loginWarning'))$('loginWarning').textContent=lastError
  }
 }
 function route(pop){
  const p=parseView(),prev=scene
  if(pop&&routed===location.hash&&scene===p.name)return
  routeNo++;routed=location.hash
  pendingView=null
  if(p.name==='watch'&&$('syncLog')?.open)$('syncLog').close()
  if($('dialog').open)$('dialog').close()
  if(prev==='watch'&&p.name!=='watch')watch?.close()
  scene=p.name
  panel=scene==='library'
  document.body.dataset.scene=scene
  mast.hidden=scene==='watch';root.hidden=scene!=='home';page.hidden=!panel
  if(!panel){stopImages();page.replaceChildren();listStamp=''}
  if(scene!=='watch'&&$('watchDeck'))$('watchDeck').hidden=true
  const prior=history.state||{}
  returnY=pop?prior.fyY||0:0
  if(scene!=='watch')document.title=panel?'我的片库 · 番屿':homeTitle
  if(scene==='watch'){
   window.scrollTo(0,0)
   pendingView=p
   watch.loading(p.k)
   if(!key){pendingView=null;goPage('#/library/own',true);return}
   loadedPages()
   if(!state&&!sending)run('status')
   return
  }
  if(panel){
   active=p.tab
   const ui=pop?prior.mine:null
   q=typeof ui?.q==='string'?ui.q:''
   mineOrder=ui?.order||'recent';mineLimit=ui?.limit||pageSize
   if(prev!=='library'||!$('mineList'))drawPage()
   else{
    $('mineQ').value=q;$('mineOrder').value=mineOrder;update()
   }
   if(key&&!sending&&prev!=='library')run('status')
   if(!pop)page.focus({preventScroll:true})
  }else{
   if(getSection()!==p.section)navigate(p.section)
   else if(!pop&&prev!=='home')navigate(p.section)
   else render(false)
  }
  for(const b of $('nav').querySelectorAll('button')){
   const yes=panel?b.id==='account':b.dataset.page===getSection()
   b.classList.toggle('current',yes)
   if(yes)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')
  }
  if(!panel||state)restoreScroll()
  if(pop&&prior.sheet&&byid.has(prior.sheet.data)){
   const token=routeNo,from=prior.sheet
   setTimeout(()=>{
    if(token!==routeNo||$('dialog').open)return
    show(from.data,true)
    if(+from.tab)document.querySelector('#detail [data-tab="'+Number(from.tab)+'"]')?.click()
    $('detail').scrollTop=from.y
    const list=document.querySelector('#detail .epGrid');if(list)list.scrollTop=from.epY
   },30)
  }
 }
 function startPages(){
  history.scrollRestoration='manual'
  history.replaceState({...history.state,fy:true},'',location.href)
  window.addEventListener('popstate',()=>route(true))
  window.addEventListener('hashchange',()=>{if(routed!==location.hash)route(true)})
  window.addEventListener('pageshow',e=>{if(e.persisted&&!remote){routed=null;route(true)}})
  route(true)
 }

const pageSize=36
 let mineLimit=pageSize,mineOrder='recent',listStamp='',lastTabs='',filmById=new Map()
 const glyphs={
  own:'M3 4h4v16H3zM10 4h4v16h-4zM16 5l4-1 3 15-4 1z',
  start:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M10 8l6 4-6 4z',
  watched:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',
  films:'M3 4h18v16H3zM7 4v16M17 4v16M3 9h4m10 0h4M3 15h4m10 0h4',
  manual:'M5 4h14v17l-7-4-7 4zM9 10l2 2 4-4',
  gaps:'M3 5h18v14H3zM7 9h3m4 0h3M7 15h3m4 0h3',
  sources:'M20 7l-5 5m-6 3-3 3M11 6l2-2a5 5 0 0 1 7 7l-2 2M13 18l-2 2a5 5 0 0 1-7-7l2-2M8 16l8-8',
  jobs:'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  sync:'M20 9a8 8 0 0 0-14-3L3 9m0-5v5h5m-4 6a8 8 0 0 0 14 3l3-3m0 5v-5h-5',
  log:'M3 12a9 9 0 1 1 2 6M3 5v7h6M12 7v5l4 2',
  exit:'M10 4H4v16h6M9 12h12m-5-5 5 5-5 5',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  list:'M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11'
 }
 const symbol=k=>'<svg viewBox="0 0 24 24" aria-hidden="true" class="icon"><path d="'+glyphs[k]+'"/></svg>'
 let styleMode='grid'
 try{if(localStorage.getItem('fy.mine.layout')==='list')styleMode='list'}catch{}
 const privateArt=new Map(),requests=new Map()
 let imageObserver=null,queue=[],runningImages=0,imageEpoch=0
 function stopImages(clear=false){
  imageObserver?.disconnect();queue=[]
  if(clear){imageEpoch++;privateArt.clear();requests.clear();filmById.clear()}
 }
 function loadImages(){
  while(runningImages<3&&queue.length&&panel&&state){
   const el=queue.shift(),k=el.dataset.jfArt
   if(!el.isConnected)continue
   if(privateArt.has(k)){el.src=privateArt.get(k);continue}
   const epoch=imageEpoch
   const job=requests.get(k)||watch.cover(k)
   requests.set(k,job);runningImages++
   job.then(src=>{
    if(!src||epoch!==imageEpoch||!state)return
    if(privateArt.size>=80)privateArt.delete(privateArt.keys().next().value)
    privateArt.set(k,src)
    if(el.isConnected)el.src=src
   }).catch(()=>{}).finally(()=>{runningImages--;if(requests.get(k)===job)requests.delete(k);loadImages()})
  }
 }
 function bindImages(){
  stopImages()
  for(const img of page.querySelectorAll('.myCover img'))img.onerror=()=>img.remove()
  imageObserver??=new IntersectionObserver(entries=>{
   for(const e of entries)if(e.isIntersecting&&e.target.isConnected){
    imageObserver.unobserve(e.target);queue.push(e.target)
   }
   loadImages()
  },{rootMargin:'180px'})
  for(const img of page.querySelectorAll('img[data-jf-art]')){
   const hit=privateArt.get(img.dataset.jfArt)
   if(hit)img.src=hit;else imageObserver.observe(img)
  }
 }
 function drawPage(){
  if(!panel)return
  listStamp=lastTabs=''
  const top='<header class="myHead"><div><h1 id="myTitle">我的片库</h1>'+(state?'<div class="myStatus"><i></i><small id="mineState" role="status"></small></div>':'')+'</div>'
  if(!state){
   page.innerHTML=top+'</header><section class="myLogin">'+symbol('own')+'<h2>连接个人片库</h2><p class="explain">'+(remote?'正在读取 Jellyfin 片库和播放进度…':'填写当前实例的个人连接码。')+'</p><div class="login">'+(remote?'':'<input autocomplete="off" type="password" placeholder="个人连接码" id="accessCode" aria-label="个人连接码">')+'<button class="nasBtn" id="'+(remote?'syncMe':'login')+'">'+(remote?'重新连接':'连接')+'</button></div><p id="loginWarning" role="alert"></p></section>'
   $('loginWarning').textContent=lastError
   if($('accessCode'))$('accessCode').onkeydown=e=>{if(e.key==='Enter')$('login').click()}
   return
  }
  page.innerHTML=top+'<div class="myTools"><button type="button" id="mdRecycle" hidden>'+mediaDesk.trashIcon+'回收站</button>'+(window.FANYU_MANAGED?'<button data-sl-mine>'+symbol('log')+'同步记录</button>':'')+'<button id="syncMe" title="同步 Jellyfin 观看记录">'+symbol('sync')+'立即同步</button></div></header>'+
   '<button id="quarkEntry" type="button" hidden><strong>夸克登录已过期</strong><span>扫码登录 ›</span></button>'+
   '<div class="myLayout"><aside class="myRail"><div id="mineTabs" aria-label="片库分类"></div><button id="unlink" class="mySignOut">'+symbol('exit')+'退出此设备</button></aside>'+
   '<section class="myContent"><div class="myBar"><h2 id="myGroup"></h2><span id="myCount"></span><label class="mySearch">'+icon('search')+'<input type="search" placeholder="搜索我的片库" id="mineQ" aria-label="在片库中搜索"></label>'+
   '<label id="mySort">'+icon('order')+'<select id="mineOrder" aria-label="片库排序"><option value="recent">最近观看</option><option value="new">年份最新</option><option value="name">名称排序</option><option value="score">综合评分</option></select>'+icon('down')+'</label>'+
   '<div id="myLayoutButtons"><button title="海报视图" aria-label="海报视图" data-layout="grid">'+symbol('grid')+'</button><button title="列表视图" aria-label="列表视图" data-layout="list">'+symbol('list')+'</button></div></div>'+
   '<div id="mineList"></div><button id="myMore" hidden></button><p id="myHint"></p></section></div>'
  page.setAttribute('aria-labelledby','myTitle')
  $('mineQ').value=q;$('mineOrder').value=mineOrder
  $('mineQ').oninput=()=>{q=$('mineQ').value;mineLimit=pageSize;update()}
  $('mineOrder').onchange=()=>{mineOrder=$('mineOrder').value;mineLimit=pageSize;update()}
  $('myMore').onclick=()=>{mineLimit+=pageSize;update()}
  $('myLayoutButtons').onclick=e=>{
   const b=e.target.closest('[data-layout]');if(!b)return
   styleMode=b.dataset.layout
   try{localStorage.setItem('fy.mine.layout',styleMode)}catch{}
   update()
  }
  updateQuarkEntry();$('quarkEntry').onclick=openQR
  update();restoreScroll()
 }
 function mineCard(k){
  const x=byid.get(+k),l=item(k),f=filmById.get(k),title=esc(titleFor(k)),blocked=x&&(x.mask??x.lvl>=2)
  const eligible=state.jellyfin&&l&&(l.movie||l.episodes?.length||l.seasons)
  const button=eligible?'data-view="'+esc(k)+'"':x?'data-title="'+esc(k)+'"':'disabled'
  const img=blocked?'':x?.poster&&/^[a-f0-9]{24}$/.test(x.poster)?'<img loading="lazy" decoding="async" alt="" src="'+esc(art(x.poster))+'">':/^[ms][a-f0-9]{18}$/.test(k)?'<img alt="" decoding="async" data-jf-art="'+esc(k)+'">':''
  const label=manual(k)?'手动看过':l?.done?'已看完':l?.start?'在看':l?.missing?.length?'缺 '+l.missing.length+' 集':''
  const progress=l?.total&&!l.movie?Math.min(100,Math.floor(l.count*100/l.total)):0
  const text=[x?.year||f?.year,l?.movie?'电影':x?.kind||'剧集',!l?.movie&&l?.total?(l.start||l.done?l.count+' / ':'')+l.total+' 集':''].filter(Boolean)
  const cta=eligible?(l.done?'重新播放':l.start?'继续观看':'播放'):'查看详情'
  const status=label?'<span class="myBadge">'+esc(label)+'</span>':''
  const artwork='<span class="myCover"><span class="myFallback">'+(blocked?icon('hide'):symbol(l?.movie?'films':'own'))+'<span>'+(blocked?'封面已隐藏':title)+'</span></span>'+img+status+
   (eligible?'<span class="myPlay">'+watch.svg('play')+'</span>':'')+
   (progress>0&&progress<100?'<span class="myProgress"><i style="width:'+progress+'%"></i></span>':'')+'</span>'
  const details=x?'data-title="'+esc(k)+'"':button
  const labelBtn='<button class="myName" '+details+' title="'+title+'">'+title+'</button>'
  const extra=x&&x.s!=null?'<strong data-score-band="'+x.scoreBand+'">'+icon('star')+Number(x.s).toFixed(1)+'</strong>':''
  const mark=l?.done&&!manual(k)?'<span class="myDone" title="Jellyfin 已看过">'+symbol('watched')+'</span>':'<button class="myMark" data-watch="'+esc(k)+'" aria-pressed="'+!!manual(k)+'" title="'+(manual(k)?'取消手动标记':'标记看过')+'" aria-label="'+(manual(k)?'取消手动标记':'标记看过')+' '+title+'">'+symbol('watched')+'</button>'
  return '<article class="myItem"><button class="myOpen" '+button+' title="'+cta+' · '+title+'" aria-label="'+cta+' '+title+'">'+artwork+'</button><div class="myText">'+labelBtn+'<span class="myMeta"><span>'+esc(text.join(' · '))+'</span>'+extra+'</span></div><div class="myItemActions">'+(eligible?'<button class="myRowPlay" '+button+'>'+watch.svg('play')+cta+'</button>':'')+mark+mediaDesk.control(k,true)+'</div></article>'
 }
 function update(){
  if(!panel||!state||!$('mineList'))return
  filmById=new Map(state.films.map(f=>[String(f.key),f]))
  const keys=[...new Set([...Object.keys(state.library),...Object.keys(state.manual)])]
  const recent=k=>Math.max(state.manual[k]||0,(Date.parse(item(k)?.day)||0)/1000)
  const r=keys.sort((a,b)=>recent(b)-recent(a))
  const groups={watched:r.filter(seen),start:r.filter(k=>item(k)?.start&&!seen(k)),films:r.filter(k=>item(k)?.movie),own:r.filter(k=>item(k)),gaps:r.filter(k=>item(k)?.missing?.length),sources:Object.keys(state.waiting||{}),manual:r.filter(manual),jobs:Object.keys(state.jobs).sort((a,b)=>state.jobs[b].time-state.jobs[a].time)}
  const tabs=Object.keys(groupsText).map(k=>'<button type="button" aria-current="'+(k===active?'page':'false')+'" class="'+(k===active?'chosen':'')+'" data-mine="'+k+'">'+symbol(k)+groupsText[k]+'<small>'+(groups[k].length+(k==='jobs'&&state.cron?.name?1:0))+'</small></button>').join('')
  if(tabs!==lastTabs){$('mineTabs').innerHTML=tabs;lastTabs=tabs;const hit=$('mineTabs').querySelector('.chosen');if(hit&&$('mineTabs').scrollWidth>$('mineTabs').clientWidth)$('mineTabs').scrollLeft=hit.offsetLeft-16}
  $('mineState').textContent=lastError||state.error||(!state.jellyfin?'未连接 Jellyfin':!state.time?'正在读取片库…':(state.busy?'正在同步':'Jellyfin 已同步')+' · '+state.time.replace('T',' ').slice(0,16))
  $('syncMe').hidden=!state.jellyfin;$('syncMe').disabled=!!state.busy
  $('mdRecycle').hidden=state.mediaManage!==true
  const term=q.trim().toLowerCase()
  const rows=groups[active].filter(k=>!term||titleFor(k).toLowerCase().includes(term)||filmById.get(k)?.n.toLowerCase().includes(term)||byid.get(+k)?.nameSearch.includes(term))
  const jobs=active==='jobs',cards=!['sources','jobs','gaps'].includes(active)
  const year=k=>Number(byid.get(+k)?.year||filmById.get(k)?.year)||0
  if(cards){
   if(mineOrder==='new')rows.sort((a,b)=>year(b)-year(a))
   if(mineOrder==='name')rows.sort((a,b)=>titleFor(a).localeCompare(titleFor(b),'zh-CN'))
   if(mineOrder==='score')rows.sort((a,b)=>(byid.get(+b)?.s||0)-(byid.get(+a)?.s||0))
  }
  const includeCron=jobs&&state.cron?.name&&(!term||state.cron.name.toLowerCase().includes(term))
  $('myGroup').textContent=groupsText[active]
  $('myCount').textContent=(rows.length+(includeCron?1:0))+(jobs?' 项':' 部')
  $('mySort').hidden=$('myLayoutButtons').hidden=!cards
  $('myMore').hidden=rows.length<=mineLimit
  $('myMore').textContent='加载更多 · 剩余 '+Math.max(0,rows.length-mineLimit)
  for(const b of $('myLayoutButtons').children)b.setAttribute('aria-pressed',String(b.dataset.layout===styleMode))
  const list=$('mineList')
  list.dataset.layout=cards?styleMode:'tasks'
  const html=rows.slice(0,mineLimit).map(k=>{
   if(cards)return mineCard(k)
   const l=item(k),j=state.jobs[k],title=esc(titleFor(k))
   const open=byid.has(Number(k))?'<button class="tLink" data-title="'+k+'">'+title+icon('right')+'</button>':'<b>'+title+'</b>'
   if(active==='sources')return '<div class="jobRow">'+open+waiting(k,state.waiting[k])+'</div>'
   const work=byid.get(+k)
   if(active==='gaps'&&(limited(work)||work?.infoOnly)){
    const count=l.missing.filter(n=>allowedEpisode(work,n)).length
    return '<div class="myrow"><div>'+open+'<small>缺 '+l.missing.length+' 集 · 其中 '+count+' 集有核对片源</small></div><button type="button" class="textbtn" data-title="'+k+'">查看分集'+icon('right')+'</button></div>'
   }
   if(active==='gaps')return '<div class="myrow"><div>'+open+'<small>缺第 '+short(l.missing)+' 集 · 已入库 '+l.total+' 集</small></div>'+(!state.downloads||state.blocked[k]||state.error||['queued','running'].includes(j?.stage)?'<small>'+esc(!state.downloads?'未启用下载':state.blocked[k]||state.error||output[j.stage])+'</small>':'<button class="nasBtn" data-repair="'+k+'">一键补齐 '+l.missing.length+' 集</button>')+'</div>'
   return '<div class="jobRow"><div class="dlHeader">'+open+'<small>'+esc(new Date(j.time*1000).toLocaleDateString('zh-CN'))+'</small></div>'+partMap(work,true)+progress(j,k)+'</div>'
  }).join('')
  const c=state.cron,top=includeCron?'<div class="jobRow"><b>夸克追更 · '+esc(c.name)+' S'+c.season+'</b>'+progress({stage:'running',progress:{...c,stage:'downloading',active:[c.ep],goal:[c.ep]}})+'</div>':''
  const next=top+html||'<div class="myempty">'+symbol(active)+'<strong>'+(q?'没有匹配的作品':!state.jellyfin&&['own','films','start'].includes(active)?'连接 Jellyfin 后即可浏览和播放媒体库中的作品':jobs?'暂无下载任务':active==='gaps'?'没有需要补齐的剧集':active==='sources'?'暂无等待补源的作品':'暂无记录')+'</strong>'+(q?'<button class="textbtn" id="myClear">清空搜索</button>':!state.jellyfin&&window.FANYU_MANAGED&&['own','films','start'].includes(active)?'<a href="/settings" class="textbtn">配置 Jellyfin</a>':'')+'</div>'
  if(listStamp!==next){
   list.innerHTML=next;listStamp=next;bindImages()
   if($('myClear'))$('myClear').onclick=()=>{$('mineQ').value=q='';update();$('mineQ').focus()}
  }
  $('myHint').textContent=cards?'点击封面播放已入库的作品。已匹配番屿的作品可点击标题查看详情。手动标记仅同步到番屿。':''
 }

 function repaint(){
  mediaDesk.updateVersionAccess()
  if($('f-watch')?.value)render(false)
  else paint()
  loadedPages()
  if($('discStatus')&&$('dialog').open)refreshDiscovery?.()
  if(cur&&$('personal')&&$('dialog').open){profile(cur);refreshSeries?.(cur)}
 }
 function later(){
  clearTimeout(poll);if(!key)return
  const job=!!state?.cron?.name||Object.values(state?.preview||{}).some(v=>v.loading)||Object.values(state?.jobs||{}).some(j=>['queued','running'].includes(j.stage))
  const stored=Object.values(state?.jobs||{}).some(j=>['stored','partial'].includes(j.stage)&&state.now-j.time<180)
  poll=setTimeout(()=>run('status'),state?.quark?.checking?1800:job?1000:state?.busy?3000:stored||panel&&active==='jobs'?4500:state?30000:18000)
 }
 async function run(action,data={}){
  if(!key)return
  if(action==='status'&&taps.size){later();return}
  if(sending){
   if(action!=='status'&&sending==='status'){ticket++;sending=false}
   else return
  }
  sending=action;const login=!state
  try{
   if(await api(action,data)){
    if(login&&!remote){try{localStorage.setItem('fanyu.access',key)}catch{}}
    if(action==='sourceAdd'){editing.delete(data.id);drafts.delete(data.id);toast('已添加，正在核对片源')}
    if(action==='sourceDrop')toast('已移除备用片源')
    if(action==='waitStart')toast(data.auto?'已开启有源自动补齐':'已加入等待列表，仅检查片源')
    if(panel&&action==='repair')mine('jobs')
    repaint()
    if(action==='watch'||action==='cancel'||action==='download')$('account').title='个人记录已同步'
   }
  }catch(e){
   showError(e)
   if(pendingView)watch.problem(lastError)
   else if($('loginWarning'))$('loginWarning').textContent=lastError
   else if(!state)toast(lastError)
   else{
    repaint()
    const box=($('dialog').open&&$('personal'))||$('mineState')
    if(box&&action!=='status'){
     let el=document.createElement('small');el.className='actionError';el.textContent=lastError;box.appendChild(el)
    }
   }
  }finally{if(sending===action){sending=false;later()}}
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('button')
  if(!b)return
  const d=b.dataset
  if(b.id==='account')mine()
  else if(d.account)mine(d.account)
  else if(d.mine)mine(d.mine)
  else if(d.title)show(+d.title)
  else if(d.watch)run('watch',{id:d.watch,value:!manual(d.watch)})
  else if(d.download)run('download',{id:d.download,...settings(d.download)})
  else if(d.repair)run('repair',{id:d.repair,...settings(d.repair)})
  else if(d.episode)submitEpisode(b,d.id,Number(d.episode))
  else if(d.cancel)cancelDownload(b)
  else if(d.editSource){
   const k=d.editSource
   if(editing.has(k)){editing.delete(k);drafts.delete(k)}else editing.add(k)
   repaint();if(editing.has(k))$('sourceURL')?.focus()
  }
  else if(d.addSource)addSource(d.addSource)
  else if(d.removeSource)run('sourceDrop',{id:d.id,ref:d.removeSource,...settings(d.id)})
  else if(d.wait)run(d.wait,{id:d.id,...settings(d.id),auto:d.wait==='waitAuto'?!state.waiting[d.id].auto:d.auto==='yes'})
  else if(d.preview)run('preview',{id:d.preview,...settings(d.preview)})
  else if(d.versions)mediaDesk.versions(d.versions,+d.transferEp||0,false,!!d.transferEp)
  else if(d.manageMedia)mediaDesk.entry(d.manageMedia)
  else if(b.id==='mdRecycle')mediaDesk.list()
  else if(d.unfollow)run('unfollow',{id:d.unfollow})

  else if(b.id==='login'){if(sending)return;key=$('accessCode').value.trim();if(!key){$('loginWarning').textContent='请填写个人连接码';return}run('status')}
  else if(b.id==='syncMe')run(state?'sync':'status')
  else if(b.id==='unlink'&&remote){
   b.disabled=true
   fetch('/auth/logout',{method:'POST',cache:'no-store',signal:AbortSignal.timeout(10000)}).then(r=>{
    if(!r.ok)throw Error()
    activity?.detach();key='';ticket++;state=null;clearTimeout(poll)
    try{localStorage.setItem('fanyu.signedout',String(Date.now()))}catch{}
    location.replace('/login')
   }).catch(()=>{b.disabled=false;toast('未能退出登录，请重试')})
  }
  else if(b.id==='unlink'){activity?.detach();key='';ticket++;state=null;quarkState();lastError='';try{localStorage.removeItem('fanyu.access')}catch{}clearTimeout(poll);$('f-watch').value='';$('dialog').close();stopImages(true);drawPage();render(false)}
 })
 document.addEventListener('input',e=>{
  const t=e.target,field=t.dataset.pref
  if(t.dataset.sourceInput){drafts.set(t.dataset.sourceInput,t.value);return}
  if(!field||!cur)return
  settings(cur.id)[field]=field==='auto'?t.checked:t.value
  if(field==='auto'&&$('personal').querySelector('[data-download]'))$('personal').querySelector('[data-download]').lastChild.textContent=t.checked?'下载并追更':'下载到 NAS'
  if(field!=='auto')$('personal').querySelectorAll('.pvText,.mdSidecar,.srcFacts,.releaseNames').forEach(el=>el.remove())
 })
 $('dialog').addEventListener('close',()=>{cur=null;
  if($('dialog').open){cur=byid.get(+$('personal')?.dataset.profileId);return}
  editing.clear();drafts.clear()
 })
 document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.dataset?.sourceInput){e.preventDefault();addSource(e.target.dataset.sourceInput)}})
 if(!remote)window.addEventListener('storage',e=>{
  if(e.key!=='fanyu.access'||key===(e.newValue||''))return
  ticket++;clearTimeout(poll);key=e.newValue||'';state=null;activity?.detach()
  quarkState()
  if(key)run('status')
  else{if($('dialog').open)$('dialog').close();stopImages(true);if(scene==='watch')mine('connect');else drawPage();render(false)}
 })
 document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')run('status')})
 if(key)run('status')
 function season(id){
 if(!state)return null
 const l=item(id)
 return {total:new Set([...(l?.episodes||[]).map(v=>v[0]),...l?.disk||[]]).size||l?.total||0,count:l?.count,done:l?.done,seen:seen(id)}
}
function plan(rows){
 if(!state||state.error||!state.time)return []
 return rows.filter(v=>{
  const id=v.id,l=item(id)
  return !limited(v)&&!v.verifiedExtra&&!v.manualConfirmed&&v.seasonNo&&v.st==='FINISHED'&&v.ep>0&&!v.infoOnly&&!state.blocked[id]&&!state.jobs[id]?.auto&&!pending(state.jobs[id])&&!state.following.includes(String(id))&&!state.waiting?.[id]&&(!l||l.missing?.length)&&!l?.mixed&&(!v.coverage||!l||l.missing.some(n=>v.coverage.includes(n)))
 }).map(v=>({v,mode:item(v.id)?'repair':'download',n:item(v.id)?.missing?.length||v.ep}))
}
async function batch(rows){
 if(!checkDownload('download'))return
 const jobs=plan(rows)
 if(jobs.length<2||sending&&sending!=='status')return
 const total=jobs.reduce((a,b)=>a+b.n,0)
 if(jobs.length>15)return toast('超过队列上限，请分季操作')
 if(!confirm('确认下载以下 '+jobs.length+' 个条目的缺集到 NAS？\n\n'+jobs.map(j=>j.v.n+' · 最多 '+j.n+' 集').join('\n')+'\n\n共最多 '+total+' 集。跳过已入库集，不开启追更或自动补源。'))return
 clearTimeout(poll);ticket++;sending='series'
 let done=0
 try{
  for(const job of jobs){
   if(!await api(job.mode,{id:String(job.v.id),auto:false,seriesOnly:true}))break
   done++
  }
  toast('已提交 '+done+' 项，请在下载任务中查看')
 }catch(e){toast('已提交 '+done+' 项，'+e.message)}
 finally{sending=false;repaint();later()}
}

// The personal API handles both the authenticated reverse proxy and a linked LAN browser.
function mountHistory(){
 if(!window.FANYU_MANAGED)return
 const glyph=(d)=>'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="'+d+'"/></svg>'
 const clockIcon=glyph('M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2')
 const arrow=glyph('M9 6l6 6-6 6')
 const syncIcon=glyph('M4 9a8 8 0 0 1 14-2l2 2m0-5v5h-5M20 15a8 8 0 0 1-14 2l-2-2m0 5v-5h5')
 const line=$('total').parentElement
 const entry=document.createElement('button')
 entry.id='logEntry';entry.innerHTML=clockIcon+'同步记录'
 line.insertBefore(entry,line.querySelector('.controls'))
 const box=document.createElement('dialog')
 box.id='syncLog';box.setAttribute('aria-labelledby','slTitle')
 document.body.appendChild(box)
 const confirmBox=document.createElement('dialog')
 confirmBox.id='slConfirm';confirmBox.setAttribute('aria-labelledby','slConfirmTitle')
 document.body.appendChild(confirmBox)
 const labels={added:'新增动漫',sources:'片源更新',expired:'已失效',review:'待核对',undo:'已撤回'}
 const type={weekly:'每周同步',manual:'手动同步',rollback:'回滚'}
 let query={},data,timer,seq=0,working=false,previous,rollbackId=0
 const fmt=(t,short=false)=>{
  if(!t)return '暂无'
  const s=new Date(t*1000+28800000).toISOString()
  return s.slice(short?5:0,10).replaceAll('-','/')+' '+s.slice(11,16)
 }
 const period=(week)=>{
  const end=new Date(Date.parse(week+'T00:00:00Z')+6*864e5).toISOString()
  return week.replaceAll('-','/')+' – '+end.slice(5,10).replace('-','/')
 }
 const badge=r=>r.restored?'已回滚':r.status==='failed'?'失败':r.status==='running'?'同步中':r.kind==='rollback'?'已完成':r.changed?'已更新':'无变更'
 const renderTitle=(it,grid)=>{
  const work=byid.get(Number(it.id))
  const picture=work?.poster&&!(work.mask??work.lvl>=2)&&/^[0-9a-f]{24}$/.test(work.poster)
  const img='<span class="slPoster">'+(picture?'<img src="'+esc(art(work.poster))+'" alt="" loading="lazy">':'')+'<i>'+icon('library')+'</i></span>'
  const title=esc(it.title||work?.n||'未识别条目')
  const meta=grid?[work?.year,work?.kind,work?.ep>1?work.ep+' 集':''].filter(Boolean).join(' · '):''
  const caption=esc(meta||it.note)
  const content=(grid||work?img:'')+'<span class="slName"><strong>'+title+'</strong><small>'+caption+'</small></span>'
  const note=!grid&&it.ref?'<code title="片源编号">#'+esc(it.ref)+'</code>':''
  if(work)return '<button class="slItem" data-sl-detail="'+work.id+'" title="'+title+'">'+content+note+(grid?'':arrow)+'</button>'
  return '<div class="slItem passive">'+content+note+'</div>'
 }
 function paintLog(){
  const d=data, r=d.runs.find(v=>v.id===d.selected), ready=!d.busy&&!working
  const heading=r?'第 '+r.id+' 次记录':d.week===d.today?'本周概览':'当周概览'
  const tabs=Object.entries(labels).filter(([k])=>k!=='undo'||d.counts.undo||d.group===k).map(([k,v])=>'<button data-sl-tab="'+k+'" aria-pressed="'+(k===d.group)+'">'+v+'<b>'+d.counts[k]+'</b></button>').join('')
  const timelines=d.runs.map(v=>'<button class="slRun" data-sl-run="'+v.id+'" aria-pressed="'+(v.id===d.selected)+'"><span><b>'+type[v.kind]+'</b><em class="s-'+v.status+'">'+badge(v)+'</em></span><small>'+fmt(v.started,true)+' · #'+v.id+'</small><small>'+(v.kind==='rollback'?'撤回 #'+v.origin+' 的变更':v.status==='failed'?'未完成 · '+esc(v.phase):v.status==='running'?esc(v.phase):'新增 '+v.counts.added+' 部 · 片源 '+v.counts.sources+' 条')+'</small></button>').join('')
  let note=r?[
    r.kind==='rollback'?'回滚 #'+r.origin:fmt(r.started,true)+' '+type[r.kind],
    r.ended?'耗时 '+Math.max(0,r.ended-r.started)+' 秒':r.phase,
    r.pairs?r.pairs.toLocaleString()+' 组片名与链接':'',
    r.shares?r.shares.toLocaleString()+' 个分享':'',
    r.before_n?'片单 '+r.before_n+(r.after_n!=null?' → '+r.after_n:'')+' 条':'',
    r.recovered?'从备份还原，失效状态取自还原时的巡检':''
  ].filter(Boolean).join(' · '):'共 '+d.runs.length+' 次记录 · 新增按作品去重，失效和待核对取当周最后一次成功同步的结果'
  const canUndo=r?.status==='ok'&&r?.changed&&!r.restored&&r.kind!=='rollback'
  const grid=d.group==='added'
  const explanation={added:'首次出现在番屿的作品和分季。',sources:'新链接作为备用源保留，已有作品补录的片源也计入此处。编号用于区分不同分享。',expired:'同步时巡检已确认失效的链接，其他版本可能仍可用。',review:'未核实的分享暂不绑定，原链接保持不变。',undo:'只撤回相应的片单变更，NAS 媒体和个人记录保持不变。'}[d.group]
  const msg=r?.message||r?.restored&&'这次变更已由记录 #'+r.restored+' 撤回。'||(!r&&d.runs[0]?.status==='failed'?'最近一次同步失败 · '+d.runs[0].message:'')
  const top='<div class="slTop"><span class="slLogo">'+clockIcon+'</span><div><h2 id="slTitle">同步记录</h2><p>金山文档 · '+(d.enabled?'每周一 03:30 自动更新':'自动同步未开启')+'</p></div><button class="slSync" data-sl-sync '+(ready?'':'disabled')+'>'+syncIcon+(d.busy?'执行中':'立即同步')+'</button><button class="slExit" aria-label="关闭同步记录" data-sl-close>'+icon('x')+'</button></div>'
  const side='<aside><label for="slWeek">按周查看</label><select id="slWeek" aria-label="选择同步周次">'+d.weeks.map(w=>'<option value="'+w+'" '+(w===d.week?'selected':'')+'>'+period(w)+'</option>').join('')+'</select><div class="slTimeline"><button class="slSummary" data-sl-run="0" aria-pressed="'+!r+'">'+icon('library')+'整周汇总</button>'+timelines+'</div></aside>'
  const state=d.busy?'<span class="slBusy">'+syncIcon+esc(d.busy.text)+'…</span>':'<span>最近成功　'+fmt(d.last)+'</span>'
  const strip='<div class="slTimes">'+state+(d.enabled?'<span>下次同步　'+fmt(d.next)+'<small> UTC+8</small></span>':'<a href="/settings#tasks">设置每周同步 ›</a>')+'</div>'
  const body='<div class="slBody"><div class="slHeading"><h3>'+heading+'</h3>'+(canUndo?'<button class="slRollback" data-sl-back="'+r.id+'" '+(ready?'':'disabled')+'>回滚本次</button>':'')+'</div><p class="slMeta">'+esc(note)+'</p>'+(msg?'<p class="slNote">'+esc(msg)+'</p>':'')+'<div class="slTabs">'+tabs+'</div><p class="slExplain">'+explanation+'</p>'+
   (d.items.length?'<div class="'+(grid?'slGrid':'slList')+'">'+d.items.map(it=>renderTitle(it,grid)).join('')+'</div>':'<div class="slEmpty">'+clockIcon+'<strong>'+(d.busy?'任务进行中':!d.runs.length?'本周还没有同步记录':'暂无'+labels[d.group])+'</strong><span>'+(d.busy?'完成后会自动更新。':!d.runs.length?'可以切换周次，也可以立即同步。':'可切换分类或查看其他周次。')+'</span></div>')+
   (d.pages>1?'<div class="slPages"><button data-sl-pg="'+(d.page-1)+'" '+(d.page===1?'disabled':'')+'>上一页</button><span>'+d.page+' / '+d.pages+'</span><button data-sl-pg="'+(d.page+1)+'" '+(d.page===d.pages?'disabled':'')+'>下一页</button></div>':'')+'</div>'
  const scroll=box.querySelector('.slBody')?.scrollTop||0, aside=box.querySelector('.slTimeline')
  const left=aside?.scrollLeft||0, up=aside?.scrollTop||0
  box.innerHTML=top+strip+'<div class="slLayout">'+side+body+'</div>'
  const list=box.querySelector('.slTimeline')
  list.scrollLeft=left;list.scrollTop=up
  if(list.scrollWidth>list.clientWidth+1){
   const hint=document.createElement('small')
   hint.textContent='滑动查看批次'
   hint.style.marginLeft='auto'
   box.querySelector('aside').insertBefore(hint,list)
  }
  if(previous===JSON.stringify(query))box.querySelector('.slBody').scrollTop=scroll
  previous=JSON.stringify(query)
  $('slWeek').onchange=e=>loadLog({week:e.target.value,run:0,group:'added',page:1})
 }
 async function callLog(action,params){
  const r=await request(action,params)
  if(r.status===401){
   box.close()
   if(remote)location.replace('/login');else mine('connect')
   throw Error('请先连接个人片库')
  }
  const value=await r.json()
  if(!r.ok)throw Error(value.error||'同步记录暂时不可用')
  return value
 }
 async function loadLog(changes={}){
  if(!box.open)return
  clearTimeout(timer)
  const num=++seq
  Object.assign(query,changes)
  try{
   const d=await callLog('catalogHistory',query)
   if(num!==seq||!box.open)return
   const finished=data?.busy&&!d.busy
   data=d
   if(finished&&d.week===d.today&&d.runs[0]?.status==='ok'&&(d.runs[0]?.changed||d.runs[0]?.kind==='rollback')&&!$('dialog').open){
    try{sessionStorage.setItem('shelf.returnToLog',d.runs[0]?.kind==='rollback'?'undo':'added');location.reload();return}catch{}
   }
   paintLog()
   if(d.busy)timer=setTimeout(()=>loadLog(),3000)
  }catch(e){
   if(num!==seq||!box.open)return
   box.innerHTML='<div class="slEmpty"><strong>'+esc(e.message||'连接失败')+'</strong><button data-sl-retry>重新读取</button><button data-sl-close>关闭</button></div>'
  }
 }
 function openLog(tab='added'){
  if(!key){mine('connect');return}
  if($('dialog').open)$('dialog').close()
  query={page:1,group:tab==='undo'?'undo':'added',run:0};data=null;previous=''
  box.innerHTML='<div class="slEmpty">正在读取同步记录…<button data-sl-close>关闭</button></div>'
  if(!box.open)box.showModal()
  loadLog()
 }
 async function submitLog(id){
  if(working||data?.busy)return
  working=true
  box.querySelectorAll('[data-sl-sync],[data-sl-back]').forEach(v=>v.disabled=true)
  try{
   await callLog(id?'catalogRollback':'catalogRefresh',id?{run:id,confirm:true}:{})
   data.busy={text:'等待执行'}
   query={page:1,run:0,group:id?'undo':'added'}
   await loadLog()
  }catch(e){
   if(box.open){paintLog();const error=document.createElement('p');error.className='slNote';error.textContent=e.message;box.querySelector('.slBody').prepend(error)}
  }finally{working=false;if(box.open&&!data?.busy)box.querySelectorAll('[data-sl-sync],[data-sl-back]').forEach(v=>v.disabled=false)}
 }
 function askUndo(id){
  const row=data.runs.find(r=>r.id===id)
  if(!row||!row.changed||row.restored||data.busy)return
  rollbackId=id
  confirmBox.innerHTML='<h3 id="slConfirmTitle">回滚第 '+id+' 次同步？</h3><p>'+fmt(row.started)+' · 新增 '+row.counts.added+' 部，片源更新 '+row.counts.sources+' 条。</p><p>只撤回这一批片单和片源变更。不会删除 NAS 媒体、收藏或观看记录。与后续修改冲突时会停止回滚。下次同步仍可能重新收录。</p><div><button data-sl-cancel autofocus>取消</button><button data-sl-undo>确认回滚</button></div>'
  confirmBox.showModal()
 }
 confirmBox.onclick=e=>{
  if(e.target.closest('[data-sl-cancel]'))confirmBox.close()
  if(e.target.closest('[data-sl-undo]')){confirmBox.close();submitLog(rollbackId)}
 }
 box.addEventListener('close',()=>{clearTimeout(timer);seq++;if(location.hash==='#/updates')history.replaceState(history.state,'',location.pathname+location.search)})
 box.onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  const v=b.dataset
  if('slClose' in v)box.close()
  else if('slRetry' in v)loadLog()
  else if('slSync' in v)submitLog(0)
  else if(v.slBack)askUndo(+v.slBack)
  else if(v.slDetail)show(+v.slDetail)
  else if(v.slPg)loadLog({page:+v.slPg})
  else if(v.slTab)loadLog({group:v.slTab,page:1})
  else if(v.slRun){
   const r=data.runs.find(t=>t.id===+v.slRun)
   const group=r?(Object.keys(labels).find(k=>r.counts[k])||'added'):'added'
   loadLog({run:+v.slRun,group,page:1})
  }
 }
 entry.onclick=()=>openLog()

 window.addEventListener('hashchange',()=>{if(location.hash==='#/updates'&&!box.open)openLog()})
 document.addEventListener('click',e=>{if(e.target.closest('[data-sl-mine]'))openLog()})
 try{const tab=sessionStorage.getItem('shelf.returnToLog')||(location.hash==='#/updates'?'added':'');if(tab){sessionStorage.removeItem('shelf.returnToLog');setTimeout(()=>openLog(tab),0)}}catch{}
}
mountHistory()

 return {paint,match,profile,browse,startPages,catalogPage,can:()=>!!state,inventory:()=>state?.inventory,season,plan,batch,reviewRequest}
}
})()
