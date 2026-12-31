(()=>{
'use strict';
const $=id=>document.getElementById(id), $$=s=>[...document.querySelectorAll(s)]
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const paths={
 library:'<path d="M3 4v16m5-16v16m5-15 4-1 4 15-4 1Z"/>',
 download:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
 search:'<circle cx="10.5" cy="10.5" r="7.3"/><path d="m16 16 5 5"/>',
 moon:'<path d="M21 14a9 9 0 0 1-11-11 9.1 9.1 0 1 0 11 11Z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
 info:'<circle cx="12" cy="12" r="9.3"/><path d="M12 11v5m0-9v.5"/>',
 left:'<path d="m15 6-6 6 6 6"/>',right:'<path d="m9 6 6 6-6 6"/>',down:'<path d="m6 9 6 6 6-6"/>',up:'<path d="m6 14 6-6 6 6"/>',
 order:'<path d="M4 6h12M4 11h8M4 16h5m9-6v10m-3-3 3 3 3-3"/>',
 filter:'<path d="M4 6h9m4 0h3M4 12h3m4 0h9M4 18h8m4 0h4"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="14" cy="18" r="2"/>',
 x:'<path d="M6 6l12 12M6 18 18 6"/>',
 arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
 star:'<path d="m12 2 3.1 6.4 7 1-5 5 1.1 7L12 18l-6.2 3.4 1.1-7-5-5 7-1Z"/>',
 spark:'<path d="M9 4q0 8-7 9 7 0 7 8 1-8 8-8-7-1-8-9Z" fill="currentColor"/><path d="M18 2v7M14.5 5.5h7"/>',
 save:'<path d="M5 5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16l-7-5-7 5Z"/>',
 link:'<path d="M9 6H5a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4m-8-1L21 3m-8 0h8v8"/>',
 eye:'<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
 hide:'<path d="M3 3l18 18M4.8 7.8Q3 9 2 12s3 7 10 7a10 10 0 0 0 4-.8M9 5.5a12 12 0 0 1 3-.5c7 0 10 7 10 7l-2.5 3.6M10 10a3 3 0 0 0 4 4"/>'
};
const icon=k=>'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">'+paths[k]+'</svg>'
$$('[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon))
if(!window.SHELF){$('loading').innerHTML='目录加载失败，请刷新页面重试。';return}
const D=window.SHELF,items=D.items,byid=new Map(items.map(x=>[x.id,x]))
const fmt=n=>n.toLocaleString('zh-CN'), grade=v=>v>=.75?'高':v>=.45?'中':'低',score=x=>x.s==null?'—':x.s.toFixed(1)
const get=(key,fallback)=>{try{return JSON.parse(localStorage.getItem('fanyu.'+key))??fallback}catch{return fallback}}
const put=(key,v)=>{try{localStorage.setItem('fanyu.'+key,JSON.stringify(v));return true}catch{return false}}
function legacyList(key){
 const v=get(key,[])
 return Array.isArray(v)?[...new Set(v.map(Number).filter(k=>byid.has(k)))]:[]
}
const saved=new Set(legacyList('saved')),revealed=new Set()
let historyIds=legacyList('recent').slice(0,150), timer,cur=null,tab=0
function theme(dark){document.documentElement.dataset.theme=dark?'dark':'light';$('theme').innerHTML=icon(dark?'sun':'moon');$('theme').title=dark?'切换到浅色':'切换到深色'}
theme(get('dark',false));$('theme').onclick=()=>{let d=document.documentElement.dataset.theme!=='dark';theme(d);put('dark',d)}
const genres={Romance:'恋爱',Fantasy:'奇幻','Slice of Life':'日常',Action:'动作',Comedy:'喜剧',Adventure:'冒险','Sci-Fi':'科幻',Mystery:'悬疑',Sports:'运动',Music:'音乐',Drama:'剧情',Supernatural:'超自然',Psychological:'心理',Mecha:'机战',Thriller:'惊悚',Horror:'恐怖','Mahou Shoujo':'魔法少女',Ecchi:'福利番',Hentai:'里番'}
const kinds={TV:'TV',TV_SHORT:'短篇',MOVIE:'剧场版',ONA:'网络动画',WEB:'网络动画',OVA:'OVA',SPECIAL:'特别篇',MUSIC:'音乐短片'}
const statuses={FINISHED:'已完结',RELEASING:'连载中',NOT_YET_RELEASED:'未开播',CANCELLED:'已取消',HIATUS:'暂停中'}
const levels=['无相关标记','福利线索','成人相关','里番']
const welfare=['','福利候选','福利番','福利番 · 强佐证']
const masked=x=>x.mask??(x.lvl>=2)
const contentName=x=>x.lvl>=2?levels[x.lvl]:x.disputed?'有争议的标记':welfare[x.wt]||levels[x.lvl]
const contentFilter=(x,v)=>v==='hide'?!masked(x):v==='1'?x.wt>=2:v==='strong'?x.wt===3:v==='maybe'?x.wt===1:v==='broad'?x.wt>0:v==='disputed'?x.disputed:x.lvl===Number(v)
const contentQuery=new Map([['福利番','1'],['福利向','1'],['福利','1'],['肉番','1'],['卖肉','1'],['ecchi','1'],['fanservice','1'],['强福利','strong'],['福利候选','maybe'],['仅福利候选','maybe'],['只看福利候选','maybe'],['含福利候选','broad'],['成人相关','2'],['里番','3'],['裏番','3'],['hentai','3']])
function matches(x,q){
 if(contentQuery.has(q))return contentFilter(x,contentQuery.get(q))
 if(q==='时间循环')return !!x.t['轮回重置']
 return x.nameSearch.includes(q)||x.search.includes(q)
}
const getGenres=x=>[...new Set([...x.g.filter(g=>g!=='Hentai'&&g!=='Ecchi').map(g=>genres[g]||g),...(x.wt>=2?['福利番']:[]),...(x.lvl===3?['里番']:[])])]
const normalize=s=>String(s).normalize('NFKC').toLowerCase().replace(/[\s，、。·！!？?／/～~：:().。・「」—\-]/g,'')
const art=k=>window.LOCAL_POSTERS?.[k]||D.images?.[k]||'p/'+k
const priorities=[328609,460306,395378,160209,486347,404804,183878,1428,547888,309311,218708,10380,400602,441795,515759,240386,253,493016]
const alltags=new Set()
items.forEach(x=>{
 x.wt??=x.lvl===1?2:0
 x.genres=getGenres(x)
 x.kind=kinds[x.fmt]||'动画'
 x.labels=Object.keys(x.t).sort((a,b)=>x.t[b][0]-x.t[a][0]);x.labels.forEach(t=>alltags.add(t))
 const sn=x.seasonNo,root=x.n.replace(/[【】]/g,'').replace(/\s*(?:第\s*[一二三四五六七八九十\d]+\s*[季期]|第\s*\d+\s*部分|S\d+)\s*$/i,'')
 const aliases=sn&&x.seriesKey?[root+' S'+sn,root+' S'+String(sn).padStart(2,'0'),root+' 第'+sn+'季',root+' 第'+('零一二三四五六七八九十'[sn]||sn)+'季']:[]
 if((x.verifiedExtra||x.manualConfirmed||x.audit)&&x.parentName)aliases.push(x.parentName,x.parentName+' '+x.kind)
 x.nameSearch=normalize([x.n,x.j,...x.alt,...aliases,(x.ids[2]?'bgm:'+x.ids[2]:'anilist:'+x.ids[0])].join('|'))
 x.search=normalize([...x.genres,...x.g.filter(g=>g!=='Hentai'&&g!=='Ecchi'),...x.labels,x.year,...x.cast.map(c=>c[0]),...x.studio,welfare[x.wt],levels[x.lvl]].join('|'))
 const pos=priorities.indexOf(x.id)
 x.best=pos>=0?500-pos:(x.s||0)+x.c*4+Math.min(5,Math.max(0,(Number(x.year||0)-2018)*.65))
 x.votes=Math.max(0,...x.r.map(r=>r[3]==='work'?r[1]||0:0))
})
function toast(text){$('message').textContent=text;$('message').classList.add('on');clearTimeout(timer);timer=setTimeout(()=>$('message').classList.remove('on'),1700)}
function fav(id,cls='fav',label=false){
 const yes=saved.has(id),word=yes?'已收藏':'收藏'
 return '<button data-fav="'+id+'" class="'+cls+(yes?' active':'')+'" title="'+(yes?'取消收藏':'加入收藏')+'" aria-label="'+(yes?'取消收藏':'收藏')+esc(byid.get(id).n)+'" aria-pressed="'+yes+'">'+icon('save')+(label?word:'')+'</button>'
}
function paintFav(el,id){
 if(!byid.has(id))return
 const yes=saved.has(id)
 el.classList.toggle('active',yes);el.setAttribute('aria-pressed',yes);el.title=yes?'取消收藏':'加入收藏';el.setAttribute('aria-label',el.title+byid.get(id).n)
 el.innerHTML=icon('save')+(el.classList.contains('btn')?(yes?'已收藏':'收藏'):'')
}
function toggleFav(id){
 if(saved.has(id))saved.delete(id);else saved.add(id)
 const ok=activity.enqueue(saved.has(id)?'save':'remove',id)
 $$('[data-fav="'+id+'"]').forEach(el=>paintFav(el,id))
 if(!$('dialog').open)toast(!ok?'浏览器限制了存储，仅本次有效':saved.has(id)?'已加入我的收藏':'已取消收藏')
 if(section==='saved')render(false)
}
// Local-only browsers keep the original keys. Signed-in browsers import them once,
// then exchange individual actions so an old snapshot cannot undo a deletion.
function createActivity(){
 const prefix='fanyu.activity.event.',memory=new Map()
 let rev=-1,epoch,serial=0,connected=false,session=0,running=false,again=false,next,problem='',imported=false
 const line=document.createElement('div')
 line.id='browseSync';line.hidden=true
 line.innerHTML='<span role="status"></span><button type="button" class="textbtn"></button>'
 document.querySelector('.sectionline').after(line)
 const label=line.firstChild,button=line.lastChild
 button.onclick=()=>{if(connected)kick();else $('account').click()}
 function paint(){
  line.hidden=section==='all'
  const text=!connected?'仅保存在此浏览器':problem||(!imported?'正在合并本机记录…':memory.size?'正在同步…':'已与 NAS 同步')
  if(label.textContent!==text)label.textContent=text
  button.textContent=connected?(problem?'重试':'立即同步'):'连接片库'
  button.disabled=running&&!problem
  line.classList.toggle('syncProblem',!!problem)
 }
 function token(){
  const r=crypto.getRandomValues(new Uint8Array(10))
  return Date.now().toString(16).padStart(12,'0')+(serial++%65536).toString(16).padStart(4,'0')+Array.from(r,b=>b.toString(16).padStart(2,'0')).join('')
 }
 function enqueue(op,id){
  if(!connected){
   return op==='save'||op==='remove'?put('saved',[...saved]):put('recent',historyIds)
  }
  const event={op,uid:token(),id}
  if(op==='visit'&&epoch!==undefined)event.epoch=epoch
  if(op==='clear')epoch=event.uid
  memory.set(event.uid,event)
  const durable=put('activity.event.'+event.uid,event)
  if(!durable)toast('浏览器限制了存储，同步完成前请勿关闭页面')
  paint();kick()
  return true
 }
 function reloadPending(){
  try{
   for(let i=0;i<localStorage.length;i++){
    const k=localStorage.key(i)
    if(!k?.startsWith(prefix))continue
    const event=JSON.parse(localStorage.getItem(k)||'null')
    if(event&&event.uid===k.slice(prefix.length)&&/^[a-f0-9]{36}$/.test(event.uid)&&['save','remove','visit','clear'].includes(event.op)&&(event.op==='clear'||byid.has(event.id)))memory.set(event.uid,event)
   }
  }catch{}
 }
 function replace(favs,recent){
  const ids=new Set(favs.filter(k=>byid.has(k))),hist=recent.filter(k=>byid.has(k))
  const changed=[...saved].join()!==[...ids].join(),moved=hist.join()!==historyIds.join()
  if(changed){
   saved.clear();ids.forEach(k=>saved.add(k))
   $$('[data-fav]').forEach(el=>paintFav(el,+el.dataset.fav))
  }
  if(moved)historyIds=hist
  if(changed&&section==='saved'||moved&&section==='history')render(false)
 }
 function accept(result){
  if(!Array.isArray(result.saved)||!Array.isArray(result.recent)||result.v<rev)return
  rev=result.v;epoch=result.epoch
  // Apply actions made while the server was responding before repainting.
  const favs=new Set(result.saved)
  let history=result.recent
  for(const e of pending()){
   if(e.op==='save')favs.add(e.id)
   if(e.op==='remove')favs.delete(e.id)
   if(e.op==='visit')history=[e.id,...history.filter(n=>n!==e.id)].slice(0,150)
   if(e.op==='clear'){history=[];epoch=e.uid}
  }
  replace([...favs],history);heroStateChanged()
 }
 function pending(){return [...memory.values()].sort((a,b)=>a.uid.localeCompare(b.uid))}
 function clearLegacy(name,previous){
  try{if(localStorage.getItem('fanyu.'+name)===previous)localStorage.removeItem('fanyu.'+name)}catch{}
 }
 async function sync(){
  if(!connected)return
  if(running){again=true;return}
  const gen=session
  running=true;again=false
  const send=async data=>{
   if(session!==gen)throw Error()
   const body=await personal.browse(data)
   if(session!==gen||!Number.isSafeInteger(body?.v))throw Error()
   return body
  }
  try{
   let changed=false
   if(!imported){
    const oldSaved=legacyList('saved'),oldRecent=legacyList('recent').slice(0,150)
    let sf,hr
    try{sf=localStorage.getItem('fanyu.saved');hr=localStorage.getItem('fanyu.recent')}catch{}
    for(let end=oldSaved.length;end>0;end-=20)await send({op:'seedSaved',ids:oldSaved.slice(Math.max(0,end-20),end)})
    for(let start=0;start<oldRecent.length;start+=20)await send({op:'seedRecent',start,ids:oldRecent.slice(start,start+20)})
    const first=await send({op:'get'})
    if(!Array.isArray(first.saved)||!Array.isArray(first.recent))throw Error()
    clearLegacy('saved',sf);clearLegacy('recent',hr)
    imported=true;changed=oldSaved.length>0||oldRecent.length>0
    accept(first)
   }
   reloadPending()
   const batch=pending()
   for(const e of batch){
    const result=await send(e)
    if(!Array.isArray(result.saved)||!Array.isArray(result.recent))throw Error()
    memory.delete(e.uid)
    try{localStorage.removeItem(prefix+e.uid)}catch{}
    accept(result);changed=true
   }
   if(!batch.length)accept(await send({op:'get',since:rev}))
   if(changed)put('activity.changed',token())
   problem=''
  }catch{
   if(session===gen)problem=memory.size?'同步未完成，将自动重试':'暂时无法同步，将自动重试'
  }finally{
   if(session===gen){
    running=false;paint()
    if(again&&!problem)kick()
    else if(!document.hidden||memory.size)next=setTimeout(sync,problem?15000:8000)
   }
  }
 }
 function kick(){
  if(!connected)return
  clearTimeout(next)
  if(running){again=true;return}
  next=setTimeout(sync,0)
 }
 function link(){
  if(!connected){connected=true;reloadPending();paint()}
  kick()
 }
 function detach(){
  session++;clearTimeout(next);connected=running=again=imported=false;rev=-1;epoch=undefined;problem='';memory.clear()
  replace(legacyList('saved'),legacyList('recent').slice(0,150));paint()
 }
 window.addEventListener('online',kick)
 window.addEventListener('focus',kick)
 window.addEventListener('storage',e=>{if(e.key==='fanyu.activity.changed')kick()})
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)kick()})
 return {enqueue,link,detach,kick,paint,ready:()=>connected&&imported&&rev>=0,linked:()=>connected}
}

