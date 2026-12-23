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
 search:'Search chefs or restaurants',dir:'Directory',saved:'Saved',dark:'Dark',light:'Light',
 all:'All',legend:'Alumni count · by origin kitchen',open:'Open',close:'Close',save:'Save',savedOn:'Saved',
 focus:k=>`Focus ${k} lineage`,detail:'Open detail page →',chef:'Chef',district:'District',opened:'Opened',
 sources:'Sources',from:k=>`— From ${k}`,kitchen:'Origin kitchen',alumni:'Alumni restaurants',
 verified:'Verified sources',empty:'No restaurants recorded yet.',none:'No saved restaurants yet.',
 sheet:(n,k)=>`${n} · ${k} lineage`,unconfirmed:'Not confirmed',closed:'Closed',michelin:'MICHELIN',
 selectedR:'Selected restaurant',selectedK:'Selected kitchen',lineageSources:'Lineage sources',
 siblings:'From the same kitchen',cityFallback:'Seoul'
}:{
 search:'셰프나 식당 찾기',dir:'디렉터리',saved:'저장',dark:'다크',light:'라이트',
 all:'전체',legend:'계보 식당 수 · 출발 주방별',open:'열기',close:'닫기',save:'저장',savedOn:'저장됨',
 focus:k=>`${k} 계보만 보기`,detail:'상세 페이지 열기 →',chef:'셰프',district:'지역',opened:'개업',
 sources:'출처',from:k=>`— ${k}에서 이어진 계보`,kitchen:'출발 주방',alumni:'계보 식당',
 verified:'확인된 출처',empty:'아직 수집된 식당 기록이 없어요.',none:'저장한 식당이 아직 없어요.',
 sheet:(n,k)=>`${n} · ${k} 계보`,unconfirmed:'미확인',closed:'폐업',michelin:'미쉐린',
 selectedR:'선택한 식당',selectedK:'선택한 주방',lineageSources:'계보 출처',
 siblings:'같은 주방에서 나온 식당',cityFallback:'서울'
};
const HUE={mosu:'#B82600',mingles:'#C85A0E',jungsik:'#B57600',soigne:'#8A6D00',onjium:'#2B6B4F',kwonsooksoo:'#255C8A',
 layeon:'#6E4B3A',gaon:'#2B6B4F',evett:'#255C8A',mitou:'#6E4B3A',allen:'#2B6B4F',allaprima:'#255C8A',sushicho:'#6E4B3A'};
const DARK_HUE={mosu:'#bd2600',mingles:'#e06c1a',jungsik:'#ffb036',soigne:'#fff556',onjium:'#e06c1a',kwonsooksoo:'#ffb036',
 layeon:'#bd2600',gaon:'#e06c1a',evett:'#ffb036',mitou:'#fff556',allen:'#e06c1a',allaprima:'#bd2600',sushicho:'#ffb036'};
const SPOT={
 mingles:[0.30,0.30],jungsik:[0.62,0.24],mosu:[0.20,0.58],soigne:[0.48,0.56],
 kwonsooksoo:[0.78,0.40],onjium:[0.70,0.68],gaon:[0.40,0.80],evett:[0.86,0.18],
 sushicho:[0.90,0.62],layeon:[0.08,0.16],mitou:[0.94,0.84],allen:[0.10,0.84],allaprima:[0.52,0.08]
};
const CHIP_ORDER=['mosu','mingles','jungsik','soigne','onjium','kwonsooksoo','gaon','evett','sushicho','layeon','mitou','allen','allaprima'];
const pathPrefix=EN?'/en':'';
const kName=k=>EN?(k.name_en||k.en||k.name):k.name;
const rName=r=>EN?(r.name_en||r.name):r.name;
const chefName=r=>EN?(r.chef_en||r.chef):r.chef;
const hueOf=id=>document.documentElement.dataset.theme==='light'?(HUE[id]||'#6E4B3A'):(DARK_HUE[id]||'#e06c1a');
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
const cityOf=r=>EN?(CITY[r.city]||r.city||T.cityFallback):(r.city&&r.city!=='미확인'?r.city:T.cityFallback);
function hostLabel(u){
 try{
  const host=new URL(u).hostname.replace(/^www\./,'');
  const names={
   'guide.michelin.com':EN?'MICHELIN Guide':'미쉐린 가이드',
   'bluer.co.kr':EN?'Blue Ribbon':'블루리본',
   'esquirekorea.co.kr':EN?'Esquire Korea':'에스콰이어'
  };
  return names[host]||host;
 }catch{return EN?'Source':'출처'}
}

