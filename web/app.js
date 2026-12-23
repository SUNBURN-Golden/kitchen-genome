// 판정(과대평가/저평가)은 데이터가 모일 때까지 비공개. true로 바꾸면 카드·배지·필터·#/gap이 다시 보여요.
const SHOW_VERDICTS=false;
const SHOW_NEWSLETTER=false;
const {kitchens,restaurants,sources,route_aliases={}}=window.SEED||{kitchens:[],restaurants:[],sources:{}};
const K=Object.fromEntries(kitchens.map(k=>[k.id,k]));
const $=s=>document.querySelector(s);
const esc=s=>(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const origins=r=>r.origins||(r.kitchen?[{kitchen_id:r.kitchen,chef_name:r.chef,role:r.role,period:r.period,
 lineage_status:r.lineage_status,career_checking:r.career_checking,evidence:r.lineage_evidence}]:[]);
const member=(r,kid)=>origins(r).some(o=>o.kitchen_id===kid);
const alumni=restaurants.filter(r=>origins(r).length);
const ver=r=>r.lineage_status==='verified';
const badge=r=>(r.career_checking||[]).length?'<span class="tag">확인 중</span>':ver(r)?'<span class="tag v">출처 확인</span>':r.lineage_status==='unverified'?'<span class="tag">미검증</span>':r.lineage_status==='conflict'?'<span class="tag">출처 상충</span>':r.lineage_status==='related'?'<span class="tag">관련 이력</span>':'';
const badgeUi=r=>{
 if(!EN)return badge(r);
 return (r.career_checking||[]).length?'<span class="tag">Checking</span>':ver(r)?'<span class="tag v">Source verified</span>':r.lineage_status==='unverified'?'<span class="tag">Unverified</span>':r.lineage_status==='conflict'?'<span class="tag">Conflicting sources</span>':r.lineage_status==='related'?'<span class="tag">Related</span>':'';
};
const AREA={강남:'Gangnam-gu, Seoul',금호동:'Geumho-dong, Seoul',논현:'Nonhyeon-dong, Seoul',뉴욕:'New York','명동 (르메르디앙)':'Myeong-dong, Seoul (Le Méridien)','명동 (호텔)':'Myeong-dong, Seoul (hotel)',북촌:'Bukchon, Seoul',서초:'Seocho-gu, Seoul',성수:'Seongsu-dong, Seoul','성수(왕십리로)':'Seongsu-dong, Seoul (Wangsimni-ro)',신사:'Sinsa-dong, Seoul',역삼:'Yeoksam-dong, Seoul',울산:'Ulsan','잠실·삼성·판교':'Jamsil, Samseong and Pangyo',정동:'Jeong-dong, Seoul',창성동:'Changseong-dong, Seoul',청담:'Cheongdam-dong, Seoul','청담(선릉로)':'Cheongdam-dong, Seoul (Seolleung-ro)',한남:'Hannam-dong, Seoul','한남/이태원':'Hannam-dong / Itaewon, Seoul'};
const CITY={서울:'Seoul',뉴욕:'New York',울산:'Ulsan',부산:'Busan'};
function sourceUrl(u){
 if(!u||/[\s\x00-\x1f\x7f\\#]/.test(u))return '';
 try{const p=new URL(u);return /^https?:$/.test(p.protocol)&&!p.username&&!p.password?u:''}catch{return ''}
}
const link=(u,t)=>sourceUrl(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${t||'출처'}</a>`:'<span>출처 없음</span>';
function lineageEvidence(r){
 const labels={lineage:'출신 주방',affiliation:'개업·재직',location:'지역'};
 const items=(r.lineage_evidence||[]).filter(x=>x.quote&&sourceUrl(x.src));
 return items.length?`<ul>${items.map(x=>`<li>${labels[x.kind]||'근거'}${x.badge==='AI 검토'?' <span class="tag ai">AI 검토</span>':''} · “${esc(x.quote)}” (${link(x.src)})</li>`).join('')}</ul>`:'';
}
const news=()=>!SHOW_NEWSLETTER?"":`<section class="card" id="news"><h2 style="margin-top:0">뉴스레터</h2><p class="muted">새로 문 연 계보 식당과 셰프 이동 소식을 한 주에 한 번 보내 드려요. 지금은 준비 중이에요.</p><div class="news"><input type="email" placeholder="이메일 주소" aria-label="이메일 주소" disabled><button class="btn p" disabled>구독하기</button></div></section>`;

const EN=document.documentElement.lang==='en';
const T=EN?{
 search:'Search chefs, restaurants, kitchens',dir:'Directory',saved:'Saved',dark:'Dark',light:'Light',
 all:'All',legend:'Alumni count by origin kitchen',open:'Open',close:'Close',save:'Save',savedOn:'Saved',
 focus:'Focus this lineage',detail:'Open detail page',chef:'Chef',district:'District',opened:'Opened',
 sources:'Sources',from:k=>`— From ${k}`,kitchen:'Origin kitchen',alumni:'Alumni restaurants',
 verified:'Verified sources',empty:'No restaurants recorded yet.',none:'No saved restaurants yet.',
 sheet:(n,k)=>`${n} · ${k} lineage`,unconfirmed:'Not confirmed',closed:'Closed',michelin:'MICHELIN'
}:{
 search:'셰프·식당·출발 주방 찾기',dir:'디렉터리',saved:'저장',dark:'다크',light:'라이트',
 all:'전체',legend:'출발 주방별 계보 식당 수',open:'열기',close:'닫기',save:'저장',savedOn:'저장됨',
 focus:'이 주방 계보만 보기',detail:'상세 페이지 열기',chef:'셰프',district:'지역',opened:'개업',
 sources:'출처',from:k=>`— ${k}에서 이어진 계보`,kitchen:'출발 주방',alumni:'계보 식당',
 verified:'확인된 출처',empty:'아직 수집된 식당 기록이 없어요.',none:'저장한 식당이 아직 없어요.',
 sheet:(n,k)=>`${n} · ${k} 계보`,unconfirmed:'미확인',closed:'폐업',michelin:'미쉐린'
};
const HUE={mosu:'#B8291E',mingles:'#D95F18',jungsik:'#C48312',soigne:'#2B6B4F',onjium:'#255C8A',kwonsooksoo:'#255C8A',
 layeon:'#7A5138',gaon:'#8C4A2F',evett:'#3E6A45',mitou:'#9A6230',allen:'#4F5E52',allaprima:'#6B5344',sushicho:'#2F5D6E'};
const DARK_HUE=['#bd2600','#e06c1a','#ffb036','#c9842a','#fff556','#e06c1a','#bd2600','#e06c1a','#ffb036','#c9842a','#fff556','#e06c1a','#bd2600'];
const pathPrefix=EN?'/en':'';
const kName=k=>EN?(k.name_en||k.en||k.name):k.name;
const rName=r=>EN?(r.name_en||r.name):r.name;
const chefName=r=>EN?(r.chef_en||r.chef):r.chef;
const hueOf=id=>{
 if(document.documentElement.dataset.theme==='dark'){
  const i=Math.max(0,kitchens.findIndex(k=>k.id===id));
  return DARK_HUE[i%DARK_HUE.length];
 }
 return HUE[id]||'#7A5138';
};
const alumniOf=kid=>alumni.filter(a=>member(a,kid));
const srcList=r=>{
 const out=[];const add=u=>{u=sourceUrl(u);if(u&&!out.includes(u))out.push(u)};
 add(r.lineage_src);add(r.michelin_src);add(r.official_source_url);add(r.bluer_official_url);add(r.url);
 (r.press||[]).forEach(add);(r.lineage_evidence||[]).forEach(x=>add(x.src));
 origins(r).forEach(o=>(o.evidence||[]).forEach(x=>add(x.src)));
 return out;
};
const starLabel=m=>{
 m=m||'';
 if(/3\s*스타|3\s*star/i.test(m))return EN?'3 MICHELIN stars':'미쉐린 3스타';
 if(/2\s*스타|2\s*star/i.test(m))return EN?'2 MICHELIN stars':'미쉐린 2스타';
 if(/1\s*스타|1\s*star/i.test(m))return EN?'1 MICHELIN star':'미쉐린 1스타';
 if(/빕|bib/i.test(m))return EN?'MICHELIN Bib Gourmand':'미쉐린 빕 구르망';
 if(/선정|플레이트|plate/i.test(m))return EN?'MICHELIN Plate':'미쉐린 플레이트';
 return '';
};
const openedOf=r=>{const m=String(r.opened||'').match(/\d{4}(?:-\d{2})?/);return m?m[0]:T.unconfirmed};
const districtOf=r=>{
 if(EN) return AREA[r.area]||CITY[r.city]||[r.area,r.city].filter(v=>v&&v!=='미확인').join(' · ')||T.unconfirmed;
 return [r.area,r.city].filter(v=>v&&v!=='미확인').join(' · ')||T.unconfirmed;
};

const state={scale:1,x:0,y:0,sel:{type:'r',id:'vinho'},filter:'',query:'',sheet:false,savedOpen:false};
const nodes={}; // id -> {x,y,kind,kid,w,h}
let worldW=1600,worldH=1100;

function plateW(label,hub){
 const n=(label||'').length;
 const raw=hub?28+n*(EN?7.2:13):22+n*(EN?6.6:12.2);
 return Math.min(hub?132:148,Math.max(hub?52:44,raw));
}
function activeKid(){
 if(state.filter)return state.filter;
 if(state.sel.type==='k')return state.sel.id;
 return (nodes['r:'+state.sel.id]||{}).kid||'';
}
function alumniLabeled(kid){
 if(window.matchMedia('(max-width:899px)').matches) return false;
 return state.scale>=1.18||kid===activeKid();
}
function restLabeled(rest,kid){
 if(state.sel.type==='r'&&state.sel.id===rest.id) return true;
 return alumniLabeled(kid);
}
function layout(){
 const stage=$('#stage');
 const vw=stage?stage.clientWidth:1040, vh=stage?stage.clientHeight:860;
 const mobile=vw<900;
 const counts=kitchens.map(k=>({k,n:alumniOf(k.id).length})).sort((a,b)=>b.n-a.n||a.k.id.localeCompare(b.k.id));
 const cols=mobile?3:4;
 const rows=Math.ceil(counts.length/cols);
 const cellW=mobile?Math.max(124,(vw-20)/cols):Math.max(230,(vw-48)/cols);
 const cellH=mobile?Math.max(118,(vh-250)/rows):Math.max(168,(vh-250)/rows);
 counts.forEach((row,i)=>{
  const col=i%cols, r=Math.floor(i/cols);
  const cx=cellW*(col+.5)+8, cy=cellH*(r+.42)+8;
  const kid=row.k.id, n=row.n;
  const hw=plateW(kName(row.k),true);
  nodes['k:'+kid]={x:cx,y:cy,kind:'k',kid,w:hw,h:26,r:16+Math.min(n,8)*2.2,lx:cx,ly:cy+28};
  const ring=n>5?2:1;
  alumniOf(kid).forEach((rest,j)=>{
   const ringI=ring===2?(j%2):0;
   const idx=ring===2?Math.floor(j/2):j;
   const total=ring===2?Math.ceil(n/2):Math.max(n,1);
   const ang=-Math.PI/2 + (idx/total)*Math.PI*2 + (ringI?Math.PI/total:0);
   const rad=(mobile?62:78)+ringI*(mobile?36:46)+(n>6?8:0);
   const x=cx+Math.cos(ang)*rad, y=cy+Math.sin(ang)*rad;
   const w=plateW(rName(rest),false);
   const lx=x+Math.cos(ang)*(mobile?22:28), ly=y+Math.sin(ang)*(mobile?18:22);
   nodes['r:'+rest.id]={x,y,kind:'r',kid,id:rest.id,w,h:24,lx,ly};
  });
 });
 worldW=cellW*cols+16; worldH=cellH*rows+24;
 collide();
 separateFromHubs();
}
function separateFromHubs(){
 const hubs=kitchens.map(k=>nodes['k:'+k.id]).filter(Boolean);
 kitchens.forEach(k=>{
  alumniOf(k.id).forEach(rest=>{
   const n=nodes['r:'+rest.id]; if(!n||!restLabeled(rest,k.id))return;
   hubs.forEach(hub=>{
    const hx=hub.lx??hub.x, hy=hub.ly??hub.y;
    const dx=(n.lx??n.x)-hx, dy=(n.ly??n.y)-hy;
    const needX=(n.w+hub.w)/2+10, needY=(n.h+hub.h)/2+12;
    if(Math.abs(dx)<needX && Math.abs(dy)<needY){
     const ang=Math.atan2((n.y-hub.y)||dy|| -1,(n.x-hub.x)||dx||0);
     n.lx=hx+Math.cos(ang)*(needX+8);
     n.ly=hy+Math.sin(ang)*(needY+10);
    }
    const cdx=(n.lx??n.x)-hub.x, cdy=(n.ly??n.y)-hub.y;
    const dist=Math.hypot(cdx,cdy)||1;
    const minD=hub.r+20+n.h/2;
    if(dist<minD){n.lx=hub.x+cdx/dist*minD; n.ly=hub.y+cdy/dist*minD}
   });
  });
 });
}
function collide(){
 const list=Object.values(nodes).filter(n=>n.kind==='k'||restLabeled({id:n.id},n.kid));
 for(let iter=0;iter<60;iter++){
  for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){
   const a=list[i],b=list[j];
   const ax=a.lx??a.x, ay=a.ly??a.y, bx=b.lx??b.x, by=b.ly??b.y;
   const dx=bx-ax, dy=by-ay;
   const ox=(a.w+b.w)/2+8-Math.abs(dx), oy=(a.h+b.h)/2+10-Math.abs(dy);
   if(ox>0&&oy>0){
    const push=Math.min(ox,oy)*0.5;
    if(a.kind==='k'&&b.kind!=='k'){b.lx=bx+(dx===0?1:(dx<0?-1:1))*push;b.ly=by+(Math.abs(dy)<1?0:(dy<0?-1:1))*push*.35}
    else if(b.kind==='k'&&a.kind!=='k'){a.lx=ax-(dx===0?1:(dx<0?-1:1))*push;a.ly=ay-(Math.abs(dy)<1?0:(dy<0?-1:1))*push*.35}
    else if(ox<oy){const s=dx===0?1:(dx<0?-1:1);a.lx=ax-s*push;b.lx=bx+s*push}
    else{const s=dy===0?1:(dy<0?-1:1);a.ly=ay-s*push;b.ly=by+s*push}
   }
  }
 }
}

function savedIds(){try{return JSON.parse(localStorage.getItem('kg-saved')||'[]')}catch{return []}}
function setSaved(ids){localStorage.setItem('kg-saved',JSON.stringify(ids))}

function applyTheme(theme){
 document.documentElement.dataset.theme=theme;
 localStorage.setItem('kg-theme',theme);
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 paint();
}
function fit(){
 const stage=$('#stage'); if(!stage)return;
 const hud=document.querySelector('.hud');
 const legend=$('#legend');
 const mobile=stage.clientWidth<900;
 const sheetOpen=mobile&&state.sheet;
 const top=(hud?hud.offsetHeight:108)+14;
 const bottom=sheetOpen?Math.round(stage.clientHeight*0.56)+12:((legend?legend.offsetHeight:90)+ (mobile?58:18));
 const left=12, right=48;
 const vw=stage.clientWidth, vh=stage.clientHeight;
 const availW=Math.max(120,vw-left-right), availH=Math.max(120,vh-top-bottom);
 let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
 Object.values(nodes).forEach(n=>{
   const labeled=n.kind==='k'||restLabeled({id:n.id},n.kid);
  const hw=labeled?(n.w||40)/2:10, hh=labeled?(n.h||24)/2:10;
  const x=n.lx??n.x, y=n.ly??n.y;
  minX=Math.min(minX,x-hw,n.x-16); minY=Math.min(minY,y-hh,n.y-16);
  maxX=Math.max(maxX,x+hw,n.x+16); maxY=Math.max(maxY,y+hh,n.y+16);
 });
 if(!isFinite(minX)){minX=0;minY=0;maxX=worldW;maxY=worldH}
 const bw=Math.max(80,maxX-minX), bh=Math.max(80,maxY-minY);
 let minScale=.42;
 const hubs=Object.values(nodes).filter(n=>n.kind==='k');
 for(let i=0;i<hubs.length;i++)for(let j=i+1;j<hubs.length;j++){
  const a=hubs[i], b=hubs[j];
  const dx=Math.abs((a.lx??a.x)-(b.lx??b.x)), dy=Math.abs((a.ly??a.y)-(b.ly??b.y));
  if(dx<(a.w+b.w)/2+8 && dy>0) minScale=Math.max(minScale, ((a.h+b.h)/2+8)/Math.max(dy,1));
  if(dy<(a.h+b.h)/2+8 && dx>0) minScale=Math.max(minScale, ((a.w+b.w)/2+8)/Math.max(dx,1));
 }
 const fitScale=Math.min(availW/bw,availH/bh,1.12);
 state.scale=Math.max(.42, fitScale);
 if(!mobile && minScale>state.scale){
  state.scale=Math.min(1.12,minScale);
  const focus=nodes[state.sel.type==='k'?'k:'+state.sel.id:'r:'+state.sel.id];
  if(focus){
   state.x=left+availW/2-(focus.lx??focus.x)*state.scale;
   state.y=top+availH/2-(focus.ly??focus.y)*state.scale;
   drawCam();
   return;
  }
 }
 state.x=left+(availW-bw*state.scale)/2-minX*state.scale;
 state.y=top+(availH-bh*state.scale)/2-minY*state.scale;
 drawCam();
}
function drawCam(){
 const w=$('#world'); if(w){w.style.transform=`translate(${state.x}px,${state.y}px) scale(${state.scale})`;w.style.setProperty('--inv',String(1/state.scale))}
}
function nudgeClear(){
 const stage=$('#stage'); if(!stage)return;
 const plates=[...document.querySelectorAll('.node:not(.quiet) .plate, .node.hub .plate')];
 if(!plates.length)return;
 const hud=document.querySelector('.hud');
 const legend=$('#legend');
 const sheet=$('#sheet');
 const sr=stage.getBoundingClientRect();
 let top=sr.top+8, bottom=sr.bottom-8;
 if(hud) top=Math.max(top, hud.getBoundingClientRect().bottom+8);
 if(legend && getComputedStyle(legend).opacity!=='0' && getComputedStyle(legend).display!=='none'){
  const lr=legend.getBoundingClientRect();
  if(lr.height>0) bottom=Math.min(bottom, lr.top-8);
 }
 if(sheet && sheet.classList.contains('open')) bottom=Math.min(bottom, sheet.getBoundingClientRect().top-8);
 let minY=Infinity, maxY=-Infinity;
 plates.forEach(p=>{const r=p.getBoundingClientRect(); minY=Math.min(minY,r.top); maxY=Math.max(maxY,r.bottom);});
 let dy=0;
 if(maxY>bottom) dy-=maxY-bottom;
 if(minY+dy<top) dy+=top-(minY+dy);
 if(dy){state.y+=dy; drawCam();}
}
function focusNode(key,zoom){
 const n=nodes[key]; const stage=$('#stage'); if(!n||!stage)return;
 const s=zoom||Math.max(state.scale,0.95);
 state.scale=Math.min(1.6,s);
 state.x=stage.clientWidth/2-n.x*state.scale;
 state.y=stage.clientHeight/2-n.y*state.scale;
 drawCam();
}

function paint(){
 const svg=$('#tracks'), box=$('#nodes'); if(!svg||!box)return;
 svg.setAttribute('width',worldW); svg.setAttribute('height',worldH);
 svg.style.width=worldW+'px'; svg.style.height=worldH+'px';
 const activeKid=state.sel.type==='k'?state.sel.id:(nodes['r:'+state.sel.id]||{}).kid;
 const filter=state.filter;
 let tracks='', html='';
 kitchens.forEach(k=>{
  const hub=nodes['k:'+k.id]; if(!hub)return;
  const color=hueOf(k.id);
  const dim=filter&&filter!==k.id || (!filter&&activeKid&&activeKid!==k.id);
  tracks+=`<circle class="halo" cx="${hub.x}" cy="${hub.y}" r="${hub.r+18}" fill="${color}"/>`;
  tracks+=`<circle class="hub-dot" cx="${hub.x}" cy="${hub.y}" r="${hub.r}" fill="${color}"/>`;
  alumniOf(k.id).forEach(rest=>{
   const n=nodes['r:'+rest.id]; if(!n)return;
   const mx=(hub.x+n.x)/2, my=(hub.y+n.y)/2 - 18;
   tracks+=`<path class="track" d="M${hub.x} ${hub.y} Q ${mx} ${my} ${n.x} ${n.y}" stroke="${color}"/>`;
   tracks+=`<circle class="rest-dot" cx="${n.x}" cy="${n.y}" r="5.5" fill="${color}"/>`;
   const on=state.sel.type==='r'&&state.sel.id===rest.id;
   const labeled=restLabeled(rest,k.id);
   const left=labeled?n.lx:n.x, top=labeled?n.ly:n.y;
   html+=`<button type="button" class="node rest${dim?' dim':''}${on?' on':''}${labeled?'':' quiet'}" data-kind="r" data-id="${esc(rest.id)}" style="left:${left}px;top:${top}px;color:${color}" aria-label="${esc(rName(rest))}"><span class="plate">${esc(rName(rest))}</span></button>`;
  });
  const on=state.sel.type==='k'&&state.sel.id===k.id;
  html+=`<button type="button" class="node hub${dim?' dim':''}${on?' on':''}" data-kind="k" data-id="${esc(k.id)}" style="left:${hub.lx}px;top:${hub.ly}px;color:${color}" aria-label="${esc(kName(k))}"><span class="plate">${esc(kName(k))}</span></button>`;
 });
 svg.innerHTML=tracks; box.innerHTML=html;
 box.querySelectorAll('.node').forEach(b=>b.onclick=e=>{e.stopPropagation();select(b.dataset.kind,b.dataset.id,true)});
 renderInspector();
 renderChips();
 renderLegend();
 renderSaved();
 nudgeClear();
}

function select(kind,id,focus){
 state.sel={type:kind,id};
 if(kind==='k') state.filter=id;
 layout();
 if(focus) focusNode(kind==='k'?'k:'+id:'r:'+id);
 if(window.matchMedia('(max-width:899px)').matches){state.sheet=true}
 paint();
 history.replaceState(null,'',`${pathPrefix}/#/${kind}/${id}`);
}

function cites(urls){
 return urls.length?`<div class="cites">${urls.map((u,i)=>`<a href="${esc(u)}" target="_blank" rel="noopener">${String(i+1).padStart(2,'0')}</a>`).join('')}</div>`:'';
}
function inspectorHtml(){
 if(state.sel.type==='k'){
  const k=K[state.sel.id]; if(!k)return '';
  const list=alumniOf(k.id);
  const srcs=new Set(); list.forEach(r=>srcList(r).forEach(u=>srcs.add(u)));
  if(k.michelin_src) srcs.add(k.michelin_src);
  return `<p class="insp-kicker">${esc(T.kitchen)}</p>
   <h1 class="insp-title">${esc(kName(k))}</h1>
   <p class="insp-sub">${esc(EN?(k.name||''):(k.name_en||k.en||''))}</p>
   ${starLabel(k.michelin)?`<span class="badge">${esc(starLabel(k.michelin))}</span>`:''}
   <dl class="spec"><dt>${esc(T.alumni)}</dt><dd>${list.length}</dd>
   <dt>${esc(T.verified)}</dt><dd>${srcs.size}</dd>
   <dt>${esc(T.michelin)}</dt><dd>${esc(k.michelin||T.unconfirmed)}</dd></dl>
   ${cites([...srcs].slice(0,8))}
   ${list.length?`<ul class="alum-list">${list.map(r=>`<li><button type="button" data-jump="${esc(r.id)}"><span>${esc(rName(r))}</span><small>${esc(chefName(r)||T.unconfirmed)}</small></button></li>`).join('')}</ul>`:`<p class="muted">${esc(T.empty)}</p>`}
   <div class="actions"><button type="button" data-focus="${esc(k.id)}">${esc(T.focus)}</button>
   <a class="pri" href="${pathPrefix}/k/${esc(k.id)}/">${esc(T.detail)}</a></div>`;
 }
 const r=restaurants.find(x=>x.id===state.sel.id)||restaurants.find(x=>x.id==='vinho');
 if(!r)return '';
 const kid=(origins(r)[0]||{}).kitchen_id||r.kitchen;
 const k=K[kid];
 const sibs=k?alumniOf(k.id).filter(x=>x.id!==r.id):[];
 const saved=savedIds().includes(r.id);
 const star=starLabel(r.michelin);
 return `<p class="insp-kicker">${esc(k?T.from(kName(k)):'')}</p>
  <h1 class="insp-title">${esc(rName(r))}${r.closed_at?` <span class="badge">${esc(T.closed)}</span>`:''}</h1>
  <p class="insp-sub">${esc(EN?r.name:(r.name_en||''))}</p>
  ${star?`<span class="badge">${esc(star)}</span>`:''} ${badgeUi(r)}
  <dl class="spec"><dt>${esc(T.chef)}</dt><dd>${esc(chefName(r)||T.unconfirmed)}</dd>
  <dt>${esc(T.district)}</dt><dd>${esc(districtOf(r))}</dd>
  <dt>${esc(T.opened)}</dt><dd>${esc(openedOf(r))}</dd>
  <dt>${esc(T.sources)}</dt><dd>${srcList(r).length}</dd></dl>
  ${cites(srcList(r))}
  ${sibs.length?`<div class="sibs">${sibs.map(s=>`<button type="button" data-jump="${esc(s.id)}">${esc(rName(s))}</button>`).join('')}</div>`:''}
  <div class="actions">
   <button type="button" data-save="${esc(r.id)}">${saved?esc(T.savedOn):esc(T.save)}</button>
   ${k?`<button type="button" data-focus="${esc(k.id)}">${esc(T.focus)}</button>`:''}
   <a class="pri" href="${pathPrefix}/r/${esc(r.id)}/">${esc(T.detail)}</a>
  </div>`;
}
function bindInspector(root){
 if(!root)return;
 root.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>select('r',b.dataset.jump,true));
 root.querySelectorAll('[data-focus]').forEach(b=>b.onclick=()=>{state.filter=b.dataset.focus;select('k',b.dataset.focus,true)});
 root.querySelectorAll('[data-save]').forEach(b=>b.onclick=()=>{
  const id=b.dataset.save, cur=savedIds();
  setSaved(cur.includes(id)?cur.filter(x=>x!==id):cur.concat(id));
  renderInspector(); renderSaved();
 });
}
function renderInspector(){
 const html=inspectorHtml();
 const desk=$('#inspector'); if(desk){desk.innerHTML=html;bindInspector(desk)}
 const body=$('#sheet-body'); if(body){body.innerHTML=html;bindInspector(body)}
 const sheet=$('#sheet'); if(sheet) sheet.classList.toggle('open',state.sheet);
 const col=document.querySelector('.map-col'); if(col) col.classList.toggle('sheet-open',!!state.sheet);
 const sum=$('#sheet-sum');
 if(sum){
  if(state.sel.type==='k'&&K[state.sel.id]) sum.textContent=T.sheet(kName(K[state.sel.id]),kName(K[state.sel.id]));
  else{const r=restaurants.find(x=>x.id===state.sel.id); const k=r&&K[(origins(r)[0]||{}).kitchen_id||r.kitchen];
   sum.textContent=r?T.sheet(rName(r),k?kName(k):''):'Kitchen Genome'}
 }
}
function renderChips(){
 const el=$('#chips'); if(!el)return;
 el.innerHTML=`<button type="button" class="chip${state.filter?'':' on'}" data-filter="">${esc(T.all)}</button>`+
  kitchens.map(k=>`<button type="button" class="chip${state.filter===k.id?' on':''}" data-filter="${esc(k.id)}"><i style="background:${hueOf(k.id)}"></i>${esc(kName(k))}</button>`).join('');
 el.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{
  state.filter=b.dataset.filter;
  if(state.filter) select('k',state.filter,true);
  else {if(state.sel.type==='k') state.sel={type:'r',id:'vinho'}; paint(); fit();}
 });
}
function renderLegend(){
 const el=$('#legend'); if(!el)return;
 const rows=kitchens.map(k=>[k,alumniOf(k.id).length]).sort((a,b)=>b[1]-a[1]);
 el.innerHTML=`<b>${esc(T.legend)}</b>`+rows.map(([k,n])=>`<span><i style="background:${hueOf(k.id)}"></i>${esc(kName(k))} · ${n}</span>`).join('');
}
function renderSaved(){
 const d=$('#saved-drawer'); if(!d)return;
 d.hidden=!state.savedOpen;
 if(!state.savedOpen)return;
 const ids=savedIds();
 d.innerHTML=`<h2>${esc(T.saved)}</h2>`+(ids.length?ids.map(id=>{
  const r=restaurants.find(x=>x.id===id); if(!r)return '';
  return `<button type="button" data-jump="${esc(id)}">${esc(rName(r))}</button>`;
 }).join(''):`<p class="muted">${esc(T.none)}</p>`);
 d.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>{state.savedOpen=false;select('r',b.dataset.jump,true)});
}