// A daily set is saved locally after the authenticated library & activity have loaded.
// Match the library's KDocs calendar even if the browser is in another time zone.
const heroDay=()=>Math.floor((Date.now()+8*3600000)/86400000)
const banners={...Object.fromEntries(Object.entries(D.hero||{}).map(([k,v])=>[k,[v,0]])),...D.spotlight}
// Starter and freshly imported catalogs can provide posters only.
for(const x of items)if(x.poster){
 if(!banners[x.id])banners[x.id]=[x.poster,0]
 if(x.kdocsAdded)banners[x.id][1]=x.kdocsAdded
}
const available=items.filter(x=>!masked(x)&&x.lvl<2&&!x.g.includes('Hentai')&&x.poster&&/^[a-f0-9]{24}$/.test(banners[x.id]?.[0])&&!['CANCELLED','NOT_YET_RELEASED'].includes(x.st))
const bannerKey=x=>x.seriesKey||x.ids[3]?.match(/^(?:movie|tv)\/\d+/)?.[0]||'bgm/'+x.id
const heroPalette=['#14283a','#232747','#303048','#312536','#153339','#202f45']
const brokenArt=new Set()
function dice(s){
 let n=2166136261
 for(const c of s)n=Math.imul(n^c.charCodeAt(0),16777619)
 n^=n>>>16;n=Math.imul(n,0x7feb352d);n^=n>>>15
 return (n>>>0)/4294967296
}
function heroProfile(){
 const tag=new Map(),genre=new Map(),series=new Set(),seen=new Set(),watching=new Set()
 const increase=(dict,k,value)=>dict.set(k,(dict.get(k)||0)+value)
 const visited=new Map(historyIds.slice(0,80).map((id,i)=>[id,1.9/(1+i/16)]))
 for(const x of items){
  const done=personal.match(x,'seen'),started=!done&&personal.match(x,'start')
  if(done)seen.add(x.id)
  if(started)watching.add(x.id)
  const strength=(saved.has(x.id)?4:0)+(visited.get(x.id)||0)+(done?2.2:started?2.8:0)
  if(!strength)continue
  if(done||started||saved.has(x.id))series.add(bannerKey(x))
  for(const g of x.g)increase(genre,g,strength/Math.sqrt(x.g.length||1))
  for(const k of x.labels.slice(0,12))increase(tag,k,strength*Math.min(1,x.t[k][0])/Math.sqrt(1+x.labels.length*.2))
 }
 for(const map of [tag,genre]){
  const high=Math.max(1,...map.values())
  for(const [k,v] of map)map.set(k,Math.sqrt(v/high))
 }
 return {tag,genre,series,seen,watching,visited}
}
function rankHero(p,day,round,old){
 const recent=new Map()
 for(const [i,list] of old.entries())for(const id of list)if(!recent.has(id))recent.set(id,i)
 const scored=[]
 for(const x of available){
  if(brokenArt.has(x.id))continue
  const [img,added]=banners[x.id],family=bannerKey(x)
  const age=day-Math.floor((added+28800)/86400)
  const fresh=!!added&&age>=0&&age<30
  const aligned=x.labels.map(k=>[k,(p.tag.get(k)||0)*Math.min(1,x.t[k][0])]).sort((a,b)=>b[1]-a[1])
  const genres=x.g.map(g=>p.genre.get(g)||0).sort((a,b)=>b-a)
  const ai=aligned.slice(0,4).reduce((sum,[,w],i)=>sum+w/(1+i*.7),0)
  const affinity=ai*15+12*(genres[0]||0)+6*(genres[1]||0)+(p.series.has(family)?9:0)
  const seen=p.seen.has(x.id),watching=p.watching.has(x.id)
  const value=affinity+((x.s??61)-60)*.72+5*x.c+21*dice(day+'/'+round+'/'+x.id)+
    (fresh?6:0)-(p.visited.has(x.id)?4:0)-(p.watching.has(x.id)?9:0)-
    ((x.seasonNo||1)>1&&!p.series.has(family)?9:0)-(recent.has(x.id)?48/(1+recent.get(x.id)*.36):0)
  const reason=aligned.find(([k,w])=>w>.27&&k.length<=8&&D.tagGroups[k]!=='观众提醒')
  const label=fresh?'近期上新':p.watching.has(x.id)?'正在追看':saved.has(x.id)&&!seen?'收藏待看':p.series.has(family)&&!seen?'同系列推荐':reason?reason[0]:affinity>7?'猜你喜欢':'今日精选'
  scored.push({x,seen,watching,family,img,value,fresh,label,affinity,repeat:recent.get(x.id)===0})
 }
 return scored.sort((a,b)=>Number(a.seen)-Number(b.seen)||Number(a.repeat)-Number(b.repeat)||b.value-a.value||a.x.id-b.x.id)
}
function chooseHero(pool,keep=[]){
 const chosen=[],ids=new Set(),families=new Set(),images=new Set(),groups=new Map()
 function take(v,limit=10){
  if(!v||chosen.length>=10||ids.has(v.x.id)||families.has(v.family)||images.has(v.img))return
  const group=v.x.g[0],count=groups.get(group)||0
  if(count>=limit)return
  chosen.push(v);ids.add(v.x.id);families.add(v.family);images.add(v.img);groups.set(group,count+1)
 }
 const lookup=new Map(pool.map(v=>[v.x.id,v]))
 const enough=pool.filter(v=>!v.seen&&!v.watching).length>=10
 for(const id of keep){
  const v=lookup.get(id)
  if(v&&!v.seen&&(!enough||!v.watching))take(v)
 }
 const fresh=pool.filter(v=>v.fresh&&!v.seen&&!v.watching&&!v.repeat)
 for(const stage of [0,1,2])for(const repeat of [false,true]){
  const slice=pool.filter(v=>(v.seen?2:v.watching?1:0)===stage&&v.repeat===repeat)
  if(stage===0&&!repeat&&chosen.length<10){
   take(slice.find(v=>v.affinity>7))
   for(const v of fresh){if(chosen.filter(w=>w.fresh).length>=2)break;take(v)}
  }
  for(const cap of [3,10])for(const v of slice)take(v,cap)
  if(chosen.length===10)break
 }
 return chosen
}
let picks=[],slide=0,startX=0,startY=0,heroInit=false,heroMode='',dayShown=0,firstBatch=true
let rotation=0,stamp=performance.now(),inView=true,heroPaused=get('hero.paused',false)===true,nextPicture=null
let heroLoadAt=0
const cycleMs=8000
const eligibleIDs=new Set(available.map(x=>x.id))
function refreshHero(force=false){
 if(!heroInit)return
 const day=heroDay()
 const linked=personal.can(),ready=linked&&activity.ready()
 const mode=ready?'library':linked?'connecting':'guest'
 const store='spotlight.v1.'+(linked?'account':'guest')
 const cache=get(store,{})
 const current=cache?.day===day&&Array.isArray(cache.ids)&&cache.ids.length>0
 const keep=current&&!force?cache.ids.filter(id=>eligibleIDs.has(id)):[]
 const old=Array.isArray(cache?.old)?cache.old.filter(Array.isArray).slice(0,6):[]
 if(force&&picks.length)old.unshift(picks.map(v=>v.x.id))
 else if(!current&&Array.isArray(cache?.ids))old.unshift(cache.ids.slice(0,10))
 const round=(current&&Number.isSafeInteger(cache.round)?cache.round:0)+(force?1:0)
 const pool=rankHero(heroProfile(),day,round,old)
 const next=chooseHero(pool,keep)
 const ids=next.map(v=>v.x.id)
 const before=picks[slide]?.x.id,changed=ids.join()!==picks.map(v=>v.x.id).join()
 const persist=mode!=='connecting'&&(ready||firstBatch===false||force)
 if(persist)put(store,{ids,day,round,old:old.slice(0,6)})
 heroMode=mode;dayShown=day
 picks=next
 if(!picks.length){$('hero').hidden=true;return}
 if(changed||force||!$('slide').firstChild)showHero(!force&&current&&ids.includes(before)?ids.indexOf(before):0)
 if(force)toast(changed?'已换一批推荐':'暂时没有更多合适的海报')
}
function heroStateChanged(){
 if(!heroInit)return
 const mode=personal.can()?(activity.ready()?'library':'connecting'):'guest'
 if(mode!==heroMode||heroDay()!==dayShown||picks.some(v=>v.seen!==!!personal.match(v.x,'seen')||v.watching!==!!personal.match(v.x,'start')))refreshHero()
}
function heroSummary(x){
 const note=x.intro?.replace(/^(?:剧情简介|故事简介)[：:\s]*/,'').replace(/\s+/g,' ').trim()
 if(note&&/[\u3400-\u9fff]/.test(note)&&!/[ぁ-ゟ]/.test(note)){
  const short=note.slice(0,83),end=Math.max(...['。','！','？'].map(c=>short.lastIndexOf(c)))
  return end>=30?short.slice(0,end+1):short+(note.length>83?'…':'')
 }
 return [...x.studio.slice(0,1),...x.labels.slice(0,4)].join(' · ')||x.j||x.n
}
function drawHeroDots(){
 $('dots').innerHTML=picks.map(({x},i)=>'<button type="button" aria-label="切换到'+esc(x.n)+'" aria-current="'+(i===slide)+'" title="'+esc(x.n)+'" data-slide="'+i+'" class="'+(i===slide?'on':'')+'"><img alt="" loading="lazy" src="'+art(x.poster)+'"></button>').join('')
}
function showHero(index){
 if(!picks.length)return
 slide=(index+picks.length)%picks.length
 const {x,img,label,fresh,seen}=picks[slide],id=x.id,s=$('slide')
 const bg=heroPalette[id%heroPalette.length]
 s.style.setProperty('--hero',bg);$('hero').style.setProperty('--hero',bg)
 s.style.setProperty('--focus','50% center');s.style.setProperty('--mobile','50%')
 const title=esc(x.n),serial=String(slide+1).padStart(2,'0')+' / '+picks.length
 const facts=[x.year,x.kind,x.ep>1?x.ep+' 集':'',x.genres.slice(0,2).join(' / ')].filter(Boolean)
 s.innerHTML='<img class="heroArt" alt="" fetchpriority="high" src="'+art(img)+'"><div class="heroCopy"><div class="feature" title="'+(fresh?'近 30 天新增':'今日推荐')+'">'+icon('spark')+'<span>'+esc(label)+'</span><small>'+serial+'</small></div><h1><button title="'+title+'" data-open="'+id+'">'+title+'</button></h1><div class="metarow"><span class="num" title="综合评分，满分 100">'+icon('star')+score(x)+'</span><span class="sep"></span>'+facts.map(esc).join('<span class="sep"></span>')+'</div><p>'+esc(heroSummary(x))+'</p><div class="heroActions"><button class="btn primary" data-open="'+id+'">查看详情'+icon('arrow')+'</button>'+fav(id,'btn glass',true)+(seen?'<span class="heroSeen">'+icon('eye')+'看过</span>':'')+'</div></div>'
 s.classList.toggle('posterHero',img===x.poster)
 const picture=s.querySelector('img')
 picture.onerror=e=>{
  if(!s.contains(e.target))return
  if(brokenArt.size>=4){e.target.hidden=true;return}
  brokenArt.add(id);refreshHero()
 }
 nextPicture=null
 if($('dots').children.length!==picks.length||Array.from($('dots').children).some((b,i)=>b.title!==picks[i].x.n))drawHeroDots()
 for(const b of $('dots').children){
  const active=+b.dataset.slide===slide
  b.classList.toggle('on',active);b.setAttribute('aria-current',String(active))
 }
 rotation=0;heroLoadAt=stamp=performance.now();$('dots').style.setProperty('--elapsed','0')
}
function initSpotlight(){
 heroInit=true
 const hero=$('hero'),buttons=document.createElement('div')
 buttons.className='heroTools'
 buttons.innerHTML='<button type="button" id="heroMix" title="根据收藏、浏览和观看记录换一批推荐"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5"/></svg>换一换</button><button type="button" id="heroPause"></button>'
 hero.append(buttons)
 const paintPause=()=>{
  const b=$('heroPause')
  b.title=heroPaused?'继续轮播':'暂停轮播';b.setAttribute('aria-label',b.title)
  b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true">'+(heroPaused?'<path d="M7 4l12 8-12 8Z" fill="currentColor"/>':'<path d="M8 6v12m8-12v12" stroke-width="3.5"/>')+'</svg>'
 }
 paintPause()
 $('heroMix').onclick=()=>refreshHero(true)
 $('heroPause').onclick=()=>{heroPaused=!heroPaused;put('hero.paused',heroPaused);paintPause();stamp=performance.now()}
 $('next').onclick=()=>showHero(slide+1)
 $('back').onclick=()=>showHero(slide-1)
 hero.addEventListener('touchstart',e=>{startX=e.touches[0].clientX;startY=e.touches[0].clientY},{passive:true})
 hero.addEventListener('touchend',e=>{
  const dx=e.changedTouches[0].clientX-startX,dy=e.changedTouches[0].clientY-startY
  if(Math.abs(dx)>60&&Math.abs(dx)>Math.abs(dy)*1.4)showHero(slide-Math.sign(dx))
 },{passive:true})
 if(window.IntersectionObserver)new IntersectionObserver(([entry])=>{inView=entry.isIntersecting;stamp=performance.now()}).observe(hero)
 document.addEventListener('visibilitychange',()=>{stamp=performance.now();if(!document.hidden)heroStateChanged()})
 setInterval(()=>{
  const t=performance.now(),dt=t-stamp;stamp=t
  if(document.hidden||hero.hidden||!inView||document.body.dataset.scene!=='home'||document.querySelector('dialog[open]'))return
  if(dayShown!==heroDay()||personal.can()!==(heroMode!=='guest'))heroStateChanged()
  if(heroPaused||picks.length<2||hero.querySelector('#slide button:focus-visible')||hero.matches(':active'))return
  const cur=$('slide').querySelector('img')
  if(!cur?.complete&&t-heroLoadAt<10000)return
  rotation+=Math.min(1000,dt)
  if(rotation>=5500&&!nextPicture&&!navigator.connection?.saveData){
   let save=false
   try{save=localStorage.getItem('fy.watch.economy')==='1'}catch{}
   if(!save){nextPicture=new Image();nextPicture.fetchPriority='low';nextPicture.src=art(picks[(slide+1)%picks.length].img)}
  }
  if(rotation>=cycleMs)showHero(slide+1)
  else $('dots').style.setProperty('--elapsed',String(rotation/cycleMs))
 },200)
 refreshHero()
 // Do not commit a guest selection while the signed-in profile is still loading.
 setTimeout(()=>{firstBatch=false;if(heroMode==='guest')refreshHero()},4500)
}