const state={scale:1,x:0,y:0,sel:{type:'r',id:'vinho'},filter:'',query:'',sheet:false,savedOpen:false};
const nodes={};
let worldW=1400,worldH=980;

function plateW(label,hub){
 const n=(label||'').length;
 const raw=hub?18+n*(EN?7.4:13.2):16+n*(EN?6.8:12.4);
 return Math.min(hub?140:156,Math.max(hub?48:40,raw));
}
function activeKid(){
 if(state.filter)return state.filter;
 if(state.sel.type==='k')return state.sel.id;
 return (nodes['r:'+state.sel.id]||{}).kid||'';
}
function layout(){
 const stage=$('#stage');
 const vw=stage?stage.clientWidth:1100, vh=stage?stage.clientHeight:860;
 const mobile=vw<900;
 worldW=mobile?980:1480;
 worldH=mobile?1180:980;
 kitchens.forEach(k=>{
  const spot=SPOT[k.id]||[0.5,0.5];
  const cx=spot[0]*worldW, cy=spot[1]*worldH;
  const n=alumniOf(k.id).length;
  const hw=plateW(kName(k),true);
  nodes['k:'+k.id]={x:cx,y:cy,kind:'k',kid:k.id,w:hw,h:22,r:n?22+Math.min(n,8)*1.8:14,lx:cx,ly:cy};
  const ring=n>5?2:1;
  alumniOf(k.id).forEach((rest,j)=>{
   const ringI=ring===2?(j%2):0;
   const idx=ring===2?Math.floor(j/2):j;
   const total=ring===2?Math.ceil(n/2):Math.max(n,1);
   const ang=-Math.PI/2+(idx/total)*Math.PI*2+(ringI?Math.PI/total:0)+(k.id.length%5)*0.11;
   const rad=(mobile?108:128)+ringI*(mobile?58:72)+(n>6?12:0);
   const x=cx+Math.cos(ang)*rad, y=cy+Math.sin(ang)*rad;
   const w=plateW(rName(rest),false);
   const lx=x+Math.cos(ang)*(mobile?34:40), ly=y+Math.sin(ang)*(mobile?26:32);
   nodes['r:'+rest.id]={x,y,kind:'r',kid:k.id,id:rest.id,w,h:22,lx,ly};
  });
 });
}
function collide(scale){
 const s=Math.max(scale||state.scale||1,.35);
 const list=Object.values(nodes);
 for(let iter=0;iter<120;iter++){
  for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){
   const a=list[i],b=list[j];
   const ax=a.lx??a.x, ay=a.ly??a.y, bx=b.lx??b.x, by=b.ly??b.y;
   const dx=bx-ax, dy=by-ay;
   const aw=a.w/s, ah=a.h/s, bw=b.w/s, bh=b.h/s;
   const ox=(aw+bw)/2+14/s-Math.abs(dx), oy=(ah+bh)/2+12/s-Math.abs(dy);
   if(ox>0&&oy>0){
    const push=Math.min(ox,oy)*0.55;
    if(a.kind==='k'&&b.kind!=='k'){b.lx=bx+(dx===0?1:Math.sign(dx))*push;b.ly=by+(Math.abs(dy)<1?0:Math.sign(dy))*push}
    else if(b.kind==='k'&&a.kind!=='k'){a.lx=ax-(dx===0?1:Math.sign(dx))*push;a.ly=ay-(Math.abs(dy)<1?0:Math.sign(dy))*push}
    else if(ox<oy){const g=dx===0?1:Math.sign(dx);a.lx=ax-g*push;b.lx=bx+g*push}
    else{const g=dy===0?1:Math.sign(dy);a.ly=ay-g*push;b.ly=by+g*push}
   }
  }
 }
 kitchens.forEach(k=>{
  const hub=nodes['k:'+k.id]; if(!hub)return;
  alumniOf(k.id).forEach(rest=>{
   const n=nodes['r:'+rest.id]; if(!n)return;
   const dx=n.x-hub.x, dy=n.y-hub.y, dist=Math.hypot(dx,dy)||1;
   const minD=hub.r+48;
   if(dist<minD){n.x=hub.x+dx/dist*minD;n.y=hub.y+dy/dist*minD}
   const hx=hub.lx, hy=hub.ly;
   const pdx=(n.lx??n.x)-hx, pdy=(n.ly??n.y)-hy;
   const needX=(n.w+hub.w)/(2*s)+8/s, needY=(n.h+hub.h)/(2*s)+8/s;
   if(Math.abs(pdx)<needX && Math.abs(pdy)<needY){
    const ang=Math.atan2(pdy|| (n.y-hub.y) || -1, pdx || (n.x-hub.x) || 1);
    n.lx=hx+Math.cos(ang)*(needX+6/s);
    n.ly=hy+Math.sin(ang)*(needY+6/s);
   }
  });
 });
}