function searchHits(q){
 q=q.trim().toLowerCase(); if(!q)return [];
 const hits=[];
 kitchens.forEach(k=>{
  const blob=[k.name,k.en,k.name_en,k.id].join(' ').toLowerCase();
  if(blob.includes(q)) hits.push({kind:'k',id:k.id,label:kName(k),meta:T.kitchen});
 });
 restaurants.forEach(r=>{
  const blob=[r.name,r.name_en,r.chef,r.chef_en,r.id].join(' ').toLowerCase();
  if(blob.includes(q)) hits.push({kind:origins(r).length?'r':'x',id:r.id,label:rName(r),meta:chefName(r)||''});
 });
 return hits.slice(0,12);
}
function renderSuggest(){
 const box=$('#suggest'), q=$('#q'); if(!box||!q)return;
 const hits=searchHits(q.value);
 if(!q.value.trim()||!hits.length){box.hidden=true;box.innerHTML='';return}
 box.hidden=false;
 box.innerHTML=hits.map(h=>`<button type="button" data-kind="${h.kind}" data-id="${esc(h.id)}"><span>${esc(h.label)}</span><small>${esc(h.meta)}</small></button>`).join('');
 box.querySelectorAll('button').forEach(b=>b.onclick=()=>{
  box.hidden=true; q.value='';
  if(b.dataset.kind==='k') select('k',b.dataset.id,true);
  else if(b.dataset.kind==='r') select('r',b.dataset.id,true);
  else location.href=`${pathPrefix}/r/${b.dataset.id}/`;
 });
}