const years=[...new Set(items.map(x=>Number(x.year)).filter(y=>Number.isInteger(y)&&y>=1000&&y<=9999))].sort((a,b)=>b-a)
const yearBounds=years.length?Array.from({length:years[0]-years.at(-1)+1},(_,i)=>years[0]-i):[]
const options=[
 ['watch','观看状态',[['','全部状态'],['unseen','未看完'],['seen','看过'],['start','正在看'],['own','已入库'],['gaps','有缺集'],['missing','未入库'],['manual','手动看过'],['jobs','有下载记录']]],
 ['year','年份',[['','全部年份'],['range','自定义区间'],...years.filter(y=>y>=2000).map(y=>[y,y+' 年']),['old','2000 年以前'],...years.filter(y=>y<2000).map(y=>[y,y+' 年'])]],
 ['kind','形式',[['','全部形式'],...[...new Set(items.map(x=>x.kind))].map(k=>[k,k])]],
 ['min','综合评分',[['','不限分数'],...['85','80','75','70','65','60'].map(x=>[x,x+' 分及以上'])]],
 ['state','播出状态',[['','全部状态'],...Object.entries(statuses).filter(([v])=>items.some(x=>x.st===v))]],
 ['scope','数据覆盖',[['','全部条目'],['discovered','网盘补录'],['series','系列作品'],['verified','已核对片源'],['review','待核对'],['full','四站评分齐全'],['part','部分评分缺失'],['ai','有 AI 标签'],['empty','暂无 AI 标签'],['char','有角色资料'],['solid','评分可信度高']]],
 ['level','内容标记',[['','全部标记'],['1','福利番'],['strong','强佐证福利'],['maybe','仅福利候选'],['broad','含福利候选'],['3','里番'],['2','成人相关'],['disputed','分级有争议'],['hide','排除敏感标记'],['0','无相关标记']]]
]
const selectOptions=values=>values.map(([v,label])=>'<option value="'+esc(v)+'">'+esc(label)+'</option>').join('')
$('selectors').innerHTML=options.map(([id,title,values])=>{
 const select='<select id="f-'+id+'">'+selectOptions(values)+'</select>'
 if(id!=='year')return '<label>'+title+select+'</label>'
 const yearsHTML=selectOptions(yearBounds.map(y=>[y,y]))
 return '<div id="yearField"><div class="yearHead"><label id="yearTitle" for="f-year">年份</label><button type="button" id="yearMode" class="textbtn" aria-controls="yearRange" aria-expanded="false">选区间</button></div>'+select+
  '<div id="yearRange" role="group" aria-label="年份区间" hidden><select id="yearFrom" aria-label="起始年份"><option value="">起始</option>'+yearsHTML+
  '</select><span aria-hidden="true">至</span><select id="yearTo" aria-label="结束年份"><option value="">结束</option>'+yearsHTML+'</select></div></div>'
}).join('')
const yearSelect=$('f-year'),yearFrom=$('yearFrom'),yearTo=$('yearTo')
function yearMode(range,single=''){
 yearSelect.hidden=range
 $('yearRange').hidden=!range
 $('yearMode').textContent=range?'选单年':'选区间'
 $('yearMode').setAttribute('aria-expanded',String(range))
 $('yearTitle').htmlFor=range?'yearFrom':'f-year'
 $('yearTitle').textContent=range?'年份区间':'年份'
 yearSelect.value=range?'range':single
 if(yearSelect.selectedIndex<0)yearSelect.value=''
 yearFrom.value=range&&/^\d{4}$/.test(single)?single:''
 yearTo.value=range&&single==='old'?'1999':''
}
$('yearMode').onclick=()=>{
 const range=yearSelect.value!=='range'
 yearMode(range,range?yearSelect.value:yearFrom.value===yearTo.value?yearFrom.value:'')
 render()
 const target=range?yearFrom:yearSelect
 target.focus({preventScroll:true})
}
function selectedYears(){
 const from=yearFrom.value,to=yearTo.value
 if(!from&&!to)return null
 const label=from&&to?(from===to?from+' 年':from+'–'+to+' 年'):from?from+' 年起':'截至 '+to+' 年'
 return {from:Number(from||0),to:Number(to||9999),label}
}
function matchYear(x,value){
 const y=Number(x.year)
 if(!y)return false
 if(typeof value==='object')return y>=value.from&&y<=value.to
 return value==='old'?y<2000:y===Number(value)
}
let section='all',genre='',selected=new Set(),pg=1,shown=[],batch=24
let picksForYou=[]
const headings={picks:'为你推荐',all:'全部番剧',saved:'我的收藏',history:'最近浏览'}
const checks={discovered:x=>!!x.discovered,series:x=>!!x.seriesKey,verified:x=>!!x.coverage,review:x=>reviewsFor(x).length>0,full:x=>x.r.every(r=>r[0]&&r[1]),part:x=>!checks.full(x),ai:x=>x.labels.length,empty:x=>!x.labels.length,char:x=>x.cast.length,solid:x=>x.c>=.75}
const filters={year:matchYear,kind:(x,v)=>x.kind===v,min:(x,v)=>x.s>=Number(v),state:(x,v)=>x.st===v,scope:(x,v)=>checks[v](x),level:contentFilter}
function setPanel(show){
 $('filters').hidden=!show;$('toggle').setAttribute('aria-expanded',String(show))
 if(show)$('aichoice').before($('picked'))
 else $('filters').after($('picked'))
 filterInfo()
}
$('notice').textContent='福利番需多项依据，强佐证还需短评支持。里番限 AniList 或 MAL 明确标为 Hentai 的作品。成人相关可与福利番重叠，具体版本需另行核对。'
const tagCounts=new Map()
for(const x of items)for(const t of x.labels)tagCounts.set(t,(tagCounts.get(t)||0)+1)
const tagGroup=t=>D.tagGroups?.[t]||'其他'
const tagOrder=['恋爱进展','人物关系','成长与选择','冒险与战斗','世界设定','悬疑与叙事','日常与兴趣','气氛与情感','制作口碑','观众提醒']
const tagKinds=[...new Set([...tagOrder,...[...alltags].map(tagGroup)])].filter(g=>[...alltags].some(t=>tagGroup(t)===g))
const groupsEl=document.createElement('div')
groupsEl.id='tagKinds';groupsEl.className='chips';groupsEl.setAttribute('role','group');groupsEl.setAttribute('aria-label','标签分类')
$('tags').before(groupsEl)
const aiStatus=$('aichoice').querySelector('small')
const clearAI=document.createElement('button')
clearAI.id='clearAI';clearAI.className='textbtn';clearAI.textContent='清空标签'
aiStatus.after(clearAI)
groupsEl.innerHTML=tagKinds.map(g=>'<button type="button" data-group="'+esc(g)+'" aria-controls="tags">'+esc(g)+icon('down')+'</button>').join('')
function showGroup(g=''){
 for(const b of groupsEl.children)b.setAttribute('aria-expanded',String(b.dataset.group===g))
 const tags=$('tags')
 tags.hidden=!g
 tags.setAttribute('aria-label',g||'AI 标签')
 tags.setAttribute('role','group')
 tags.innerHTML=g?[...alltags].filter(t=>tagGroup(t)===g).sort((a,b)=>tagCounts.get(b)-tagCounts.get(a)||a.localeCompare(b,'zh')).map(t=>'<button data-tag="'+esc(t)+'" title="全库 '+tagCounts.get(t)+' 部">'+esc(t)+' <small>'+tagCounts.get(t)+'</small></button>').join(''):''
}
showGroup()
$('genres').innerHTML=['全部',...Object.values(genres)].map(g=>'<button data-genre="'+(g==='全部'?'':esc(g))+'">'+esc(g)+'</button>').join('')
function filterInfo(){
 const active=options.map(([id])=>[id,id==='year'&&yearSelect.value==='range'?selectedYears():$('f-'+id).value]).filter(([,v])=>v)
 const chips=active.map(([id,value])=>[id,value.label||$('f-'+id).selectedOptions[0].text])
 const query=$('q').value.trim()
 if(genre)chips.unshift(['genre',genre])
 if(query)chips.unshift(['query','搜索「'+query+'」'])
 for(const t of selected)chips.push(['tag',t])
 $('toggle').classList.toggle('applied',!!chips.length);$('active').textContent=chips.length||''
 aiStatus.textContent=selected.size?'已选 '+selected.size+' 项':'不限'
 clearAI.hidden=!selected.size
 const level=$('f-level').value
 const keep=level&&chips.length>1?'<button class="textbtn" id="keepLevel">'+(level==='maybe'?'只看福利候选':'只保留内容标记')+'</button>':''
 const reset=$('filters').hidden?'<button class="textbtn reset">重置筛选</button>':''
 $('picked').innerHTML=chips.length?chips.map(([key,t])=>'<button data-drop="'+key+'" data-value="'+esc(t)+'" aria-label="移除'+esc(t)+'"><span>'+esc(t)+'</span>'+icon('x')+'</button>').join('')+keep+reset:''
 for(let b of $$('[data-tag],[data-genre]')){
  const on=b.dataset.tag?selected.has(b.dataset.tag):genre===b.dataset.genre;b.classList.toggle('chosen',on);b.setAttribute('aria-pressed',on)
 }
 return active
}
function cover(x,card){
 const hide=masked(x)&&!revealed.has(x.id)
 const overlay=card?'<span class="score'+(x.s>=85?' top':'')+'" title="综合分 / 100">'+icon('star')+score(x)+'</span>':''
 const common='<span aria-hidden="true" class="placeholder">'+esc(x.n)+'</span>'+(x.poster?'<img alt="'+esc(x.n)+'封面" loading="'+(card?'lazy':'eager')+'" decoding="async" src="'+art(x.poster)+'">':'')
 const msg='<span class="placeholder restricted">'+icon('hide')+esc(contentName(x))+'</span>'
 return '<span class="cover">'+(hide?msg:common)+overlay+'</span>'
}
function card(x){
 let sub=[x.year,x.seriesKey?seasonTitle(x):'',...x.genres.slice(0,x.seriesKey?1:2)].filter(Boolean)
 return '<article class="card"><button class="openCard" data-open="'+x.id+'" title="'+esc(x.n)+'">'+cover(x,true)+'<b>'+esc(x.n)+'</b><span class="sub">'+esc(sub.join('  ·  '))+'</span></button>'+fav(x.id)+'</article>'
}
function draw(){
 const pages=Math.ceil(shown.length/batch)
 pg=Math.min(pg,pages||1)
 $('shelf').innerHTML=shown.slice((pg-1)*batch,pg*batch).map(card).join('')
 $('nothing').hidden=shown.length>0
 if(!shown.length){
  const empty=(section==='saved'&&!saved.size)||(section==='history'&&!historyIds.length)
  $('nothing').innerHTML=empty?'<h3>'+(section==='saved'?'还没有收藏':'还没有浏览记录')+'</h3><p>'+(section==='saved'?'点封面上的书签，喜欢的番剧就会出现在这里。':'打开番剧详情后，最近看过的作品会出现在这里。')+'</p><button class="primary btn" data-page="all">去发现番剧</button>':'<h3>没有找到匹配的番剧</h3><p>试试减少筛选条件或使用更短的片名。</p><button class="primary btn reset">清除条件</button>'
 }
 let indices=[]
 for(let i=1;i<=pages;i++)if(i===1||i===pages||Math.abs(pg-i)<=1||pg<=2&&i<=4||pg>=pages-1&&i>=pages-3)indices.push(i)
 $('pager').innerHTML=pages<2?'':'<button aria-label="上一页" data-pg="'+(pg-1)+'" '+(pg===1?'disabled':'')+'>'+icon('left')+'</button>'+indices.map((p,i)=>(i&&p>indices[i-1]+1?'<span>…</span>':'')+'<button data-pg="'+p+'" class="'+(pg===p?'chosen':'')+'" '+(pg===p?'aria-current="page"':'')+'>'+p+'</button>').join('')+'<button aria-label="下一页" data-pg="'+(pg+1)+'" '+(pg===pages?'disabled':'')+'>'+icon('right')+'</button>'
}
function render(resetPage=true){
 if(resetPage)pg=1
 const q=$('q').value.trim().split(/\s+/).map(normalize).filter(Boolean),sort=$('sort').value
 const active=filterInfo()
 heroStateChanged()
 const hadHero=!$('hero').hidden
 $('hero').hidden=section!=='all'||!!q.length||!picks.length||!!genre||!!active.length||!!selected.size||sort!=='smart'||pg!==1
 $('heading').textContent=q.length?'搜索结果':headings[section]
 $('library').classList.toggle('historyPage',section==='history')
 activity.paint()
 $('clearHistory').hidden=section!=='history'||!historyIds.length
 $('sort').options[0].text=section==='history'?'浏览时间':section==='saved'?'收藏时间':section==='picks'?'个性化排序':'推荐排序'
 let base=section==='all'?items:(section==='picks'?picksForYou:section==='saved'?[...saved].reverse():historyIds).map(id=>byid.get(id)).filter(Boolean)
 shown=base.filter(x=>(!genre||x.genres.includes(genre))&&q.every(v=>matches(x,v))&&[...selected].every(t=>x.t[t])&&active.every(([id,v])=>filters[id](x,v)))
 const order={smart:(a,b)=>b.best-a.best,score:(a,b)=>b.s-a.s,new:(a,b)=>String(b.date||'').localeCompare(String(a.date||'')),early:(a,b)=>String(a.date||'9999').localeCompare(String(b.date||'9999')),votes:(a,b)=>b.votes-a.votes,trust:(a,b)=>b.c-a.c||b.s-a.s}
 if(sort!=='smart'||section==='all')shown.sort(order[sort])
 if(q.length&&sort==='smart'){
  const rel=x=>q.reduce((n,t)=>n+(normalize(x.n)===t?10:x.nameSearch.includes(t)?3:0),0)
  shown.sort((a,b)=>rel(b)-rel(a))
 }
 $('total').textContent=fmt(shown.length)+' 部'
 draw();personal.paint()
 if(hadHero&&$('hero').hidden&&scrollY>80)scrollLibrary()
}
function reset(keepLevel=false){
 selected.clear();showGroup();genre='';$('q').value=''
 yearMode(false)
 if(!keepLevel)$('sort').value='smart'
 for(const [key] of options)if(!keepLevel||key!=='level')$('f-'+key).value=''
 render()
}
function navigate(s){section=s;if(s!=='all')activity.kick();$$('#nav button').forEach(b=>b.classList.toggle('current',b.dataset.page===s));setPanel(false);$('genres').classList.remove('open');reset();window.scrollTo(0,0)}
function scrollLibrary(){const y=$('library').getBoundingClientRect().top+scrollY-document.querySelector('.mast').offsetHeight;window.scrollTo(0,Math.max(y,0))}
const sites=['AniList','MyAnimeList','Bangumi','TMDB'],urls=['https://anilist.co/anime/','https://myanimelist.net/anime/','https://bgm.tv/subject/','https://www.themoviedb.org/']
const ext=' target="_blank" rel="noreferrer noopener"'
function ratings(x){
 return '<div class="ratings">'+x.r.map(([s,n,date,scope],i)=>{
  const id=String(x.ids[i]||''),link=/^(?:\d+|(?:tv|movie)\/\d+(?:\/season\/\d+(?:\/episode\/\d+)?)?)$/.test(id)
  const content='<strong>'+sites[i]+(link?icon('link'):'')+'</strong><b>'+(s&&n?Number(s.toFixed(2)):'—')+' <small>/ '+(i===0?100:10)+'</small></b><small>'+(s&&n?fmt(n)+' 人评分':'暂无有效评分')+'</small><small>'+esc(date||'')+'</small><small>'+(scope==='series'?'全剧参考':scope==='segment'?'分篇参考':s&&n?'计入综合分':'')+'</small>'
  return link?'<a class="rating" href="'+urls[i]+id+'"'+ext+'>'+content+'</a>':'<div class="rating">'+content+'</div>'
 }).join('')+'</div>'
}
function info(x){
 let syn=esc(x.intro)||(D.starter?'当前使用精简索引。运行元数据更新后可显示简介和角色资料。':'暂无剧情简介。')
 const cut=x.intro.length>225
 if(cut)syn=esc(x.intro.slice(0,218))+'… <button id="readall" class="textbtn">展开全文</button>'
 return '<h3>剧情简介　<small>'+esc(x.source||'')+'</small></h3><p id="summary">'+syn+'</p><h3>四站评分</h3>'+ratings(x)+'<p class="note">各站评分人数可能重合。全剧分和分篇分仅供参考，不计入本季综合分。</p><h3>作品资料</h3><p>'+[x.date&&'开播日期　'+esc(x.date),x.studio.length&&'动画制作　'+esc(x.studio.join(' / ')),x.dur&&'时长　'+esc(x.dur)+' 分钟','统一编号　'+(x.ids[2]?'bgm:'+x.ids[2]:'anilist:'+x.ids[0])+'　 匹配把握'+grade(x.conf),x.alt.length&&'别名　'+esc(x.alt.join(' / '))].filter(Boolean).join('<br>')+'</p>'+(x.flags.length?'<h3>内容标记　<small>'+esc([x.lvl>=2?levels[x.lvl]:'',welfare[x.wt],x.disputed?'分级有争议':''].filter(Boolean).join(' · '))+'</small></h3><p>'+esc(x.flags.join('　 /　 '))+'</p><p class="note">按作品条目判断，不能确认当前文件的剪辑版本。单独的成人标记或用户标签不足以判为里番。</p>':'')
}
function tabBody(index,position=0){
 tab=index
 const x=cur
 $$('#dialog [data-tab]').forEach(b=>{b.classList.toggle('current',+b.dataset.tab===index);b.setAttribute('aria-pressed',+b.dataset.tab===index)})
 let html=''
 if(index===0)html=info(x)
 if(index===3)html=reviewPanel(x,position)
 if($('personal'))$('personal').hidden=index===3
 if(index===1)html=x.cast.map(([n,s])=>'<div class="role"><h3>'+esc(n)+'</h3><p>'+esc(s)+'</p></div>').join('')+'<p class="note">'+(x.cast.length?'来自 Bangumi 角色简介。每部最多展示 4 名主要角色，资料可能透露剧情。':'这部作品暂无主要角色简介。')+'</p>'
 if(index===2)html='<p>本地 BGE 分析了 '+(x.read.s||0)+' 份简介、'+(x.read.c||0)+' 份角色资料和 '+(x.read.r||0)+' 条短评。同时参考 AniList、MAL 与 Bangumi。只列平台名的标签来自站点分类。口碑标签至少有两条不同短评支持，可能存在分歧。</p>'+(x.labels.map(t=>{
   const [confidence,e]=x.t[t]
   return '<div class="airow"><div class="evidence"><b>'+esc(t)+'</b><small>'+esc(tagGroup(t))+' · 把握'+grade(confidence)+'</small></div><p class="note">'+Object.entries(e).map(([type,n])=>({a:'AniList',b:'Bangumi',m:'MAL'}[type]||({c:'角色资料',r:'观众短评',s:'剧情简介'})[type]+' × '+n)).join('　')+'</p></div>'
 }).join('')||'<p class="note">目前没有足够的证据生成标签。</p>')
 $('section').innerHTML=html
 if($('readall'))$('readall').onclick=()=>$('summary').textContent=x.intro
}
function present(){
 const d=$('dialog')
 if(!d.open)d.showModal()
 $('detail').scrollTop=0;$('close').focus({preventScroll:true})
}
const discovery=D.discovery||{},bundles=new Map()
for(const x of items)if(x.seriesKey){
 if(!bundles.has(x.seriesKey))bundles.set(x.seriesKey,[])
 bundles.get(x.seriesKey).push(x)
}
for(const rows of bundles.values())rows.sort((a,b)=>(a.seasonNo||999)-(b.seasonNo||999)||a.partStart-b.partStart||String(a.date).localeCompare(String(b.date)))
const discItems=items.filter(x=>x.discovered).sort((a,b)=>String(b.date).localeCompare(String(a.date)))
const seasonTitle=x=>{
 if(!x.seasonNo)return x.kind||'特别篇'
 const dup=bundles.get(x.seriesKey)?.filter(v=>v.seasonNo===x.seasonNo)||[]
 return '第 '+x.seasonNo+' 季'+(dup.length>1?' · 第 '+(dup.indexOf(x)+1)+' 部分':'')
}
const ranges=ns=>{
 let out=[]
 for(let i=0;i<ns.length;){
  let j=i
  while(j+1<ns.length&&ns[j+1]===ns[j]+1)j++
  out.push(''+ns[i]+(i===j?'':'–'+ns[j]));i=j+1
 }
 return out.join('、')
}
const discCategories=['季度','剧场版','OVA','特别篇','其他']
const discPageSize=20
const audited=items.filter(x=>x.audit||x.identityFixed).sort((a,b)=>a.n.localeCompare(b.n,'zh-CN'))
const audit=discovery.audit
const corrected=audited.filter(x=>x.identityFixed)
const isAuditView=k=>['added','supplement','corrected'].includes(k)
const discView={tab:audit?(audit.works?'added':audit.supplements?'supplement':'review'):'new',completion:'',grouped:true,query:'',category:'',reason:'',ai:'',page:1}
const discCount=n=>Number.isSafeInteger(n)&&n>0?n:0
const discTime=t=>{
 if(!(t>0&&t<1e10))return '待更新'
 const s=new Date(t*1000+28800000).toISOString()
 return s.slice(5,10).replace('-','/')+' '+s.slice(11,16)
}
function auditSummary(){
 if(!audit)return ''
 const count=k=>fmt(discCount(audit[k]))
 const batch=(key,label,num,unit)=>'<button type="button" data-disctab="'+key+'"><span>'+label+'</span><strong>'+fmt(discCount(num))+'</strong> '+unit+'</button>'
 return '<section class="auditTop" aria-label="文件核对结果"><div class="auditTitle"><b>文件核对</b><small>'+discTime(audit.at)+'（UTC+8）</small></div>'+
  '<div class="auditBatches" role="group" aria-label="按核对批次查看">'+batch('added','新增作品',audit.works,'部')+batch('supplement','已有作品补源',audit.supplements,'部')+batch('review','待核对',discCases.length,'组')+'</div>'+
  '<p>已接入 '+count('files')+' 个文件 · 附属资料 '+count('extra')+' 个<br>存疑 '+count('pending')+' 个 · 目录未读完 '+count('unavailable')+' 个</p>'+
  '<small>只核对片源，不自动下载。文件数含同一集的不同版本。</small></section>'
}
const auditKind=x=>x.audit?.kind==='new'?'核对新增':x.audit?.kind==='supplement'?'核对补源':''
function auditRange(x,compact=false){
 const a=x.audit
 if(!a)return ''
 const ep=Array.isArray(a.episodes)?a.episodes.filter(v=>discCount(v)).sort((a,b)=>a-b):[]
 const ns=ranges(ep)
 const coverage=x.fmt==='MOVIE'?'影片':ep.length?(compact&&ns.length>28?'覆盖 '+ep.length+' 集':'第 '+ns+' 集'):'待核对集号'
 return [coverage,a.complete?'覆盖完整':x.ep?'部分覆盖':'总集数待定',fmt(discCount(a.count))+' 个文件'].join(' · ')
}
function auditNotice(x){
 if(!x.audit&&!x.identityFixed)return
 const fixed=x.identityFixed?'编号已修正':''
 const title=[auditKind(x),fixed].filter(Boolean).join(' · ')
 const info=x.audit?'网盘目录 · 本次匹配 '+auditRange(x):''
 const hint=x.auditOnly?(x.fmt==='MOVIE'?'已核对到影片，下载需手动提交。':'仅可下载已核对集数，不追更、不等待补源。'):x.audit?'新增片源需手动下载，原有追更不受影响。':'请按当前作品编号查看片源。'
 const back=discView.tab==='corrected'&&x.identityFixed?'corrected':x.audit?.kind==='new'?'added':x.audit?'supplement':'corrected'
 $('detail').querySelector('.profile').insertAdjacentHTML('afterend','<section class="auditNotice"><div><b>'+esc(title)+'</b>'+(audit?'<button type="button" class="textbtn" data-audit-back="'+back+'">查看同批'+icon('right')+'</button>':'')+'</div>'+(info?'<p>'+esc(info)+'</p>':'')+'<small>'+esc(hint)+'</small></section>')
}
function openAudit(k){
 openDiscovery()
 showCases(k)
 $('discCount').scrollIntoView({block:'center'})
}
function refreshDiscovery(){
 const box=$('discStatus')
 if(!box)return
 const live=personal.inventory?.()
 const s=live?.states?live:discovery.status||{},stats=s.states||{}
 const count=k=>discCount(stats[k])
 const checked=count('done')+count('expired')+count('review')+count('partial')
 const total=discCount(s.total)||Object.values(stats).reduce((n,v)=>n+discCount(v),0)
 const now=Date.now()/1000
 const reason=s.reason,paused=['rate','day','hour','network','verify'].includes(reason)
 const labels={rate:'夸克限流，全部巡检暂停',verify:'全部巡检暂停，请检查夸克登录或验证',day:'今日额度用完，全部巡检暂停',hour:'本小时额度用完，全部巡检暂停',network:'网络异常，全部巡检暂停',busy:'下载或同步优先',ready:'等待巡检',idle:'等待下次巡检',interval:'按间隔巡检',scanning:'巡检中'}
 const next=paused?s.until:s.nextDue||(reason==='idle'?s.until:0)
 const timing=next&&reason!=='verify'?(paused?'最早恢复巡检 ':'下次检查 ')+(next>now?discTime(next):'等待调度'):''
 const badge=(s.at&&now-s.at>600?'上次状态 · ':'')+(labels[reason]||(!total?'暂无巡检记录':'等待下一批'))
 const cells=[['done','已读'],['expired','失效'],['review','需核对'],['pending','待巡检'],['scanning','扫描中'],['deferred','稍后重试']]
 const deferred=count('deferred'),isolated=Math.min(deferred,discCount(s.isolated))
 const retry=s.retryAt>0?(s.retryAt<=now?'已到重试时间 ':'最早重试 ')+discTime(s.retryAt):'等待安排重试'
 const notes=[]
 if(deferred)notes.push((isolated?'连续失败 '+fmt(isolated)+' 条 · ':'')+retry)
 if(count('partial')||s.omitted)notes.push('部分可读 '+fmt(count('partial'))+' 条 · 已跳过 '+fmt(discCount(s.omitted))+' 页目录，将重新检查')
 if(timing)notes.push(timing)
 const html='<div><b>已检查 '+fmt(checked)+' / '+fmt(total)+' 条分享</b><span class="'+(paused?'discPaused':'')+'">'+esc(badge)+'</span></div>'+
  '<progress aria-label="已检查的分享" max="'+Math.max(1,total)+'" value="'+checked+'"></progress>'+
  '<dl class="discStats">'+cells.map(([k,label])=>'<div><dt>'+label+'</dt><dd>'+fmt(count(k))+'</dd></div>').join('')+'</dl>'+
  (notes.length?'<p class="discNotice">'+notes.map(esc).join('<br>')+'</p>':'')+
  '<p>只读目录，不转存或下载。单条失败单独重试，不影响其他链接。</p>'+
  '<small>巡检记录 '+discTime(s.at)+'　作品匹配 '+discTime(discovery.at)+'（UTC+8）</small>'
 const headline=$('discHeadline')
 if(headline)headline.textContent='分享巡检 · '+fmt(checked)+' / '+fmt(total)+' 条 · '+badge
 if(box.lastRender!==html){box.innerHTML=html;box.lastRender=html}
}
function discText(value){
 // Only short, public explanations belong in this view.
 return typeof value==='string'&&value.length<=160&&!/[\\/<>\x00-\x1f]|https?:|pan\.quark|token|cookie|密码|密钥|口令|提取码|[a-z0-9_-]{16,}/i.test(value)?value.trim():''
}
function discTitle(value){
 if(typeof value!=='string'||value.length>160||/[\x00-\x1f<>\\]|(?:^|\s)(?:\/|[a-z]:)|https?:|\/\/|pan\.quark|token|cookie|密码|密钥|口令|提取码|\.(?:mkv|mp4|ass|exe|zip|rar)\b/i.test(value))return ''
 return value.trim()
}
const pendingTitles=(D.pending||[]).map(discTitle).filter(Boolean)
function discCase(row){
 const reason=discText(row.reason)||'关联待核对'
 const category=discCategories.includes(row.category)?row.category:
  /OVA|OAD/i.test(reason)?'OVA':/剧场|电影/.test(reason)?'剧场版':/特别篇|特典/.test(reason)?'特别篇':/季度|分季|分篇/.test(reason)?'季度':'其他'
 const detail=discText(row.detail)
 const suggestions=(Array.isArray(row.suggestions)?row.suggestions:[]).slice(0,3).map(v=>{
  const title=discTitle(v?.title)
  return {title,type:discText(v?.type),year:/^\d{4}$/.test(String(v?.year))?String(v.year):'',basis:discText(v?.basis),strong:v?.level==='strong'}
 }).filter(v=>v.title)
 const aiNote=discText(row.aiNote)
 const ai=!!aiNote||suggestions.some(v=>/\bBGE\b|AI 辅助/i.test(v.basis))
 const noOwner=Number(row.id)===0&&reason==='身份待核对'
 const names=normalize((noOwner?pendingTitles:suggestions.map(v=>v.title)).join('|'))
 return {x:byid.get(Number(row.id)),caseId:typeof row.caseId==='string'?row.caseId:'',noOwner,category,reason,remainingFiles:discCount(row.remainingFiles),detail:detail===reason?'':detail,season:discCount(row.season),suggestions,aiNote,ai,names}
}
// Unconfirmed associations only index existing works. They never become catalog or download IDs.
const discCases=(discovery.review||[]).map(discCase)
const pendingBySeries=new Map(),reviewKey=x=>x.seriesKey||'item/'+x.id
for(const [i,row] of discCases.entries()){
 row.position=i+1
 if(!row.x)continue
 const k=reviewKey(row.x)
 if(!pendingBySeries.has(k))pendingBySeries.set(k,[])
 pendingBySeries.get(k).push(row)
}
function reviewsFor(x){return pendingBySeries.get(reviewKey(x))||[]}
function caseType(row){
 return row.category+(row.season?' · 疑似第 '+row.season+' 季':'')+(row.remainingFiles?' · 剩余 '+fmt(row.remainingFiles)+' 个文件':'')
}
function proposal(v){
 const meta=[v.type,v.year].filter(Boolean).join(' · ')
 const basis=[v.strong?'较强线索':'可能相关',v.basis].filter(Boolean).join(' · ')
 return '<li><strong>'+esc(v.title)+'</strong>'+(meta?'<small>'+esc(meta)+'</small>':'')+'<div>'+esc(basis)+'</div></li>'
}
function reviewPanel(x,position){
 const rows=reviewsFor(x).slice()
 const weight=r=>r.position===position?0:r.x===x?1:2
 rows.sort((a,b)=>weight(a)-weight(b))
 return '<div class="reviewPanel"><div class="reviewTitle"><b>待核对关联 · '+rows.length+' 组</b><button type="button" class="textbtn" data-review-list="'+(position||0)+'">'+(position?'返回待核对列表':'全部待核对')+icon('right')+'</button></div>'+
  '<p>候选片名仅供参考。确认作品和片源前，无法从这里下载。</p>'+
  rows.map(r=>{
   const meta=[r.x!==x?'来自 '+r.x.n:'',r.reason,r.detail].filter(Boolean).join(' · ')
   const hints=r.suggestions.length?'<b class="reviewLabel">'+(r.ai?'AI 建议':'候选作品')+' · '+r.suggestions.length+' 部</b><ul>'+r.suggestions.map(proposal).join('')+'</ul>':'<b class="reviewLabel">暂未确认片名</b>'
   return '<section class="reviewGroup"><div class="reviewTitle"><b>'+esc(caseType(r))+'</b><small>未确认</small></div><p>'+esc(meta)+'</p>'+
    (r.aiNote?'<p class="reviewAI">AI 辅助 · '+esc(r.aiNote)+'</p>':'')+hints+checkCase(r)+'</section>'
  }).join('')+'</div>'
}
function addReviewTab(x){
 const rows=reviewsFor(x)
 if(!rows.length)return
 const tabs=$('detail').querySelector('.tabline')
 tabs.classList.add('withReview')
 const oldTabs=tabs.querySelectorAll('[data-tab]')
 oldTabs[0].innerHTML='概览<span class="tabLong">与评分</span>'
 oldTabs[1].innerHTML='角色<span class="tabLong">资料</span> '+x.cast.length
 const button=document.createElement('button')
 button.type='button';button.dataset.tab='3';button.setAttribute('aria-pressed','false');button.textContent='待核对 '+rows.length
 tabs.append(button)
 const tip=document.createElement('button')
 tip.type='button';tip.className='reviewTip';tip.dataset.reviewTab='true'
 const kinds=[...new Set(rows.map(r=>r.category))].join('、')
 tip.innerHTML='<b>待核对 '+rows.length+' 组</b><span>'+esc(kinds)+'</span>'+icon('right')
 $('detail').querySelector('.profile').after(tip)
}
function focusReview(position=0){
 if(!cur||!reviewsFor(cur).length)return
 tabBody(3,position)
 const tabs=$('detail').querySelector('.tabline')
 tabs.querySelector('[data-tab="3"]').focus({preventScroll:true})
 tabs.scrollIntoView({block:'start'})
}
function returnToCases(position){
 openDiscovery()
 showCases('review')
 const row=$('discReview').querySelector('[data-review-row="'+position+'"]')
 const target=row||$('discQuery')
 target.focus({preventScroll:true})
 target.scrollIntoView({block:'center'})
}
function caseSummary(row){
 const fallback=caseType(row)+' · 片名待确认'
 const candidates=row.suggestions.map(v=>[v.title,v.year].filter(Boolean).join(' ')).join('、')
 const label=candidates?caseType(row)+' · '+(row.ai?'AI 建议':'候选')+'　'+candidates:fallback
 const parts=[row.reason,row.detail,row.aiNote?'AI 辅助 · '+row.aiNote:'']
 const top=row.suggestions[0]
 if(top)parts.push([top.strong?'较强线索':'可能相关',top.basis].filter(Boolean).join(' · '))
 const body='<span><strong>'+esc(row.x?.n||'尚未确认作品')+'</strong><b class="discHint">'+esc(label)+'</b><small>'+esc(parts.filter(Boolean).join(' · '))+'</small></span>'
 const pending=row.noOwner&&pendingTitles.length?'<details class="pendingTitles"><summary>未确认原作 · '+pendingTitles.length+' 部</summary><p>片名来自片库未匹配清单，片源情况尚未确认。</p><ol>'+pendingTitles.map(n=>'<li>'+esc(n)+'</li>').join('')+'</ol></details>':''
 return caseLine(row,row.x?'<button type="button" class="newRow" data-open="'+row.x.id+'" data-review-row="'+row.position+'">'+body+icon('right')+'</button>':'<div class="newRow">'+body+'</div>')+pending
}
function groupCases(rows,q){
 const groups=new Map(),list=[]
 const rank=r=>(q&&r.names.includes(q)?8:0)+(r.suggestions.some(v=>v.strong)?4:0)+(r.suggestions.length?2:0)+(r.ai?1:0)
 for(const row of rows){
  if(!row.x){list.push([row]);continue}
  if(!groups.has(row.x.id)){
   const group=[]
   groups.set(row.x.id,group)
   list.push(group)
  }
  groups.get(row.x.id).push(row)
 }
 for(const group of groups.values())group.sort((a,b)=>rank(b)-rank(a))
 return {list,works:groups.size,unbound:list.length-groups.size}
}
function workSummary(group,q){
 const row=group[0]
 if(!row.x)return caseSummary(row)
 const categories=[...new Set(group.map(r=>r.category))].join('、')
 const remaining=group.reduce((n,r)=>n+r.remainingFiles,0)
 const names=[...new Set(group.flatMap(r=>r.suggestions.map(v=>v.title)))]
 if(q)names.sort((a,b)=>Number(normalize(b).includes(q))-Number(normalize(a).includes(q)))
 const sample=names.slice(0,3).join('、')+(names.length>3?' 等 '+names.length+' 部':'')
 const source=group.some(r=>r.ai&&r.suggestions.length)?'含 AI 建议':'候选片名'
 const caption=sample?source+' · '+sample:row.aiNote||row.detail||row.reason
 return caseLine(group.find(r=>r.caseId),'<button type="button" class="newRow" data-open="'+row.x.id+'" data-review-row="'+row.position+'"><span><strong>'+esc(row.x.n)+'</strong><b class="discHint">'+group.length+' 组 · '+esc(categories)+(remaining?' · 剩余 '+fmt(remaining)+' 个文件':'')+'</b><small>'+esc(caption)+'</small></span>'+icon('right')+'</button>')
}
function openDiscovery(){
 cur=null
 const aiStats=discovery.reviewStats?.aiChecked!=null
 const stats=discovery.reviewStats
 const scan='<section id="discStatus" class="scanhead" aria-label="分享巡检进度"></section>'
 const review=audit?'':'<button data-disctab="review">待核对 '+fmt(discCases.length)+'</button>'
 const fixed=corrected.length?'<button data-disctab="corrected">编号修正 '+fmt(corrected.length)+'</button>':''
 $('detail').innerHTML='<div class="about discover"><h2 id="dialogName">系列发现</h2>'+
  (audit?auditSummary()+'<details class="auditScan"><summary id="discHeadline">分享巡检</summary>'+scan+'</details>':scan)+
  '<div class="discTabs" role="group" aria-label="作品匹配结果"><button data-disctab="new">'+(audit?'网盘补录':'已补录')+' '+fmt(discItems.length)+'</button>'+review+fixed+((discovery.manualCount!=null||discCases.some(r=>r.caseId))?'<button data-confirmed="0">已确认 '+fmt(discCount(discovery.manualCount))+'</button>':'')+'</div>'+
  '<div id="discSummary" hidden>'+(stats?'<b>初始疑点 '+fmt(discCount(stats.raw))+'　自动排除 '+fmt(discCount(stats.filtered))+'　自动匹配 '+fmt(discCount(stats.matched))+'</b>':'')+
  (aiStats?'<b>AI 复核 '+fmt(discCount(stats.aiChecked))+' 组　提出建议 '+fmt(discCount(stats.aiSuggested))+' 组　核实为已收录 '+fmt(discCount(stats.aiResolved))+' 组</b>':'')+
  '<p>筛选数字按疑点组统计。同一原作可有多组关联，点击片名查看候选和依据。未确认的候选不可下载。</p></div>'+
  '<div class="discTools"><label>'+icon('search')+'<input type="search" id="discQuery" maxlength="100" placeholder="搜索作品、别名或候选名" aria-label="搜索作品、别名或候选名"></label><select id="discCoverage" aria-label="按本次核对覆盖筛选" hidden><option value="">全部覆盖情况</option><option value="full">本次覆盖完整</option><option value="partial">本次部分覆盖</option><option value="fixed">编号已修正</option></select><select id="discReason" aria-label="按待核对原因筛选"></select><select id="discAI" aria-label="按 AI 建议筛选"><option value="">全部建议</option><option value="ai">AI 有候选</option><option value="classified">仅 AI 分类</option><option value="strong">较强线索</option><option value="named">有候选片名</option><option value="unknown">暂无候选片名</option></select></div>'+
  '<div id="discGroups" role="group" aria-label="按作品类型筛选"></div><div class="discLayout"><div id="discCount" role="status"></div>'+
  '<div id="discMode" role="group" aria-label="待核对分组方式"><button type="button" data-disc-mode="work">按原作</button><button type="button" data-disc-mode="group">按疑点组</button></div></div>'+
  '<div id="discNew"></div><div id="discReview" hidden></div><div id="discPages"></div></div>'
 $('discQuery').oninput=e=>{discView.query=e.target.value;discView.page=1;drawCases()}
 $('discCoverage').onchange=e=>{discView.completion=e.target.value;discView.page=1;drawCases()}
 $('discReason').onchange=e=>{discView.reason=e.target.value;discView.page=1;drawCases()}
 $('discAI').onchange=e=>{discView.ai=e.target.value;discView.page=1;drawCases()}
 $('discMode').onclick=e=>{
  const b=e.target.closest('button')
  if(!b||b.getAttribute('aria-pressed')==='true')return
  discView.grouped=b.dataset.discMode==='work';discView.page=1;drawCases()
 }
 $('discGroups').onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  discView.category=b.dataset.category;discView.reason='';discView.page=1
  drawCases()
  $('discGroups').querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
 }
 $('discPages').onclick=e=>{
  const b=e.target.closest('button')
  if(!b||b.disabled)return
  discView.page=Number(b.dataset.pageNo)
  drawCases()
  $('discCount').scrollIntoView({block:'start'})
  $('discCount').focus({preventScroll:true})
 }
 $('discCount').tabIndex=-1
 refreshDiscovery()
 showCases(discView.tab)
 present()
}
function showCases(k){
 if(k!==discView.tab)Object.assign(discView,{tab:k,completion:'',query:'',category:'',reason:'',ai:'',page:1})
 const reviewing=k==='review'
 $('discNew').hidden=reviewing
 for(const id of ['discReview','discSummary','discReason','discAI','discMode'])$(id).hidden=!reviewing
 $('discGroups').hidden=!reviewing&&!isAuditView(k)
 $('discCoverage').hidden=k!=='added'&&k!=='supplement'
 $('discCoverage').value=discView.completion
 $('discAI').value=discView.ai
 $('discQuery').value=discView.query
 for(const b of $$('[data-disctab]'))b.setAttribute('aria-pressed',String(b.dataset.disctab===k))
 drawCases()
}
function drawCases(){
 const view=discView,review=view.tab==='review',q=normalize(view.query)
 let summary=''
 const match=x=>!q||x?.nameSearch?.includes(q)
 let rows
 if(review){
  rows=discCases.filter(r=>match(r.x)||r.names.includes(q))
  if(view.ai==='ai')rows=rows.filter(r=>r.ai&&r.suggestions.length)
  if(view.ai==='classified')rows=rows.filter(r=>r.ai&&!r.suggestions.length)
  if(view.ai==='strong')rows=rows.filter(r=>r.suggestions.some(v=>v.strong))
  if(view.ai==='named')rows=rows.filter(r=>r.suggestions.length)
  if(view.ai==='unknown')rows=rows.filter(r=>!r.suggestions.length)
  const categories=['',...discCategories]
  $('discGroups').innerHTML=categories.map(c=>{
   const n=c?rows.filter(r=>r.category===c).length:rows.length
   return '<button data-category="'+c+'" aria-pressed="'+(view.category===c)+'">'+(c||'全部')+' '+fmt(n)+'</button>'
  }).join('')
  if(view.category)rows=rows.filter(r=>r.category===view.category)
  const reasons=new Map()
  for(const r of rows)reasons.set(r.reason,(reasons.get(r.reason)||0)+1)
  if(view.reason&&!reasons.has(view.reason))reasons.set(view.reason,0)
  $('discReason').innerHTML='<option value="">全部原因</option>'+[...reasons].sort((a,b)=>b[1]-a[1]).map(([r,n])=>'<option value="'+esc(r)+'">'+esc(r)+' ('+fmt(n)+')</option>').join('')
  $('discReason').value=view.reason
  if(view.reason)rows=rows.filter(r=>r.reason===view.reason)
  const result=groupCases(rows,q)
  summary=fmt(result.works)+' 部原作 · '+fmt(rows.length)+' 组疑点'+(result.unbound?'（含 '+fmt(result.unbound)+' 组未绑定原作）':'')
  for(const b of $$('[data-disc-mode]'))b.setAttribute('aria-pressed',String((b.dataset.discMode==='work')===view.grouped))
  if(view.grouped)rows=result.list
 }else if(isAuditView(view.tab)){
  const kind=view.tab==='added'?'new':'supplement'
  rows=(view.tab==='corrected'?corrected:audited.filter(x=>x.audit?.kind===kind)).filter(match)
  if(view.completion==='fixed')rows=rows.filter(x=>x.identityFixed)
  if(view.completion==='full')rows=rows.filter(x=>x.audit?.complete)
  if(view.completion==='partial')rows=rows.filter(x=>!x.audit?.complete)
  const categories=['',...new Set(audited.map(x=>x.kind))]
  $('discGroups').innerHTML=categories.map(c=>{
   const n=c?rows.filter(x=>x.kind===c).length:rows.length
   return '<button type="button" data-category="'+esc(c)+'" aria-pressed="'+(view.category===c)+'">'+esc(c||'全部')+' '+fmt(n)+'</button>'
  }).join('')
  if(view.category)rows=rows.filter(x=>x.kind===view.category)
  const sum=rows.reduce((n,x)=>n+discCount(x.audit?.count),0)
  const categoriesText={added:'新增作品',supplement:'已有作品补源',corrected:'编号修正'}
  summary=categoriesText[view.tab]+' · '+fmt(rows.length)+' 部'+(sum?' · 接入 '+fmt(sum)+' 个文件':'')
 }else rows=discItems.filter(match)
 const pages=Math.max(1,Math.ceil(rows.length/discPageSize))
 view.page=Math.min(pages,Math.max(1,view.page))
 const first=(view.page-1)*discPageSize
 $('discCount').textContent=(summary||'共 '+fmt(rows.length)+' 部补录作品')+(pages>1?' · 第 '+view.page+' / '+pages+' 页':'')
 const list=rows.slice(first,first+discPageSize).map(row=>{
  if(review)return view.grouped?workSummary(row,q):caseSummary(row)
  const x=row
  if(isAuditView(view.tab)){
   const meta=[x.year,x.kind,x.seasonNo&&seasonTitle(x),x.identityFixed&&'编号已修正'].filter(Boolean)
   const range=auditRange(x,true)
   return '<button type="button" class="newRow" data-open="'+x.id+'"><span><strong>'+esc(x.n)+'</strong><small>'+esc(meta.join(' · '))+'</small>'+(range?'<b class="discHint">'+esc(range)+'</b>':'')+'</span>'+icon('right')+'</button>'
  }
  const note=[x.year,seasonTitle(x),x.manualUnavailable?'片源不可用':x.manualConfirmed?'手动收录':x.infoOnly?'仅资料与片源':x.verifiedExtra?'已核对片源':x.coverage?.length?x.coverage.length+' 集有源':'片源待核对']
  const label='<span><strong>'+esc(x?.n||'尚未确认作品')+'</strong><small>'+esc(note.filter(Boolean).join(' · '))+'</small></span>'
  return x?'<button type="button" class="newRow" data-open="'+x.id+'">'+label+icon('right')+'</button>':'<div class="newRow">'+label+'</div>'
 }).join('')
 $('discNew').innerHTML=review?'':list||'<p>暂无符合条件的作品</p>'
 $('discReview').innerHTML=review?list||'<p>暂无符合条件的待核对关联</p>':''
 $('discPages').innerHTML=pages<=1?'':'<button data-page-no="'+(view.page-1)+'" '+(view.page<=1?'disabled':'')+'>上一页</button><span>'+view.page+' / '+pages+'</span><button data-page-no="'+(view.page+1)+'" '+(view.page>=pages?'disabled':'')+'>下一页</button>'
}
function checkCase(row){
 return row?.caseId?'<button type="button" class="reviewCheck" data-check-case="'+row.position+'">核对文件</button>':''
}
function caseLine(row,button){
 return row?.caseId?'<div class="reviewLine">'+button+checkCase(row)+'</div>':button
}
function mountReviewManager(){
 const kinds={TV:'剧集',MOVIE:'剧场版',OVA:'OVA',SPECIAL:'特别篇'}
 const editor=document.createElement('dialog')
 editor.id='reviewEditor';editor.setAttribute('aria-labelledby','mrTitle')
 document.body.appendChild(editor)
 const pageSize=40,limit=200,cacheKey='fanyu.manual.after'
 let revision=0,busy=false,session=null,list=[],requestAgain
 const size=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':n>=1e3?(n/1e3).toFixed(1)+' KB':n>0?n+' B':'大小未知'
 const option=(value,label)=>'<option value="'+esc(value)+'">'+esc(label)+'</option>'
 const movie=()=>$('mrType').value==='MOVIE'
 const validEpisode=n=>Number.isInteger(n)&&n>=1&&n<=999
 const fail=e=>e.name==='TimeoutError'?'请求超时，请先在「已确认」中检查结果。':e instanceof TypeError?'无法连接服务，请稍后重试。':e.message
 function showError(msg){
  $('mrError').hidden=!msg
  $('mrError').textContent=msg||''
 }
 function shell(title){
  session=null;list=[]
  editor.innerHTML='<div class="mrFrame"><div class="mrHead"><h2 id="mrTitle">'+esc(title)+'</h2><button type="button" data-mr="close" aria-label="关闭核对面板">'+icon('x')+'</button></div>'+
   '<div id="mrMain"><p class="mrEmpty" role="status">正在读取本地巡检记录…</p></div><div id="mrError" role="alert" hidden></div><div id="mrFoot" hidden></div></div>'
  if(!editor.open)editor.showModal()
 }
 function setBusy(v){
  busy=v
  editor.setAttribute('aria-busy',String(v))
  $('mrMain').inert=v
  editor.querySelectorAll('.mrHead button,#mrFoot button').forEach(b=>b.disabled=v)
 }
 async function load(row,focusId=0){
  if(busy)return
  const seq=++revision
  requestAgain=()=>load(row,focusId)
  shell(row?'手动核对':'已确认的作品')
  try{
   const data=await personal.reviewRequest(row?'manualReview':'manualList',row?{caseId:row.caseId}:{})
   if(seq!==revision||!editor.open)return
   if(!data){editor.close();return}
   if(row)edit(row,data);else showList(data.items||[],focusId)
  }catch(e){
   if(seq!==revision||!editor.open)return
   $('mrMain').innerHTML='<div class="mrEmpty"><p>'+esc(fail(e))+'</p><button type="button" data-mr="retry">重新读取</button></div>'
  }
 }
 function edit(row,data){
  if(data.caseId!==row.caseId||!Array.isArray(data.files))throw Error('巡检记录已更新，请刷新页面后重试。')
  const files=data.files.map((f,index)=>{
   const video=/\.(mkv|mp4|webm|avi|ts|m4v|mov)$/i.test(f.name)
   const archive=/\.(exe|7z|rar|zip|ddrt\.jpg)$/i.test(f.name)
   const available=(video||archive)&&f.available===true
   return {...f,index,available,archive,episode:validEpisode(+f.episode)?+f.episode:0,
    why:available?(archive?'压缩包':''):f.why||(video||archive?'片源暂不可用':'不支持该文件类型'),find:normalize([f.path,f.name,f.suggestedTitle,f.reviewNote].join(' '))}
  })
  const collate=new Intl.Collator('zh-CN',{numeric:true})
  const order=files.slice().sort((a,b)=>a.source-b.source||collate.compare(a.path,b.path)||collate.compare(a.name,b.name))
  const candidates=row.noOwner?[]:data.candidates||[],usable=files.filter(f=>f.available)
  const shares=new Map()
  if(row.noOwner)for(const f of order)if(!shares.has(f.source))shares.set(f.source,f.path||f.name)
  const sharePicker=shares.size?'<label class="mrField">网盘分享<select id="mrShare">'+option('','全部分享 · '+shares.size+' 个')+[...shares].map(([num,label])=>option(num,'分享 '+num+' · '+label.slice(0,60))).join('')+'</select></label>':''
  if(usable.length===1&&!usable[0].episode)usable[0].episode=1
  const related=row.x?discCases.filter(r=>r.caseId&&r.x===row.x):[row]
  session={row,data,files,order,candidates,page:1,share:'',chosen:new Set(),visible:[],usable:usable.length}
  const group=related.length>1?'<label class="mrField">待核对组<select id="mrGroup">'+related.map(r=>option(r.position,caseType(r)+' · '+r.reason)).join('')+'</select></label>':''
  $('mrMain').innerHTML='<div class="mrIntro"><strong>'+esc(row.x?.n||'原作尚未确认')+'</strong><p>'+esc([caseType(row),row.reason,row.detail].filter(Boolean).join(' · '))+'</p></div>'+group+
   '<div class="mrFields"><label class="mrField mrWide"'+(candidates.length?'':' hidden')+'>候选作品<select id="mrCandidate">'+option('','手动填写')+candidates.map((c,i)=>option(i,[c.title,c.year,kinds[c.type],c.episodes?c.episodes+' 集':'',c.level==='strong'?'较强线索':c.level==='related'?'仅关联作品':'可能相关'].filter(Boolean).join(' · '))).join('')+'</select></label>'+
   '<p id="mrBasis" class="mrWide"></p><label class="mrField mrWide">作品名<input id="mrName" autocomplete="off" maxlength="120" placeholder="填写要收录的作品名"></label>'+
   '<label class="mrField">类型<select id="mrType">'+Object.entries(kinds).map(([k,v])=>option(k,v)).join('')+'</select></label>'+
   '<label class="mrField" id="mrSeasonField">季号<input id="mrSeason" type="number" min="1" max="99" inputmode="numeric"></label>'+
   '<label class="mrField">年份（选填）<input id="mrYear" inputmode="numeric" maxlength="4" placeholder="YYYY"></label></div>'+
   '<div class="mrSubhead"><b>选择文件</b><small>共 '+fmt(files.length)+' 个 · 可选 '+fmt(usable.length)+' 个</small></div>'+
   sharePicker+'<p id="mrRule"></p><div class="mrTools"><input id="mrFind" aria-label="搜索文件、目录或建议片名" type="search" placeholder="搜索文件、目录或建议片名" maxlength="120" autocomplete="off">'+
   '<label><input id="mrSelected" type="checkbox">只看已选</label></div>'+
   '<div class="mrTools mrTools2"><button type="button" data-mr="page" id="mrPageSelect">选中本页</button><button type="button" data-mr="number" id="mrNumber">按文件顺序编号</button><button type="button" data-mr="clear" id="mrClear">清空选择</button></div>'+
   '<div id="mrFiles"></div><div id="mrPages"></div>'
  $('mrFoot').hidden=false
  $('mrFoot').innerHTML='<div><b id="mrTotal" role="status"></b><small id="mrHint"></small><small class="mrWarn" id="mrArchive" hidden>仅解压单视频包，不运行 EXE。包含多集、密码不匹配或无法安全解压时不会入库。</small></div><button type="button" id="mrConfirm" data-mr="confirm">确认收录</button>'
  if($('mrGroup'))$('mrGroup').value=String(row.position)
  $('mrName').value=row.noOwner?'':data.title||''
  $('mrYear').value=data.year||''
  $('mrSeason').value=data.season||row.season||1
  $('mrType').value=Object.hasOwn(kinds,data.type)?data.type:'SPECIAL'
  $('mrBasis').textContent=row.noOwner?'部分正片可能已收录。请先核对片名和文件，每次只选择同一分享内的一部作品。':candidates.length?'可选择候选填写作品资料，也可以自行修改。':'暂无候选，请核对文件后填写作品资料。'
  renderFiles()
 }
 function renderFiles(){
  const s=session,m=movie(),q=normalize($('mrFind').value),only=$('mrSelected').checked
  const rows=s.order.filter(f=>(!s.share||String(f.source)===s.share)&&(!only||s.chosen.has(f.index))&&(!q||f.find.includes(q)))
  const pages=Math.max(1,Math.ceil(rows.length/pageSize))
  s.page=Math.max(1,Math.min(s.page,pages))
  s.visible=rows.slice((s.page-1)*pageSize,s.page*pageSize)
  $('mrSeasonField').hidden=$('mrType').value!=='TV'
  $('mrRule').textContent=m?'剧场版只选一个文件，按第 1 集收录。':'同一作品最多选择 200 个文件。集号可改为 1 至 999，不能重复。'
  $('mrPageSelect').hidden=m||only||s.row.noOwner&&!s.share
  $('mrNumber').hidden=m
  let folder=''
  $('mrFiles').innerHTML=s.visible.map(f=>{
   const key='分享 '+f.source+' · '+(f.path||'根目录')
   const head=key===folder?'':'<div class="mrFolder">'+esc(key)+'</div>'
   folder=key
   const checked=s.chosen.has(f.index)
   const check='<input type="checkbox" data-mr-file="'+f.index+'" '+(checked?'checked ':'')+(f.available?'':'disabled')+'>'
   const ep=m||!f.available?'':'<label class="mrEpisode">集号<input type="number" min="1" max="999" inputmode="numeric" data-mr-ep="'+f.index+'" value="'+(f.episode||'')+'" aria-label="集号 '+esc(f.name)+'" '+(checked?'':'disabled')+'></label>'
   const suggest=discTitle(f.suggestedTitle),reason=discText(f.reviewNote)
   const notes=[suggest?'建议片名 · '+suggest:'',reason].filter(Boolean).map(s=>'<small class="mrReviewNote">'+esc(s)+'</small>').join('')
   return head+'<div class="mrFile'+(f.available?'':' mrOff')+'"><label>'+check+'<span>'+esc(f.name)+'<small>'+esc([size(f.size),f.why].filter(Boolean).join(' · '))+'</small>'+notes+'</span></label>'+ep+'</div>'
  }).join('')||'<p class="mrEmpty">'+(s.files.length?'没有符合筛选条件的文件。':'未找到目录记录，请等待下一次巡检。')+'</p>'
  $('mrPages').innerHTML=pages>1?'<button data-mr="prev" '+(s.page===1?'disabled':'')+'>上一页</button><span>'+s.page+' / '+pages+'</span><button data-mr="next" '+(s.page===pages?'disabled':'')+'>下一页</button>':''
  validate()
 }
 function validate(){
  const s=session,m=movie(),selected=s.order.filter(f=>s.chosen.has(f.index)),nums=new Set()
  const title=$('mrName').value.trim(),type=$('mrType').value,season=type==='TV'?+$('mrSeason').value:0,year=$('mrYear').value.trim()
  let issue=''
  if(!s.usable)issue='没有可用文件，请等待片源更新。'
  else if(!selected.length)issue='请先选择要收录的文件。'
  else if(m&&selected.length!==1)issue='剧场版只能选择一个视频。'
  else if(selected.length>limit)issue='一次最多收录 200 个文件。'
  else if(s.row.noOwner&&new Set(selected.map(f=>f.source)).size>1)issue='一次只能收录同一分享中的文件。'
  else if(!title)issue='请填写作品名。'
  else if(type==='TV'&&(!validEpisode(season)||season>99))issue='请填写 1 至 99 的季号。'
  else if(year&&!/^(?:19|20)\d\d$/.test(year))issue='请填写 1900 至 2099 年或留空。'
  const files=selected.map(f=>{
   const episode=m?1:f.episode
   if(!issue&&!validEpisode(episode))issue='请将已选文件的集号设为 1 至 999。'
   if(!issue&&nums.has(episode))issue='第 '+episode+' 集重复，请调整集号或取消多选。'
   nums.add(episode)
   return {id:f.id,episode}
  })
  const available=s.visible.filter(f=>f.available)
  $('mrPageSelect').disabled=!available.length
  $('mrPageSelect').textContent=available.length&&available.every(f=>s.chosen.has(f.index))?'取消本页':'选中本页'
  $('mrNumber').disabled=$('mrClear').disabled=!selected.length
  $('mrTotal').textContent='已选 '+selected.length+' 个 · '+(selected.length?size(selected.reduce((sum,f)=>sum+f.size,0)):'0 B')
  $('mrArchive').hidden=!selected.some(f=>f.archive)
  $('mrHint').textContent=issue||'只收录作品和片源，不会自动下载。'
  $('mrHint').classList.toggle('mrWarn',!!issue&&selected.length>0)
  $('mrConfirm').disabled=busy||!!issue
  if(issue)return null
  const payload={caseId:s.row.caseId,revision:s.data.revision,title,type,season,files}
  if(year)payload.year=year
  const c=s.candidates[$('mrCandidate').value]
  if(c)payload.candidateId=c.id
  return payload
}
 function showList(rows,focusId){
  list=rows.slice().sort((a,b)=>Number(+b.id===focusId)-Number(+a.id===focusId))
  $('mrMain').innerHTML='<p class="mrIntro">已手动收录 '+list.length+' 项。撤销只解除本次关联，不会删除已下载的视频。</p>'+
   (list.map((item,i)=>{
    const name=byid.get(Number(item.owner))?.n||''
    const note=[kinds[item.type],item.type==='TV'?'第 '+item.season+' 季':'',name?'原作 '+name:'',item.count+' 个文件'].filter(Boolean).join(' · ')
    return '<section class="mrRecord"><div class="mrSubhead"><strong>'+esc(item.title)+'</strong><small class="'+(item.available?'':'mrWarn')+'">'+(item.available?'已确认':'片源不可用')+'</small></div><p>'+esc(note)+'</p>'+
     '<details><summary>查看文件</summary>'+((item.files||[]).map(f=>'<div class="mrSaved"><small>'+esc(f.path)+'</small>'+esc(f.name)+'<small>'+esc(['第 '+f.episode+' 集',size(f.size),f.available?'':'缺源'].filter(Boolean).join(' · '))+'</small></div>').join('')||'<p>没有可用的目录记录。</p>')+'</details>'+
     '<div class="mrRecordActions"><button type="button" data-mr="view" data-index="'+i+'">查看作品</button><button type="button" data-mr="undo" data-index="'+i+'">撤销收录</button></div></section>'
   }).join('')||'<p class="mrEmpty">还没有手动确认的作品。</p>')
 }
 function reload(id){
  try{sessionStorage.setItem(cacheKey,JSON.stringify({id,time:Date.now()}))}catch{}
  location.reload()
 }
 async function save(params,undo=false){
  if(!params||busy)return
  showError('');setBusy(true)
  if(!undo)$('mrConfirm').textContent='正在收录…'
  try{
   const reply=await personal.reviewRequest(undo?'manualUndo':'manualConfirm',params)
   if(!reply){editor.close();return}
   if(!undo&&!Number.isSafeInteger(+reply.id))throw Error('未获取到作品编号，请重新查看已确认列表。')
   reload(undo?0:+reply.id)
  }catch(e){
   setBusy(false)
   if(session){
    $('mrConfirm').textContent='确认收录'
    validate()
   }
   showError(fail(e))
   const retry=document.createElement('button')
   retry.dataset.mr='retry';retry.textContent='重新读取'
   $('mrError').append(retry)
  }
 }
 function chooseCandidate(){
  const s=session,v=s.candidates[$('mrCandidate').value]
  $('mrBasis').textContent=[v?.level==='related'?'仅为关联作品，请自行核对文件信息。':'',v?.basis].filter(Boolean).join(' ')||'请确认作品名、类型和年份。'
  if(!v)return
  $('mrName').value=v.title||''
  if(Object.hasOwn(kinds,v.type))$('mrType').value=v.type
  $('mrYear').value=v.year||''
  renderFiles()
 }
 function editMetadata(){
  if($('mrCandidate').value){
   $('mrCandidate').value=''
   $('mrBasis').textContent='资料已修改，将按手动填写的作品收录。'
  }
 }
 function changePick(indices,add){
  const s=session
  if(add&&s.row.noOwner&&indices.length){
   const share=String(s.files[indices[0]].source)
   if((s.share&&s.share!==share)||indices.some(i=>String(s.files[i].source)!==share)){
    renderFiles()
    showError('一次只能选择同一分享中的文件。')
    return
   }
   if(!s.share){s.share=share;$('mrShare').value=share;s.page=1}
  }
  if(movie()&&add)s.chosen.clear()
  const n=indices.filter(i=>!s.chosen.has(i)).length
  if(add&&s.chosen.size+n>limit){
   renderFiles()
   showError('一次最多选择 200 个文件，当前还可选 '+(limit-s.chosen.size)+' 个。')
   return
  }
  for(const i of indices){
   if(add&&s.files[i].available)s.chosen.add(i)
   else s.chosen.delete(i)
  }
  renderFiles()
 }
 editor.oninput=e=>{
  const t=e.target,s=session
  if(!s||busy)return
  if(t.id==='mrFind'){s.page=1;renderFiles();return}
  if(t.dataset.mrEp!==undefined)s.files[+t.dataset.mrEp].episode=Number(t.value)
  else if(['mrName','mrSeason','mrYear'].includes(t.id))editMetadata()
  else return
  showError('');validate()
 }
 editor.onchange=e=>{
  const t=e.target,s=session
  if(!s||busy)return
  showError('')
  if(t.id==='mrCandidate')chooseCandidate()
  if(t.id==='mrType'){editMetadata();renderFiles()}
  if(t.id==='mrSelected'){s.page=1;renderFiles()}
  if(t.id==='mrShare'){
   if(s.chosen.size&&!confirm('切换分享会清空当前选择，继续吗？')){t.value=s.share;return}
   s.share=t.value;s.chosen.clear();s.page=1
   $('mrSelected').checked=false
   renderFiles()
  }
  if(t.id==='mrGroup'){
   if(s.chosen.size&&!confirm('切换待核对组会清空当前选择，继续吗？')){t.value=String(s.row.position);return}
   load(discCases[+t.value-1])
  }
  if(t.dataset.mrFile!==undefined)changePick([+t.dataset.mrFile],t.checked)
 }
 editor.onclick=e=>{
  const button=e.target.closest('[data-mr]')
  if(!button||button.disabled||busy)return
  const action=button.dataset.mr,s=session,item=list[+button.dataset.index]
  if(action==='close'){editor.close();return}
  if(action==='retry'){requestAgain();return}
  if(action==='view'){
   editor.close()
   if(byid.has(+item.id))open(+item.id,true);else reload(+item.id)
   return
  }
  if(action==='undo'){
   if(confirm('撤销《'+item.title+'》的手动收录？已下载的视频会保留。'))save({decisionId:item.decisionId},true)
   return
  }
  if(!s)return
  showError('')
  if(action==='confirm'){save(validate());return}
  if(action==='page'){
   const indices=s.visible.filter(f=>f.available).map(f=>f.index)
   changePick(indices,indices.some(i=>!s.chosen.has(i)))
   return
  }
  if(action==='clear'){s.chosen.clear();$('mrSelected').checked=false}
  if(action==='number')s.order.filter(f=>s.chosen.has(f.index)).forEach((f,i)=>{f.episode=i+1})
  if(action==='prev'||action==='next')s.page+=action==='prev'?-1:1
  renderFiles()
  if(action==='prev'||action==='next')$('mrFiles').scrollIntoView({block:'start'})
 }
 editor.oncancel=e=>{if(busy)e.preventDefault()}
 editor.onclose=()=>{
  if(editor.open)return
  revision++;session=null;list=[];requestAgain=null
  editor.replaceChildren()
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('[data-check-case],[data-confirmed]')
  if(!b||busy)return
  if(b.dataset.confirmed!==undefined)load(null,+b.dataset.confirmed)
  else load(discCases[+b.dataset.checkCase-1])
 })
 try{
  const after=JSON.parse(sessionStorage.getItem(cacheKey)||'null')
  sessionStorage.removeItem(cacheKey)
  if(after&&Date.now()-after.time<120000){
   setTimeout(()=>{
    if(after.id&&byid.has(after.id)){
     open(after.id,true)
     toast('已收录，可在详情中选择下载')
    }else{
     openDiscovery()
     load(null,after.id)
    }
   },0)
  }
 }catch{}
}
function seasons(x,refresh=false){
 const arr=bundles.get(x.seriesKey)||(x.coverage?[x]:[])
 if(x.audit&&arr.length===1)return
 if(!arr.length)return
 let el=$('seriesBox')
 if(!el){
  if(refresh)return
  el=document.createElement('section');el.id='seriesBox';el.setAttribute('aria-label','系列作品')
  document.querySelector('.profile').after(el)
 }
 const mixed=arr.some(v=>v.verifiedExtra||v.manualConfirmed||v.audit)
 const lines=arr.map(v=>{
  const lib=personal.season?.(v.id)
  const have=lib?.total||0,watched=lib?.done?'已看完':lib?.seen?'看过':lib?.count?'已看 '+lib.count+' 集':'未看'
  const cov=v.coverage?.length,goal=v.manualEpisodes?.length||v.ep||0
  const avail=cov?'片源 '+cov+(goal?' / '+goal:'')+' 集':goal?'共 '+goal+' 集 · 待核对':'片源待核对'
  if(mixed){
   const status=v.manualUnavailable?'片源不可用':v.verifiedExtra?(have?'已入库':cov?'片源已核对':'片源待核对'):lib?'入库 '+have+(goal?' / '+goal:'')+' 集':avail
   const sub=[auditKind(v),status,lib?watched:''].filter(Boolean).join(' · ')
   return '<button type="button" class="sCard" data-open="'+v.id+'" '+(v===x?'aria-current="true" disabled':'')+' title="'+esc(v.n)+'"><span><b>'+esc(seasonTitle(v))+'</b><small>'+esc(v.year)+'</small></span><strong>'+esc(v.n)+'</strong><small>'+esc(sub)+'</small></button>'
  }
  return '<button class="sCard" data-open="'+v.id+'" '+(v===x?'aria-current="true" disabled':'')+' title="'+esc(v.n)+'"><span><b>'+esc(seasonTitle(v))+'</b><small>'+esc(v.year)+'</small></span><strong>'+esc(avail)+'</strong><small>'+esc(lib?'入库 '+have+' · '+watched:v.discovered?'网盘补录':'查看详情')+'</small></button>'
 }).join('')
 const eligible=personal.plan?.(arr)||[]
 const note=x.coverage?.length&&!x.audit?'<div class="sFoot"><span>'+esc(x.manualConfirmed?'手动收录 · ':x.discovered?'自动补录 · ':'')+esc(x.shareCount)+' 个分享 · '+(x.seasonNo?'片源第 '+esc(ranges(x.coverage))+' 集':'已定位片源')+(x.infoOnly?' · 仅展示资料':'')+'</span></div>':''
 const html='<header><b>'+icon('library')+' 系列作品 <small>'+arr.length+'</small></b>'+(!x.verifiedExtra&&!x.auditOnly&&eligible.length>1?'<button type="button" class="textbtn" data-batch="'+x.id+'">'+(mixed?'补齐正片':'补齐系列')+'</button>':'')+'<button type="button" class="textbtn" data-discover="true">系列发现 '+icon('right')+'</button></header><div class="sCards'+(mixed?' sMix':'')+'">'+lines+'</div>'+note
 if(el.lastRender===html)return
 el.lastRender=html;el.innerHTML=html
}
function startBatch(id){
 const rows=bundles.get(byid.get(+id)?.seriesKey)
 if(rows)personal.batch(rows)
}