function savedIds(){try{return JSON.parse(localStorage.getItem('kg-saved')||'[]')}catch{return []}}
function setSaved(ids){localStorage.setItem('kg-saved',JSON.stringify(ids))}

function applyTheme(theme){
 document.documentElement.dataset.theme=theme;
 localStorage.setItem('kg-theme',theme);
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 paintDust();
 paint();
}
function paintDust(){
 const svg=$('#kg-dust'), stage=$('#stage'); if(!svg||!stage)return;
 const w=stage.clientWidth, h=stage.clientHeight;
 svg.setAttribute('viewBox',`0 0 ${w} ${h}`);
 svg.setAttribute('width',w); svg.setAttribute('height',h);
 let seed=23, html='';
 const rnd=()=>{seed=(seed*48271)%2147483647;return (seed-1)/2147483646};
 const fill=document.documentElement.dataset.theme==='light'?'#DFD8CA':'#3a444c';
 for(let i=0;i<240;i++){
  const x=(rnd()*w).toFixed(1), y=(rnd()*h).toFixed(1), r=(0.55+rnd()*0.85).toFixed(2);
  html+=`<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" opacity="0.45"/>`;
 }
 svg.innerHTML=html;
}
function fit(){
 const stage=$('#stage'); if(!stage)return;
 const hud=document.querySelector('.hud');
 const legend=$('#legend');
 const mobile=stage.clientWidth<900;
 const sheetOpen=mobile&&state.sheet;
 const top=(hud?hud.offsetHeight:96)+10;
 const bottom=sheetOpen?Math.round(stage.clientHeight*0.52)+8:((legend?legend.offsetHeight:64)+(mobile?56:16));
 const left=16, right=52;
 const vw=stage.clientWidth, vh=stage.clientHeight;
 const availW=Math.max(120,vw-left-right), availH=Math.max(120,vh-top-bottom);
 let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
 let sGuess=mobile?.42:.72;
 for(let pass=0;pass<3;pass++){
  minX=Infinity;minY=Infinity;maxX=-Infinity;maxY=-Infinity;
  Object.values(nodes).forEach(n=>{
   const hw=(n.w||40)/(2*sGuess), hh=(n.h||22)/(2*sGuess);
   const x=n.lx??n.x, y=n.ly??n.y;
   minX=Math.min(minX,x-hw,n.x-18); minY=Math.min(minY,y-hh,n.y-18);
   maxX=Math.max(maxX,x+hw,n.x+18); maxY=Math.max(maxY,y+hh,n.y+18);
  });
  if(!isFinite(minX)){minX=0;minY=0;maxX=worldW;maxY=worldH}
  const bw=Math.max(80,maxX-minX), bh=Math.max(80,maxY-minY);
  sGuess=Math.min(availW/bw,availH/bh,1.05);
 }
 const bw=Math.max(80,maxX-minX), bh=Math.max(80,maxY-minY);
 state.scale=Math.max(mobile?.22:.46, sGuess);
 state.x=left+(availW-bw*state.scale)/2-minX*state.scale;
 state.y=top+(availH-bh*state.scale)/2-minY*state.scale;
 drawCam();
}
function drawCam(){
 const w=$('#world'); if(w){w.style.transform=`translate(${state.x}px,${state.y}px) scale(${state.scale})`;w.style.setProperty('--inv',String(1/state.scale))}
}
function nudgeClear(){
 const stage=$('#stage'); if(!stage)return;
 const plates=[...document.querySelectorAll('.node .plate')];
 if(!plates.length)return;
 const hud=document.querySelector('.hud');
 const legend=$('#legend');
 const sheet=$('#sheet');
 const sr=stage.getBoundingClientRect();
 let top=sr.top+8, bottom=sr.bottom-8;
 if(hud) top=Math.max(top, hud.getBoundingClientRect().bottom+6);
 if(legend && getComputedStyle(legend).display!=='none'){
  const lr=legend.getBoundingClientRect();
  if(lr.height>0) bottom=Math.min(bottom, lr.top-6);
 }
 if(sheet && sheet.classList.contains('open')) bottom=Math.min(bottom, sheet.getBoundingClientRect().top-6);
 let minY=Infinity, maxY=-Infinity, minX=Infinity, maxX=-Infinity;
 plates.forEach(p=>{const r=p.getBoundingClientRect(); minY=Math.min(minY,r.top); maxY=Math.max(maxY,r.bottom); minX=Math.min(minX,r.left); maxX=Math.max(maxX,r.right);});
 let dy=0, dx=0;
 if(maxY>bottom) dy-=maxY-bottom;
 if(minY+dy<top) dy+=top-(minY+dy);
 if(minX<sr.left+8) dx+=sr.left+8-minX;
 if(maxX>sr.right-8) dx-=maxX-(sr.right-8);
 if(dx||dy){state.x+=dx; state.y+=dy; drawCam();}
}
function focusNode(key,zoom){
 const n=nodes[key]; const stage=$('#stage'); if(!n||!stage)return;
 const s=zoom||Math.max(state.scale,0.92);
 state.scale=Math.min(1.55,s);
 state.x=stage.clientWidth/2-(n.lx??n.x)*state.scale;
 state.y=stage.clientHeight/2-(n.ly??n.y)*state.scale;
 drawCam();
}