function bindMap(){
 const stage=$('#stage'); if(!stage)return;
 let drag=null;
 stage.addEventListener('pointerdown',e=>{
  if(e.target.closest('.node'))return;
  drag={x:e.clientX,y:e.clientY,ox:state.x,oy:state.y}; stage.classList.add('drag'); stage.setPointerCapture(e.pointerId);
 });
 stage.addEventListener('pointermove',e=>{
  if(!drag)return; state.x=drag.ox+(e.clientX-drag.x); state.y=drag.oy+(e.clientY-drag.y); drawCam();
 });
 const end=()=>{drag=null;stage.classList.remove('drag')};
 stage.addEventListener('pointerup',end); stage.addEventListener('pointercancel',end);
 stage.addEventListener('wheel',e=>{
  e.preventDefault();
  const rect=stage.getBoundingClientRect();
  const mx=e.clientX-rect.left, my=e.clientY-rect.top;
  const next=Math.min(2.4,Math.max(.3,state.scale*(e.deltaY<0?1.08:0.92)));
  state.x=mx-(mx-state.x)*(next/state.scale); state.y=my-(my-state.y)*(next/state.scale); state.scale=next; drawCam();
 },{passive:false});
 $('#zin').onclick=()=>{state.scale=Math.min(2.4,state.scale*1.15);drawCam()};
 $('#zout').onclick=()=>{state.scale=Math.max(.3,state.scale/1.15);drawCam()};
 $('#zreset').onclick=()=>{state.filter='';fit();paint()};
 $('#theme-btn').onclick=()=>applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
 $('#saved-btn').onclick=()=>{state.savedOpen=!state.savedOpen;renderSaved()};
 $('#q').addEventListener('input',renderSuggest);
 $('#sheet-bar').onclick=()=>{state.sheet=!state.sheet;renderInspector()};
 addEventListener('resize',()=>{layout();fit();layout();fit();paint()});
}

function readHash(){
 const h=location.hash||'';
 const alias=route_aliases[h.slice(1).replace(/\/?$/,'/')];
 if(alias){location.replace(pathPrefix+alias);return}
 let m;
 if(m=h.match(/^#\/k\/(.+)/)){state.sel={type:'k',id:m[1]};state.filter=m[1]}
 else if(m=h.match(/^#\/r\/(.+)/)){state.sel={type:'r',id:m[1]}}
 else if(restaurants.some(r=>r.id==='vinho')) state.sel={type:'r',id:'vinho'};
}

function boot(){
 if(!$('#kg-map'))return;
 const theme=localStorage.getItem('kg-theme')==='dark'?'dark':'light';
 document.documentElement.dataset.theme=theme;
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 layout(); readHash(); bindMap(); paint(); fit(); layout(); paint(); fit(); paint();
 if(location.hash) focusNode(state.sel.type==='k'?'k:'+state.sel.id:'r:'+state.sel.id);
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