function open(id,restore=false){
 cur=byid.get(id);if(!cur)return
 const x=cur
 if(!restore){historyIds=[id,...historyIds.filter(k=>k!==id)].slice(0,150);activity.enqueue('visit',id)}
 const facts=[x.year,x.kind,x.ep&&x.kind!=='剧场版'?(x.manualEpisodes?.length||x.ep)+' 集':'',statuses[x.st]].filter(Boolean)
 $('detail').innerHTML='<div class="profile">'+(x.poster&&!masked(x)?'<img class="glow" alt="" aria-hidden="true" src="'+art(x.poster)+'">':'')+'<div id="profileArt">'+cover(x,false)+(masked(x)?'<button id="unmask" class="textbtn" style="margin:9px 0">'+(revealed.has(x.id)?'收起封面':'显示封面')+'</button>':'')+'</div><div><h2 id="dialogName">'+esc(x.n)+'</h2><div class="jname">'+esc(x.j===x.n?x.alt[0]:x.j)+'</div><div class="facts">'+facts.map(esc).join('<span class="sep"></span>')+'</div><div class="infotags">'+x.genres.map(g=>'<span>'+esc(g)+'</span>').join('')+(x.lvl===2?'<span class="risk">成人相关</span>':x.wt===1?'<span>福利候选</span>':x.wt===3?'<span>强佐证</span>':'')+'</div><div class="numline"><span class="num">'+icon('star')+score(x)+'</span><small>综合分 · 可信度'+grade(x.c)+'</small>'+fav(id,'btn primary',true)+'</div></div></div><div class="tabline">'+['概览与评分','角色资料 '+x.cast.length,'AI 标签 '+x.labels.length].map((t,i)=>'<button data-tab="'+i+'">'+t+'</button>').join('')+'</div><div id="section" class="section"></div>'
 tabBody(0);personal.profile(x);seasons(x);addReviewTab(x);auditNotice(x)
 if(x.manualConfirmed)$('detail').querySelector('.profile').insertAdjacentHTML('afterend','<button type="button" class="reviewTip" data-confirmed="'+x.id+'"><b>手动收录</b><span>'+(x.manualUnavailable?'片源不可用 · ':'')+'查看文件与撤销</span>'+icon('right')+'</button>')
 present()
}
function about(){
 cur=null;const m=D.metrics
 $('detail').innerHTML='<div class="about"><h2 id="dialogName">关于番屿</h2><p>'+(location.protocol==='file:'?'本地快照':'番屿 · Fanyu')+'　'+esc(D.time.replace('T',' '))+'</p><h3>作品与来源</h3><p>'+fmt(m.entries)+' 条资源中，'+fmt(m.matched)+' 条已匹配，含网盘补录 '+(discovery.added||0)+' 部，去重后有 '+fmt(m.works)+' 个作品及分季条目。'+fmt(m.four_ids)+' 个具备四站编号，'+fmt(m.complete_scores)+' 个有四站评分和人数，'+fmt(m.ai_labeled)+' 个有 AI 标签。点击详情中的各站评分可访问原条目。</p><details><summary>另有 '+m.hold+' 条资源待核对</summary><ol>'+D.pending.map(v=>'<li>'+esc(v)+'</li>').join('')+'</ol></details><h3>评分与排序</h3><p>综合分满分 100。按站点、评分人数和时效加权，小样本向 70 分收缩。可信度还参考来源分歧与匹配把握。按评分人数排序时取单一有效来源的最高人数，避免重复相加。推荐排序以人工精选开头，随后结合综合分、可信度和上映年份。</p><h3>内容和隐私</h3><p>角色与简介保留来源语言，部分为日文。内容标记参考 AniList、MyAnimeList、Bangumi 和去重短评，不能确认具体版本或年龄分级。没有标记也不保证适合所有观众。登录或连接个人片库后，收藏和最近浏览会合并到 NAS，并在设备间同步。最近浏览保留 150 部，清空后所有已连接设备都会同步清空。未连接时仅保存在本机。浏览记录独立于 Jellyfin 观看进度。</p><h3>资料来源</h3><p>'+[['AniList 周快照','https://github.com/eiryui/AniList-DB-Dump'],['Bangumi 存档','https://github.com/bangumi/Archive'],['MyAnimeList 缓存','https://github.com/personalaccount5-oss/mal-anime-data'],['TMDB','https://www.themoviedb.org/']].map(([n,u])=>'<a href="'+u+'"'+ext+'>'+n+'</a>').join('　·　')+'</p><p>图片来自 AniList 与 TMDB，版权归各自权利人所有。This product uses the TMDB API but is not endorsed or certified by TMDB.</p></div>'
 present()
}
$('dialog').addEventListener('close',()=>{if(section==='history')render(false);cur=null})
$('close').onclick=()=>$('dialog').close()
$('dialog').addEventListener('click',e=>{if(e.target===$('dialog'))$('dialog').close()})
$('about').onclick=$('credits').onclick=about
$('toggle').onclick=()=>setPanel($('filters').hidden)
$('more').onclick=()=>{let expanded=$('genres').classList.toggle('open');$('more').setAttribute('aria-expanded',expanded);filterInfo()}
$('clearHistory').onclick=()=>{
 const msg=activity.linked()?'清空所有已连接设备的最近浏览记录？收藏和 Jellyfin 观看进度会保留。':'清空当前浏览器中的最近浏览记录？'
 if(confirm(msg)){historyIds=[];activity.enqueue('clear');render()}
}
$('q').oninput=()=>{render();window.scrollTo(0,0)}
$('sort').onchange=()=>render()
$('selectors').onchange=e=>{
 if(e.target===yearSelect&&yearSelect.value==='range')yearMode(true)
 if((e.target===yearFrom||e.target===yearTo)&&yearFrom.value&&yearTo.value&&yearFrom.value>yearTo.value){
  const first=yearFrom.value
  yearFrom.value=yearTo.value
  yearTo.value=first
  toast('已按年份先后排列')
 }
 render()
 if(e.target===yearSelect&&yearSelect.hidden)yearFrom.focus({preventScroll:true})
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button,a.brand')
 if(!b)return
 const d=b.dataset
 if(b.classList.contains('brand')){e.preventDefault();personal.catalogPage('all')}
 else if(d.fav)toggleFav(+d.fav)
 else if(d.auditBack)openAudit(d.auditBack)
 else if(d.discover)openDiscovery()
 else if(d.disctab)showCases(d.disctab)
 else if(d.batch)startBatch(d.batch)
 else if(d.reviewList!==undefined)returnToCases(+d.reviewList)
 else if(d.reviewTab||d.tab==='3')focusReview()
 else if(d.open){open(+d.open);if(d.reviewRow)focusReview(+d.reviewRow)}
 else if(d.tab){tabBody(+d.tab);$('detail').scrollTop=0}
 else if(d.slide)showHero(+d.slide)
 else if(d.page)personal.catalogPage(d.page)
 else if(d.pg){pg=+d.pg;render(false);scrollLibrary()}
 else if(d.genre!==undefined){genre=d.genre;render()}
 else if(d.group){showGroup(b.getAttribute('aria-expanded')==='true'?'':d.group);filterInfo()}
 else if(b.id==='clearAI'){selected.clear();render()}
 else if(b.id==='keepLevel'){reset(true)}
 else if(d.tag){selected.has(d.tag)?selected.delete(d.tag):selected.add(d.tag);render()}
 else if(d.drop){if(d.drop==='tag')selected.delete(d.value);else if(d.drop==='genre')genre='';else if(d.drop==='query')$('q').value='';else if(d.drop==='year')yearMode(false);else $('f-'+d.drop).value='';render()}
 else if(b.classList.contains('reset')){reset()}
 else if(b.id==='unmask'&&cur){
  if(revealed.has(cur.id))revealed.delete(cur.id);else revealed.add(cur.id)
  $('profileArt').querySelector('.cover').outerHTML=cover(cur,false)
  b.textContent=revealed.has(cur.id)?'收起封面':'显示封面';draw();personal.paint()
 }
})
document.addEventListener('keydown',e=>{
 if(document.querySelector('dialog[open]')||e.ctrlKey||e.metaKey||e.altKey)return
 if(document.body.dataset.scene!=='home'){
  const input=$('mineQ')
  if(e.key==='/'&&input&&!e.target.matches('input,textarea,select')){e.preventDefault();input.focus()}
  if(e.key==='Escape'&&input&&document.activeElement===input){input.value='';input.oninput();input.blur()}
  return
 }
 if(e.key==='/'&&document.activeElement!==$('q')){e.preventDefault();$('q').focus()}
 if(e.key==='Escape'&&document.activeElement===$('q')){$('q').value='';$('q').blur();render()}
})
document.addEventListener('error',e=>{if(e.target.tagName==='IMG')e.target.hidden=true},true)
$('up').onclick=()=>window.scrollTo({top:0,behavior:'smooth'})
addEventListener('scroll',()=>$('up').hidden=scrollY<800,{passive:true})
$('foot').textContent=(location.protocol==='file:'?'本地快照':'资料更新')+' · '+D.time.slice(0,16).replace('T',' ')
$('loading').hidden=true;$('library').hidden=false
const activity=createActivity()
if(window.FANYU_MANAGED){
 document.body.classList.add('managed')
 $('settingsLink').hidden=false
 fetch('/api/personal',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'picks'})})
  .then(r=>r.json()).then(d=>{
   picksForYou=(d.ids||[]).filter(id=>byid.has(id))
   if(picksForYou.length){
    const option=document.createElement('button')
    option.dataset.page='picks';option.textContent='推荐'
    $('nav').insertBefore(option,$('nav').children[1])
   }
  }).catch(()=>{})
}
const personal=window.createShelfTools({$,esc,art,icon,byid,items,render,show:open,present,toast,activity,navigate,getSection:()=>section,refreshDiscovery,refreshSeries:x=>seasons(x,true)})
mountReviewManager()
if(audit||discovery.manualCount||discovery.status||discItems.length||discovery.review?.length||window.FANYU_MANAGED){
 const entry=document.createElement('button');entry.id='scanEntry';entry.dataset.discover='true'
 entry.innerHTML=icon('library')+'系列发现'
 $('total').after(entry)
}
filters.watch=(x,v)=>personal.match(x,v)
initSpotlight();render();personal.startPages()
})()
