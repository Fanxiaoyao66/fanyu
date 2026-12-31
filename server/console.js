'use strict'
const $=id=>document.getElementById(id)
const icons={
 link:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
 clock:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2',
 jellyfin:'M12 3Q8 3 3 19q9 3 18 0Q16 3 12 3ZM12 10l-3 6h6Z',
 quark:'M18 18a9 9 0 1 1 2-3M14 14l7 7',
 film:'M3 5h18v14H3zM7 5v14M17 5v14M3 10h4M3 14h4M17 10h4M17 14h4M7 12h10',
 folder:'M3 5h7l2 3h9v12H3ZM3 11h18',
 qr:'M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h3v3h4M14 21h3M21 14v1M21 20v1',
 spark:'M10 3l2.5 6L19 12l-6.5 2.5L10 21l-2.5-6.5L1 12l6.5-3ZM19 2v5M16.5 4.5h5',
 heart:'M12 21 3 12C-2 5 7 0 12 7c5-7 14-2 9 5Z'
}
document.querySelectorAll('[data-symbol]').forEach(i=>{i.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[i.dataset.symbol]+'"/></svg>'})
const text=(id,t)=>$(id).textContent=t
let timer,setup=false,dirty=false,savePending=false,init=false,last,refreshTimer
const clears={}
const notify=msg=>{text('toast',msg);$('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,4600)}
async function api(op,params={},path='/api/settings'){
 const r=await fetch(path,{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,...params}),signal:AbortSignal.timeout(33000)})
 if(r.status===401){location.replace('/login');throw Error('请重新登录')}
 const d=await r.json()
 if(!r.ok)throw Error(d?.error||'操作暂时不可用')
 return d
}
async function start(){
 if(location.pathname==='/login'){
  const s=await fetch('/auth/state',{cache:'no-store'}).then(r=>r.json())
  if(s.logged){location.replace('/');return}
  setup=s.setup
  $('gate').hidden=false
  if(setup){
   text('authTitle','欢迎使用番屿')
   text('authHint','从 Docker 启动日志获取一次性设置码，然后创建至少 12 位的管理密码。')
   text('submit','创建密码并配置服务')
   $('pass').autocomplete='new-password'
   $('confirmField').hidden=$('setupField').hidden=false
  }
 }else{
  $('dashboard').hidden=false
  await update()
 }
}
$('auth').onsubmit=async e=>{
 e.preventDefault()
 $('submit').disabled=true
 try{
  if(setup&&$('pass').value!==$('confirm').value)throw Error('两次密码不同')
  const d=await api(setup?'setup':'login',{password:$('pass').value,code:$('code').value},'/auth/login')
  location.replace(d.next)
 }catch(e){text('authError',e.message)}
 finally{$('submit').disabled=false}
}
$('logout').onclick=async()=>{
 try{await api('logout',{},'/auth/logout')}catch(e){return notify(e.message)}
 try{localStorage.setItem('fanyu.signedout',Date.now())}catch{}
 location.replace('/login')
}
const flag=id=>$(id).type==='checkbox'
const getValues=()=>Object.fromEntries([...Object.keys(last.values),'password','cookie','tmdb'].map(id=>[id,flag(id)?$(id).checked:$(id).value]))
const badge=(id,value,kind)=>{$(id).className='badge '+(kind||'');text(id,value)}
const stamp=sec=>new Date(sec*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
const paths=()=>text('paths','剧集写入 /media/'+$('tvDir').value+'　·　电影写入 /media/'+$('movieDir').value)
function paint(d){
 last=d
 if(!init){
  for(const [k,v] of Object.entries(d.values))if(flag(k))$(k).checked=v;else $(k).value=v
  for(const [id,has] of [['password',d.hasPassword],['tmdb',d.hasTmdb],['cookie',d.hasQuark]])if(has)$(id).placeholder='已保存，留空保持不变'
  paths()
  init=true
 }
 text('titles',d.titles.toLocaleString('en-US'))
 const j=!!d.values.url
 $('sync').hidden=$('clearJellyfin').hidden=!j
 $('clearTmdb').hidden=!d.hasTmdb
 $('clearQuark').hidden=$('checkQuark').hidden=!d.hasQuark
 badge('jfStatus',!j?'未配置':d.jellyfinError?'待同步':d.jellyfinTime?'已同步':'连接中',!j?'':d.jellyfinError?'warn':'good')
 if(!$('jfNote').dataset.test)text('jfNote',j?(d.jellyfinError||(d.jellyfinTime?'上次同步 '+d.jellyfinTime.replace('T',' '):'正在同步')):'')
 badge('tStatus',d.hasTmdb?'已配置':'未配置',d.hasTmdb?'good':'')
 const q=d.quark,expired=!!q.incident
 badge('qStatus',!d.hasQuark?'未绑定':expired?'已过期':q.phase==='valid'?'已登录':q.phase==='checking'?'检查中':'待验证',expired?'warn':d.hasQuark?'good':'')
 if(!clears.clearQuark)text('qNote',expired?'登录已过期，请使用原账号扫码。':(q.phase==='unknown'&&d.hasQuark?'暂时无法确认登录，请检查网络。':''))
 if($('qrBox').open)paintQR(q)
 const m=d.maintenance
 text('modelNote',(m.model?'BGE 已就绪':'首次运行自动获取 BGE')+' · '+(m.full?'本地完整索引':'精简索引'))
 const inv=m.inventory||{},counts=inv.states||{}
 const checked=['done','expired','review','partial'].reduce((n,k)=>n+(counts[k]||0),0)
 $('resume').hidden=inv.reason!=='verify'||!m.scanning
 const gate={rate:'夸克限流，全部巡检暂停',verify:'全部巡检暂停，请完成登录验证',day:'今日额度用完',hour:'本小时额度用完',network:'网络冷却中',busy:'已为下载让行',idle:'等待下次巡检'}
 const summary=[gate[inv.reason]||'巡检中','已检查 '+checked+' / '+(inv.total||0)+' 条分享',
  counts.pending?'待巡检 '+counts.pending:'',counts.scanning?'扫描中 '+counts.scanning:'',
  counts.partial?'部分可读 '+counts.partial:'',counts.deferred?'稍后重试 '+counts.deferred:'',
  inv.retryAt?'单条最早重试 '+stamp(inv.retryAt):'']
 text('scanNote',m.scanning?summary.filter(Boolean).join(' · '):'巡检未运行')
 for(const key of ['kdocs','refresh','series','recommend']){
  const row=m.results[key]
  text(key+'Note',m.running===key?m.stage+'…':row?row.message+' · '+stamp(row.time):key==='recommend'&&m.picks?m.picks+' 部推荐':'')
 }
 document.querySelectorAll('[data-job]').forEach(b=>b.disabled=!!m.running)
}
async function update(){
 clearTimeout(refreshTimer)
 if(savePending)return
 try{paint(await api('state'))}catch(e){if(!savePending)notify('服务连接中，稍后自动重试')}
 finally{if(!savePending)refreshTimer=setTimeout(update,$('qrBox').open?1600:last?.maintenance.running||last?.quark.phase==='checking'?3000:12000)}
}
function paintQR(q){
 const img=$('qrImage')
 img.hidden=!q.image
 if(q.image)img.src='data:image/png;base64,'+q.image
 else img.removeAttribute('src')
 text('qrMessage',({starting:'正在获取二维码…',qr:'剩余 '+q.seconds+' 秒',valid:'已登录，账号已保存在本机。',checking:'正在检查登录…',verifying:'正在验证…',mismatch:'与原账号不一致，请先解除绑定。',timeout:'二维码已失效',changed:'绑定状态已变化，请重新检查。',expired:'请刷新二维码。'})[q.phase]||'获取失败，请重试或改用 Cookie。')
 $('again').hidden=['starting','qr','valid','verifying'].includes(q.phase)
}
$('qr').onclick=$('again').onclick=async()=>{
 $('qrBox').showModal()
 try{paintQR(await api('qr'));update()}catch(e){text('qrMessage',e.message)}
}
$('closeQR').onclick=()=>$('qrBox').close()
$('qrBox').onclose=()=>{$('qrImage').removeAttribute('src');update()}
document.querySelectorAll('[data-tab]').forEach(btn=>btn.onclick=()=>{
 const tab=btn.dataset.tab
 for(const b of document.querySelectorAll('[data-tab]')){
  b.classList.toggle('active',btn===b)
  $(b.dataset.tab).hidden=b!==btn
 }
 text('sectionTitle',btn.textContent.trim())
 text('intro',({services:'按需连接自己的媒体库和网盘，密钥只保存在当前实例。',transfer:'请确认媒体目录挂载正确，保存后应用到后续任务。',tasks:'自动任务需要保存后生效，手动操作使用已保存的配置。'})[tab])
})
$('dashboard').oninput=()=>{dirty=true;paths();text('save','保存更改')}
for(const id of ['clearJellyfin','clearQuark','clearTmdb'])$(id).onclick=()=>{
 clears[id]=!clears[id]
 $(id).classList.toggle('warn',clears[id])
 dirty=true
 notify(clears[id]?'已标记移除，保存后生效。再次点击可取消。':'已取消移除')
}
for(const b of document.querySelectorAll('[data-job],#testJellyfin,#testTmdb,#sync,#checkQuark'))b.onclick=async()=>{
 const op=b.dataset.job||b.id
 if(!last)return
 if(dirty&&!op.startsWith('test'))return notify('请先保存更改')
 b.disabled=true
 const old=b.textContent
 b.textContent='处理中…'
 try{
  const d=await api(op,op.startsWith('test')?{values:getValues()}:{})
  if(d.libraries){
   $('libraries').replaceChildren(...d.libraries.map(name=>new Option(name,name)))
   if(!d.libraries.includes($('tv').value))d.message+='，请在剧集库选择正确名称'
   $('jfNote').dataset.test='1';text('jfNote',d.message)
  }
  if(op==='testTmdb')text('tNote',d.message)
  notify(d.message)
  update()
 }catch(e){notify(e.message)}
 finally{b.disabled=false;b.textContent=old}
}
$('save').onclick=async()=>{
 if(!last||savePending)return
 savePending=true;clearTimeout(refreshTimer);$('save').disabled=true
 text('save','正在保存…')
 try{
  const result=await api('save',{values:{...getValues(),...clears}})
  notify(result.message)
  sessionStorage.setItem('fanyu.savedTab',document.querySelector('[data-tab].active').dataset.tab)
  for(let i=0;i<30;i++){
   await new Promise(r=>setTimeout(r,800))
   try{const res=await api('state');if(!res.error){location.reload();return}}catch{}
  }
  throw Error('服务正在重启，请刷新查看状态')
 }catch(e){notify(e.message);savePending=false;$('save').disabled=false;text('save','保存设置');update()}
}
const tab=sessionStorage.getItem('fanyu.savedTab')||(location.hash==='#tasks'?'tasks':'')
sessionStorage.removeItem('fanyu.savedTab')
if(['services','transfer','tasks'].includes(tab))document.querySelector('[data-tab="'+tab+'"]').click()
start().catch(e=>notify(e.message))