function paint(){
 const svg=$('#tracks'), box=$('#nodes'); if(!svg||!box)return;
 svg.setAttribute('width',worldW); svg.setAttribute('height',worldH);
 svg.style.width=worldW+'px'; svg.style.height=worldH+'px';
 const kidActive=activeKid();
 const filter=state.filter;
 const dark=document.documentElement.dataset.theme!=='light';
 let defs='<defs>';
 kitchens.forEach(k=>{
  const color=hueOf(k.id);
  defs+=`<radialGradient id="halo-${esc(k.id)}" cx="50%" cy="50%" r="50%"><stop offset="0%" stop-color="${color}" stop-opacity=".42"/><stop offset="70%" stop-color="${color}" stop-opacity=".12"/><stop offset="100%" stop-color="${color}" stop-opacity="0"/></radialGradient>`;
 });
 defs+='</defs>';
 let tracks=defs, html='';
 kitchens.forEach(k=>{
  const hub=nodes['k:'+k.id]; if(!hub)return;
  const color=hueOf(k.id);
  const dim=!!((filter&&filter!==k.id) || (!filter&&kidActive&&kidActive!==k.id));
  const clusterOn=!dim;
  tracks+=`<circle class="halo" cx="${hub.x}" cy="${hub.y}" r="${hub.r+26}" fill="url(#halo-${esc(k.id)})" opacity="${dim?0.35:1}"/>`;
  tracks+=`<circle class="hub-dot" cx="${hub.x}" cy="${hub.y}" r="${hub.r}" fill="${color}"/>`;
  if(state.sel.type==='k'&&state.sel.id===k.id){
   tracks+=`<circle class="ring" cx="${hub.x}" cy="${hub.y}" r="${hub.r+5}" fill="none" stroke="${dark?'#fff':'#1C1917'}" stroke-width="1.6"/>`;
   tracks+=`<circle class="ring" cx="${hub.x}" cy="${hub.y}" r="${hub.r+9}" fill="none" stroke="${dark?'#fff':'#1C1917'}" stroke-width="1"/>`;
  }
  alumniOf(k.id).forEach(rest=>{
   const n=nodes['r:'+rest.id]; if(!n)return;
   const mx=(hub.x+n.x)/2 + (n.y-hub.y)*0.18;
   const my=(hub.y+n.y)/2 - (n.x-hub.x)*0.12;
   const on=state.sel.type==='r'&&state.sel.id===rest.id;
   tracks+=`<path class="track${clusterOn?' on':''}${dim?' dim':''}" d="M${hub.x} ${hub.y} Q ${mx} ${my} ${n.x} ${n.y}" stroke="${color}"/>`;
   tracks+=`<circle class="rest-dot" cx="${n.x}" cy="${n.y}" r="${on?5.2:4.2}" fill="${color}" opacity="${dim?0.35:1}"/>`;
   if(on){
    tracks+=`<circle class="ring" cx="${n.x}" cy="${n.y}" r="8.5" fill="none" stroke="${dark?'#fff':'#1C1917'}" stroke-width="1.6"/>`;
    tracks+=`<circle class="ring" cx="${n.x}" cy="${n.y}" r="12" fill="none" stroke="${dark?'#fff':'#1C1917'}" stroke-width="1"/>`;
   }
   const dx=(n.lx-n.x).toFixed(1), dy=(n.ly-n.y).toFixed(1);
   html+=`<button type="button" class="node rest${dim?' dim':''}${on?' on':''}" data-kind="r" data-id="${esc(rest.id)}" style="left:${n.x}px;top:${n.y}px;--dx:${dx};--dy:${dy};color:${color}" aria-label="${esc(rName(rest))}"><span class="plate">${esc(rName(rest))}</span></button>`;
  });
  const on=state.sel.type==='k'&&state.sel.id===k.id;
  html+=`<button type="button" class="node hub${dim?' dim':''}${on?' on':''}" data-kind="k" data-id="${esc(k.id)}" style="left:${hub.x}px;top:${hub.y}px;color:${color}" aria-label="${esc(kName(k))}"><span class="plate">${esc(kName(k))}</span></button>`;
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
 layout(); collide(state.scale);
 if(focus) focusNode(kind==='k'?'k:'+id:'r:'+id);
 if(window.matchMedia('(max-width:899px)').matches){state.sheet=true}
 paint();
 history.replaceState(null,'',`${pathPrefix}/#/${kind}/${id}`);
}

function sourceRows(urls){
 if(!urls.length)return '';
 return `<section class="src-block"><h2>${esc(T.lineageSources)}</h2><div class="src-rows">${urls.map((u,i)=>`<a class="src-row" href="${esc(u)}" target="_blank" rel="noopener"><span>${String(i+1).padStart(2,'0')}</span><em>${esc(hostLabel(u))}</em></a>`).join('')}</div></section>`;
}
function specRows(rows){
 return `<dl class="spec">${rows.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>`;
}
function inspectorHtml(){
 if(state.sel.type==='k'){
  const k=K[state.sel.id]; if(!k)return '';
  const list=alumniOf(k.id);
  const srcs=[]; list.forEach(r=>srcList(r).forEach(u=>{if(!srcs.includes(u))srcs.push(u)}));
  if(k.michelin_src&&sourceUrl(k.michelin_src)&&!srcs.includes(k.michelin_src)) srcs.push(k.michelin_src);
  const color=hueOf(k.id);
  const star=starLabel(k.michelin);
  return `<div class="insp" style="--cluster:${color}">
   <div class="insp-head"><span>${esc(T.selectedK)}</span><a class="insp-go" href="${pathPrefix}/k/${esc(k.id)}/" aria-label="${esc(T.detail)}">›</a></div>
   <div class="insp-body">
    <p class="insp-kicker"><i></i>${esc(T.kitchen)}</p>
    <div class="insp-title-row"><h1 class="insp-title">${esc(kName(k))}</h1></div>
    <p class="insp-sub">${esc(EN?(k.name||''):(k.name_en||k.en||''))}</p>
    ${star?`<span class="badge star">${esc(star)}</span>`:''}
    ${specRows([[T.alumni,String(list.length)],[T.verified,String(srcs.length)],[T.michelin,k.michelin||T.unconfirmed]])}
    ${sourceRows(srcs.slice(0,8))}
    <section class="src-block"><h2>${esc(T.alumni)}</h2>
    ${list.length?`<div class="sibs">${list.map(r=>`<button type="button" data-jump="${esc(r.id)}">${esc(rName(r))}</button>`).join('')}</div>`:`<p class="muted">${esc(T.empty)}</p>`}
    </section>
   </div>
   <div class="insp-foot"><button type="button" class="focus-cta" data-focus="${esc(k.id)}">${esc(T.focus(kName(k)))}</button>
   <a class="detail-link" href="${pathPrefix}/k/${esc(k.id)}/">${esc(T.detail)}</a></div>
  </div>`;
 }
 const r=restaurants.find(x=>x.id===state.sel.id)||restaurants.find(x=>x.id==='vinho');
 if(!r)return '';
 const kid=(origins(r)[0]||{}).kitchen_id||r.kitchen;
 const k=K[kid];
 const sibs=k?alumniOf(k.id).filter(x=>x.id!==r.id):[];
 const saved=savedIds().includes(r.id);
 const star=starLabel(r.michelin);
 const color=k?hueOf(k.id):'#C85A0E';
 const sub=`${EN?(r.name_en||r.name): (r.name_en||'')} · ${cityOf(r)}`.replace(/^ · /,'');
 return `<div class="insp" style="--cluster:${color}">
  <div class="insp-head"><span>${esc(T.selectedR)}</span><a class="insp-go" href="${pathPrefix}/r/${esc(r.id)}/" aria-label="${esc(T.detail)}">›</a></div>
  <div class="insp-body">
   <p class="insp-kicker"><i></i>${esc(k?T.from(kName(k)):'')}</p>
   <div class="insp-title-row"><h1 class="insp-title">${esc(rName(r))}</h1><button type="button" class="save-ico" data-save="${esc(r.id)}" aria-pressed="${saved}">${saved?esc(T.savedOn):esc(T.save)}</button></div>
   <p class="insp-sub">${esc(sub)}${r.closed_at?` · ${esc(T.closed)}`:''}</p>
   ${star?`<span class="badge star">${esc(star)}</span>`:''}
   ${specRows([[T.chef,chefName(r)||T.unconfirmed],[T.district,districtOf(r)],[T.opened,openedOf(r)],[T.sources,String(srcList(r).length)]])}
   ${sourceRows(srcList(r))}
   ${sibs.length?`<section class="src-block"><h2>${esc(T.siblings)}</h2><div class="sibs">${sibs.map(s=>`<button type="button" data-jump="${esc(s.id)}">${esc(rName(s))}</button>`).join('')}</div></section>`:''}
  </div>
  <div class="insp-foot">${k?`<button type="button" class="focus-cta" data-focus="${esc(k.id)}">${esc(T.focus(kName(k)))}</button>`:''}
  <a class="detail-link" href="${pathPrefix}/r/${esc(r.id)}/">${esc(T.detail)}</a></div>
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
 const ordered=CHIP_ORDER.map(id=>K[id]).filter(Boolean);
 el.innerHTML=`<button type="button" class="chip${state.filter?'':' on'}" data-filter="">${esc(T.all)}</button>`+
  ordered.map(k=>`<button type="button" class="chip${state.filter===k.id?' on':''}" data-filter="${esc(k.id)}"><i style="background:${hueOf(k.id)}"></i>${esc(kName(k))}</button>`).join('');
 el.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{
  state.filter=b.dataset.filter;
  if(state.filter) select('k',state.filter,true);
  else {state.filter=''; if(state.sel.type==='k') state.sel={type:'r',id:'vinho'}; layout(); collide(state.scale); paint(); fit(); paint();}
 });
}
function renderLegend(){
 const el=$('#legend'); if(!el)return;
 el.innerHTML=`<b>${esc(T.legend)}</b><i class="heat" aria-hidden="true"></i><div class="axis"><span>1</span><span>3</span><span>5</span><span>7+</span></div>`;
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
 $('#zreset').onclick=()=>{state.filter='';layout();fit();collide(state.scale);paint();fit();paint()};
 $('#theme-btn').onclick=()=>applyTheme(document.documentElement.dataset.theme==='light'?'dark':'light');
 const savedBtn=$('#saved-btn'); if(savedBtn) savedBtn.onclick=()=>{state.savedOpen=!state.savedOpen;renderSaved()};
 $('#q').addEventListener('input',renderSuggest);
 $('#sheet-bar').onclick=()=>{state.sheet=!state.sheet;renderInspector()};
 addEventListener('resize',()=>{paintDust();layout();fit();collide(state.scale);layout();fit();collide(state.scale);paint()});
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
 const theme=localStorage.getItem('kg-theme')==='light'?'light':'dark';
 document.documentElement.dataset.theme=theme;
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 const q=$('#q'); if(q){q.placeholder=T.search; q.setAttribute('aria-label',T.search)}
 paintDust();
 layout(); readHash(); bindMap(); fit(); collide(state.scale); fit(); collide(state.scale); paint(); fit(); collide(state.scale); paint();
 if(location.hash) focusNode(state.sel.type==='k'?'k:'+state.sel.id:'r:'+state.sel.id);
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
