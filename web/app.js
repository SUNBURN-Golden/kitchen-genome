// 판정(과대평가/저평가)은 데이터가 모일 때까지 비공개. true로 바꾸면 카드·배지·필터·#/gap이 다시 보여요.
const SHOW_VERDICTS=false;
const SHOW_NEWSLETTER=false;
const {kitchens,restaurants,route_aliases={}}=window.SEED||{kitchens:[],restaurants:[]};
const K=Object.fromEntries(kitchens.map(k=>[k.id,k]));
const $=s=>document.querySelector(s);
const esc=s=>(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const legacyOrigin=r=>({kitchen_id:r.kitchen,chef_name:r.chef,chef_name_en:r.chef_en,role:r.role,period:r.period,
 lineage_status:r.lineage_status,career_checking:r.career_checking,evidence:r.lineage_evidence});
const origins=r=>r.origins||(r.kitchen?[legacyOrigin(r)]:[]);
const careers=r=>[...origins(r),...(r.career_affiliations||[])];
const member=(r,kid)=>origins(r).some(o=>o.kitchen_id===kid);
const alumni=restaurants.filter(r=>origins(r).length);
// Match lineage_evidence.is_verified: role and period checks are separate from employment.
const affiliationChecking=r=>(r.career_checking||[]).some(field=>field==='chef'||field==='kitchen');
const ver=r=>r.lineage_status==='verified'&&!affiliationChecking(r);
function careerStatus(r,english){
 if(affiliationChecking(r))return english?'Checking':'확인 중';
 if(ver(r))return english?'Source verified':'출처 확인';
 if(r.lineage_status==='unverified')return english?'Unverified':'미검증';
 if(r.lineage_status==='conflict')return english?'Conflicting sources':'출처 상충';
 if(r.lineage_status==='related')return english?'Related':'관련 이력';
 return '';
}
function badge(r,english=false){
 const label=careerStatus(r,english);
 return label?`<span class="tag${ver(r)?' v':''}">${label}</span>`:'';
}
const badgeUi=r=>badge(r,EN);
const AREA={강남:'Gangnam-gu, Seoul',금호동:'Geumho-dong, Seoul',논현:'Nonhyeon-dong, Seoul',뉴욕:'New York','명동 (르메르디앙)':'Myeong-dong, Seoul (Le Méridien)','명동 (호텔)':'Myeong-dong, Seoul (hotel)',북촌:'Bukchon, Seoul',서초:'Seocho-gu, Seoul',성수:'Seongsu-dong, Seoul','성수(왕십리로)':'Seongsu-dong, Seoul (Wangsimni-ro)',신사:'Sinsa-dong, Seoul',역삼:'Yeoksam-dong, Seoul',울산:'Ulsan','잠실·삼성·판교':'Jamsil, Samseong and Pangyo',정동:'Jeong-dong, Seoul',창성동:'Changseong-dong, Seoul',청담:'Cheongdam-dong, Seoul','청담(선릉로)':'Cheongdam-dong, Seoul (Seolleung-ro)',한남:'Hannam-dong, Seoul','한남/이태원':'Hannam-dong / Itaewon, Seoul'};
const CITY={서울:'Seoul',뉴욕:'New York',울산:'Ulsan',부산:'Busan'};
function sourceUrl(u){
 if(!u||/[\s\x00-\x1f\x7f\\#]/.test(u))return '';
 try{const p=new URL(u);return /^https?:$/.test(p.protocol)&&!p.username&&!p.password?u:''}catch{return ''}
}
const link=(u,t)=>sourceUrl(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${t||'출처'}</a>`:'<span>출처 없음</span>';
const aiBadge=(english=false)=>`<span class="tag ai">${english?'AI-reviewed':'AI 검토'}</span>`;
function lineageEvidence(r){
 const labels={lineage:'출신 주방',affiliation:'개업·재직',location:'지역'};
 const items=(r.lineage_evidence||[]).filter(x=>x.quote&&sourceUrl(x.src));
 return items.length?`<ul>${items.map(x=>`<li>${labels[x.kind]||'근거'}${x.badge==='AI 검토'?' '+aiBadge():''} · “${esc(x.quote)}” (${link(x.src)})</li>`).join('')}</ul>`:'';
}
const news=()=>!SHOW_NEWSLETTER?"":`<section class="card" id="news"><h2 style="margin-top:0">뉴스레터</h2><p class="muted">새로 문 연 계보 식당과 셰프 이동 소식을 한 주에 한 번 보내 드려요. 지금은 준비 중이에요.</p><div class="news"><input type="email" placeholder="이메일 주소" aria-label="이메일 주소" disabled><button class="btn p" disabled>구독하기</button></div></section>`;

const EN=document.documentElement.lang==='en';
const T=EN?{
 search:'Search chefs or restaurants',dir:'Directory',saved:'Saved',dark:'Dark',light:'Light',
 all:'All',legend:'Alumni count · by origin kitchen',open:'Open',close:'Close',save:'Save',savedOn:'Saved',
 focus:k=>`Focus ${k} lineage`,detail:'Open detail page →',chef:'Chef',district:'District',opened:'Opened',
 sources:'Sources',from:k=>`— From ${k}`,kitchen:'Origin kitchen',alumni:'Alumni restaurants',
 empty:'No restaurants recorded yet.',none:'No saved restaurants yet.',
 sheet:(n,k)=>`${n} · ${k} lineage`,unconfirmed:'Not confirmed',closed:'Closed',michelin:'MICHELIN',
 selectedR:'Selected restaurant',selectedK:'Selected kitchen',career:'Career history',
 more:n=>`More references (${n})`,siblings:'From the same kitchen'
}:{
 search:'셰프나 식당 찾기',dir:'디렉터리',saved:'저장 목록',dark:'다크',light:'라이트',
 all:'전체',legend:'계보 식당 수 · 출발 주방별',open:'열기',close:'닫기',save:'저장',savedOn:'저장됨',
 focus:k=>`${k} 계보만 보기`,detail:'상세 페이지 열기 →',chef:'셰프',district:'지역',opened:'개업',
 sources:'출처',from:k=>`— ${k}에서 이어진 계보`,kitchen:'출발 주방',alumni:'계보 식당',
 empty:'아직 수집된 식당 기록이 없어요.',none:'저장한 식당이 아직 없어요.',
 sheet:(n,k)=>`${n} · ${k} 계보`,unconfirmed:'미확인',closed:'폐업',michelin:'미쉐린',
 selectedR:'선택한 식당',selectedK:'선택한 주방',career:'셰프 근무 이력',
 more:n=>`근거 ${n}건 더 보기`,siblings:'같은 주방에서 나온 식당'
};
const groups=[
 {id:'',label:T.all,includes:()=>true},
 {id:'ccw3',label:EN?'Culinary Class Wars 3':'흑백요리사3',includes:c=>c.includes('ccw_s3_white')},
 {id:'white',label:EN?'White Spoon':'백수저',includes:c=>c.some(x=>x.startsWith('ccw_'))},
 {id:'stars',label:EN?'MICHELIN 3 Stars':'미쉐린 3스타',includes:c=>c.some(x=>x.startsWith('michelin_3star_'))},
 {id:'seoul',label:EN?'Seoul core kitchens':'서울 핵심 주방',includes:c=>c.includes('kr_curated_hub')}
];
function groupKitchens(id){
 const group=groups.find(g=>g.id===id);
 return kitchens.filter(k=>group.includes(k.categories||[]));
}
const restaurantById=new Map(restaurants.map(r=>[r.id,r]));
const kitchenByVenue=new Map(kitchens.filter(k=>k.restaurant_id).map(k=>[k.restaurant_id,k]));
const pathPrefix=EN?'/en':'';
const kName=k=>EN?(k.name_en||k.en||k.name):k.name;
const rName=r=>EN?(r.name_en||r.name):r.name;
const chefName=r=>EN?(r.chef_en||r.chef):r.chef;
const alumniOf=kid=>alumni.filter(a=>member(a,kid));
function hueOf(id){
 const count=alumniOf(id).length;
 const tones=document.documentElement.dataset.theme==='light'
  ?['#6E4B3A','#B57600','#C85A0E','#B82600']:['#ffb036','#fff556','#ff9938','#ec562b'];
 return tones[count===0?0:count<3?1:count<6?2:3];
}
function srcList(row,...related){
 const claims=[], plain=new Set();
 for(const r of [row,...related]){
  const edges=careers(r);
  // public_seed copies curated evidence onto the origin without a projected relation.
  let legacy=edges.find(e=>e.kitchen_id&&e.kitchen_id===r.kitchen&&!e.relation);
  if(!legacy&&r.lineage_evidence?.length){
   legacy=legacyOrigin(r);
   edges.push(legacy);
  }
  for(const edge of edges){
   const refs=[...(edge.evidence||[])];
   if(edge===legacy){
    refs.push(...(r.lineage_evidence||[]));
    if(r.lineage_src&&!refs.some(ref=>ref.src===r.lineage_src))refs.unshift({src:r.lineage_src});
   }
   // A review belongs to this claim and quote, even when another claim cites the same URL.
   const unique=new Map();
   for(const ref of refs){
    if(!sourceUrl(ref.src))continue;
    unique.set(JSON.stringify([ref.src,ref.kind,ref.quote,ref.badge]),ref);
   }
   claims.push({edge,venue:r===row?'':rName(r),refs:[...unique.values()]});
  }
  for(const url of [r.lineage_src,r.michelin_src,r.official_source_url,r.bluer_official_url,r.url,...(r.press||[])]){
   if(sourceUrl(url))plain.add(url);
  }
 }
 // Lead with the selected search result, then show lineage before other affiliations.
 const priority=({edge})=>edge===state.sel.edge?0:edge.kitchen_id?1:2;
 claims.sort((a,b)=>priority(a)-priority(b));
 // Share only the source number across claims. Number in display order.
 const numbers=new Map();
 function numbered(ref){
  if(!numbers.has(ref.src))numbers.set(ref.src,numbers.size+1);
  return {...ref,number:numbers.get(ref.src)};
 }
 for(const claim of claims)claim.refs=claim.refs.map(numbered);
 const links=[...plain].filter(src=>!numbers.has(src)).map(src=>numbered({src}));
 return {claims,links,count:numbers.size};
}
const starLabel=m=>{
 // A former rating or a different branch's rating isn't a current star badge.
 const stars=/^(?:미쉐린\s*)?([123])\s*스타/.exec(m||'');
 if(stars&&!/이력|과거|휴업|폐업/.test(m))return EN?`${stars[1]} MICHELIN star${stars[1]==='1'?'':'s'}`:`미쉐린 ${stars[1]}스타`;
 if(/^(?:미쉐린\s*)?(빕|bib)/i.test(m))return EN?'MICHELIN Bib Gourmand':'미쉐린 빕 구르망';
 if(/^(?:미쉐린\s*)?(선정|플레이트|plate)/i.test(m))return EN?'MICHELIN Guide selected':'미쉐린 선정';
 return '';
};
const openedOf=r=>{const m=String(r.opened||'').match(/\d{4}(?:-\d{2})?/);return m?m[0]:T.unconfirmed};
const knownPlace=v=>v&&v.trim()&&!/미확인|미기재/.test(v)?v.trim():'';
const cityOf=r=>knownPlace(EN?CITY[r.city]||r.city:r.city);
const districtOf=r=>(EN&&AREA[r.area])||[knownPlace(r.area),cityOf(r)].filter(Boolean).join(' · ')||T.unconfirmed;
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

const state={scale:1,x:0,y:0,sel:{type:'r',id:'vinho'},filter:'',focus:'',sheet:false,savedOpen:false};
const mobileView=()=>window.matchMedia('(max-width:899px)').matches;
const relatedKitchens=k=>kitchens.filter(other=>k.parent_ids?.includes(other.id)||other.parent_ids?.includes(k.id));
function activeKid(){
 if(state.sel.type==='k')return state.sel.id;
 const r=restaurantById.get(state.sel.id);
 return state.sel.kid||state.sel.edge?.kitchen_id||(r&&origins(r)[0]?.kitchen_id)||'';
}
let clusters=[], frame;
function mapFrame(){
 const stage=$('#stage'), hud=$('.hud');
 const top=hud.offsetTop+hud.offsetHeight+8;
 stage.parentElement.style.setProperty('--hud-bottom',top+'px');
 const bottom=mobileView()&&state.sheet?stage.clientHeight-$('#sheet').offsetHeight:
  Math.min($('#legend').offsetTop,$('.zoom').offsetTop);
 return {left:10,top,w:stage.clientWidth-20,h:Math.max(1,bottom-top-8)};
}
function layout(){
 frame=mapFrame();
 const {w,h}=frame;
 const inspecting=mobileView()&&state.sheet;
 const focus=state.focus||(inspecting&&(activeKid()||kitchenByVenue.get(state.sel.id)?.id));
 const visible=focus?[K[focus]]:inspecting?[]:groupKitchens(state.filter);
 clusters=visible.map(k=>({k,places:alumniOf(k.id)}))
  .sort((a,b)=>b.places.length-a.places.length||a.k.id.localeCompare(b.k.id,'en'));
 const linked=clusters.filter(c=>c.places.length||focus);
 const dense=clusters.length*3400>w*h;
 const cols=Math.max(1,Math.min(linked.length,Math.round(Math.sqrt(linked.length*w/h*.72))));
 const rows=Math.ceil(linked.length/cols);
 const occupied=[];
 const reserve=(x,y,width)=>occupied.push({x,y,width});
 const compact=w<600||h<360;
 const width=label=>Math.min(compact?106:144,16+[...label].reduce((n,c)=>n+(/[가-힣]/.test(c)?11:7),0));
 // The map is an abstract graph. Give connected kitchens their own cells
 // and keep satellite coordinates local to the edge, even for shared alumni.
 linked.forEach((c,i)=>{
  const row=Math.floor(i/cols), columns=Math.min(cols,linked.length-row*cols);
  const cw=w/columns, ch=h/rows;
  const size=Math.min(1,cw/270,ch/190);
  const n=c.places.length, phase=(i*2.4+.35);
  c.x=cw*(i%cols+.5+(focus?0:Math.sin(phase)*.065));
  c.y=ch*(row+.5+(focus?0:Math.cos(phase)*.045));
  c.r=Math.min(ch*.22,cw*.18,Math.min(35,18+n*2)*Math.max(.5,size));
  reserve(c.x,c.y,Math.max(c.r*2,width(kName(c.k))));
  c.satellites=c.places.map((r,j)=>{
   const angle=-Math.PI/2+phase+2*Math.PI*j/n;
   const radius=(n>4?1:.83)*(j%2 ? .9 : 1);
   const rx=Math.min(cw*.33,focus?270:118)*radius, ry=Math.min(ch*.34,focus?196:94)*radius;
   const dx=Math.cos(angle), dy=Math.sin(angle);
   const x=c.x+dx*rx, y=c.y+dy*ry;
   const labelW=width(rName(r));
   const lx=Math.min(w-labelW/2,Math.max(labelW/2,x+dx*(labelW/2+9)));
   const ly=Math.min(h-12,Math.max(12,y+dy*18));
   reserve(lx,ly,labelW);
   reserve(x,y,14);
   reserve(c.x+dx*rx*.57,c.y+dy*ry*.57,16);
   return {r,x,y,lx,ly};
  });
 });
 // Fill the gaps with unlinked kitchens. A fixed low-discrepancy sequence
 // supplies candidates. Prefer room for a label and clear space around lines.
 clusters.slice(linked.length).forEach((c,i)=>{
  const labelW=width(kName(c.k)), padX=Math.min(w/3,labelW/2+4), padY=Math.min(16,h/3);
  let best=-1;
  for(let j=1;j<=360;j++){
   const t=i*360+j;
   const x=padX+(w-2*padX)*((t*.754877666)%1);
   const y=padY+(h-2*padY)*((t*.569840291)%1);
   let score=Infinity;
   for(const p of occupied){
    const dx=(x-p.x)/(dense?54:(labelW+p.width)/2+10),dy=(y-p.y)/36;
    const distance=dense ? dx*dx+dy*dy : Math.max(dx*dx,dy*dy);
    score=Math.min(score,distance);
    if(score<=best)break;
   }
   if(score>best){best=score;c.x=x;c.y=y}
  }
  c.r=dense?5:compact?7:10;
  c.satellites=[];
  reserve(c.x,c.y,labelW);
 });
}

function savedIds(){try{return JSON.parse(localStorage.getItem('kg-saved')||'[]')}catch{return []}}
function setSaved(ids){localStorage.setItem('kg-saved',JSON.stringify(ids))}

function applyTheme(theme){
 document.documentElement.dataset.theme=theme;
 localStorage.setItem('kg-theme',theme);
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 paintDust();
 renderInspector();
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
 state.scale=1;
 state.x=frame.left;
 state.y=frame.top;
 drawCam();
}
function drawCam(){
 const w=$('#world');
 w.style.transform=`translate(${state.x}px,${state.y}px) scale(${state.scale})`;
 w.style.setProperty('--inv',String(1/state.scale));
}
// Keep every marker on the map. At low zoom only labels that fit are shown.
// Selected nodes and kitchens with alumni get first choice.
function placeLabels(){
 const boxes=[];
 const nodes=[...document.querySelectorAll('.node')].sort((a,b)=>b.dataset.priority-a.dataset.priority);
 const labels=nodes.map(b=>{
  const box=b.getBoundingClientRect();
  const rect=b.firstElementChild.getBoundingClientRect();
  return {b,rect,x:box.x+box.width/2,y:box.y+box.height/2};
 });
 for(const {b,rect} of labels){
  // A long translated label can be wider than its estimated slot.
  const shift=Math.max(6-rect.left,Math.min(0,frame.w+14-rect.right));
  if(state.scale===1&&shift){
   rect.x+=shift;
   b.firstElementChild.style.translate=shift+'px';
  }
  const overlap=boxes.some(r=>rect.left<r.right+5&&rect.right>r.left-5&&rect.top<r.bottom+4&&rect.bottom>r.top-4);
  const covers=labels.some(p=>b!==p.b&&p.x>rect.left-4&&p.x<rect.right+4&&p.y>rect.top-4&&p.y<rect.bottom+4);
  const hide=overlap||(!b.classList.contains('on')&&covers);
  b.classList.toggle('quiet',hide);
  if(!hide)boxes.push(rect);
 }
}
function zoomAt(factor,mx=frame.left+frame.w/2,my=frame.top+frame.h/2){
 const next=Math.min(4,Math.max(.5,state.scale*factor));
 state.x=mx-(mx-state.x)*(next/state.scale);
 state.y=my-(my-state.y)*(next/state.scale);
 state.scale=next;
 drawCam();
 placeLabels();
}
function redraw(){
 renderChips();
 renderLegend();
 renderInspector();
 renderSaved();
 layout();
 fit();
 paint();
}
function paint(){
 const svg=$('#tracks'), box=$('#nodes');
 svg.setAttribute('width',frame.w); svg.setAttribute('height',frame.h);
 const active=activeKid();
 const ink=document.documentElement.dataset.theme==='light'?'#1C1917':'#fff';
 function rings(x,y,r){
  return [4,8].map(offset=>`<circle class="ring" cx="${x}" cy="${y}" r="${r+offset}" fill="none" stroke="${ink}" stroke-width="1.25"/>`).join('');
 }
 let tracks='', html='';
 for(const {k,x,y,r,satellites} of clusters){
  const color=hueOf(k.id);
  const dim=active&&active!==k.id;
  const on=state.sel.type==='k'&&state.sel.id===k.id;
  const id=esc(k.id);
  tracks+=`<defs><radialGradient id="halo-${id}"><stop offset="0%" stop-color="${color}" stop-opacity=".42"/><stop offset="70%" stop-color="${color}" stop-opacity=".12"/><stop offset="100%" stop-color="${color}" stop-opacity="0"/></radialGradient></defs>`;
  tracks+=`<circle class="halo" cx="${x}" cy="${y}" r="${r*2.15}" fill="url(#halo-${id})" opacity="${dim ? .55 : 1}"/>`;
  tracks+=`<circle class="hub-dot" cx="${x}" cy="${y}" r="${r}" fill="${color}"/>`;
  if(on)tracks+=rings(x,y,r);
  for(const n of satellites){
   const rest=n.r, mx=(x+n.x)/2+(n.y-y)*.18, my=(y+n.y)/2-(n.x-x)*.12;
   const selected=state.sel.type==='r'&&state.sel.id===rest.id&&active===k.id;
   tracks+=`<path class="track${dim?' dim':' on'}" d="M${x} ${y} Q ${mx} ${my} ${n.x} ${n.y}" stroke="${color}"/>`;
   tracks+=`<circle class="rest-dot" cx="${n.x}" cy="${n.y}" r="${selected?5:4}" fill="${color}"/>`;
   if(selected)tracks+=rings(n.x,n.y,5);
   html+=`<button type="button" class="node rest${dim?' dim':''}${selected?' on':''}" data-kind="r" data-kid="${id}" data-id="${esc(rest.id)}" data-priority="${selected?5:dim?1:3}" style="left:${n.x}px;top:${n.y}px;--dx:${n.lx-n.x};--dy:${n.ly-n.y};color:${color}" aria-label="${esc(rName(rest))}"><span class="plate">${esc(rName(rest))}</span></button>`;
  }
  html+=`<button type="button" class="node hub${satellites.length?'':' idle'}${dim?' dim':''}${on?' on':''}" data-kind="k" data-id="${id}" data-priority="${on?6:satellites.length?4:2}" style="left:${x}px;top:${y}px;color:${color}" aria-label="${esc(kName(k))}"><span class="plate">${esc(kName(k))}</span></button>`;
 }
 svg.innerHTML=tracks; box.innerHTML=html;
 box.querySelectorAll('.node').forEach(b=>b.onclick=e=>{
  e.stopPropagation();
  select(b.dataset.kind,b.dataset.id,b.dataset.kid);
 });
 placeLabels();
}

function select(kind,id,kid,edge,focus=false){
 state.sel={type:kind,id,kid,edge};
 const origin=activeKid();
 if(!groupKitchens(state.filter).some(k=>k.id===origin))state.filter='';
 if(focus||state.focus!==origin)state.focus=focus?origin:'';
 state.sheet=mobileView()&&!focus;
 state.savedOpen=false;
 redraw();
 history.replaceState(null,'',`${pathPrefix}/#/${kind}/${id}`);
}

function referenceLinks(refs,limit){
 if(!refs.length)return '';
 const links=refs.map(({src,badge,quote,number})=>`<a class="src-row" href="${esc(src)}" target="_blank" rel="noopener">
  <span>${String(number).padStart(2,'0')}</span><em>${esc(hostLabel(src))}</em>${badge==='AI 검토'?aiBadge(EN):''}
  ${quote?`<q>${esc(quote)}</q>`:''}</a>`);
 const more=links.length>limit?`<details><summary>${T.more(links.length-limit)}</summary>
  <div class="src-rows">${links.slice(limit).join('')}</div></details>`:'';
 return `<div class="src-rows">${links.slice(0,limit).join('')}${more}</div>`;
}
function sourceRows({claims,links}){
 const history=claims.map(({edge,venue,refs})=>{
  const label=[venue,careerLabel(edge)].filter(Boolean).join(' · ');
  return `<article class="career-claim"><h3>${esc(label)}</h3>${referenceLinks(refs,2)}</article>`;
 });
 return (history.length?`<section class="src-block"><h2>${esc(T.career)}</h2>${history.join('')}</section>`:'')+
  (links.length?`<section class="src-block"><h2>${esc(T.sources)}</h2>${referenceLinks(links,4)}</section>`:'');
}
function specRows(rows){
 return `<dl class="spec">${rows.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>`;
}
function inspectorHtml(){
 if(state.sel.type==='k'){
  const k=K[state.sel.id]; if(!k)return '';
  const list=alumniOf(k.id);
  const srcs=srcList(k,...list);
  const color=hueOf(k.id);
  const category=EN?k.category_en:k.category;
  const city=EN?k.city_en:k.city;
  const info=[EN?k.name:(k.name_en||k.en),!k.branches&&city].filter(Boolean).join(' · ');
  const ratings=k.branches?k.branches.map(b=>[EN?b.city_en:b.city,EN?`${b.stars} MICHELIN Stars (${b.year})`:`미쉐린 ${b.stars}스타 (${b.year})`]):
   (k.michelin?[[T.michelin,EN?k.michelin_en||T.unconfirmed:k.michelin]]:[]);
  const related=relatedKitchens(k);
  const venue=restaurantById.get(k.restaurant_id);
  const branch=k.branches?.find(b=>b.restaurant_id===k.restaurant_id);
  const venueLabel=[EN?'Restaurant details':'식당 정보',branch&&(EN?branch.city_en:branch.city)].filter(Boolean).join(' · ');
  const nearby=(k.related_ids||[]).map(id=>restaurantById.get(id)).filter(Boolean);
  return `<div class="insp" style="--cluster:${color}">
   <div class="insp-head"><span>${esc(T.selectedK)}</span><a class="insp-go" href="${pathPrefix}/k/${esc(k.id)}/" aria-label="${esc(T.detail)}">›</a></div>
   <div class="insp-body">
    <p class="insp-kicker"><i></i>${esc(T.kitchen)}</p>
    <div class="insp-title-row"><h1 class="insp-title">${esc(kName(k))}</h1></div>
    <p class="insp-sub">${esc(info)}</p>
    ${category?`<span class="badge star">${esc(category)}</span>`:''}
    ${specRows([[T.alumni,list.length?String(list.length):(EN?'No records yet':'기록 없음')],[T.sources,String(srcs.count)],...ratings])}
    ${venue?`<section class="src-block"><a href="${pathPrefix}/r/${esc(venue.id)}/">${esc(venueLabel)} · ${esc(rName(venue))} →</a></section>`:''}
    <section class="src-block"><h2>${esc(T.alumni)}</h2>
    ${list.length?`<div class="sibs">${list.map(r=>`<button type="button" data-jump="${esc(r.id)}">${esc(rName(r))}</button>`).join('')}</div>`:`<p class="muted">${esc(T.empty)}</p>`}
    </section>
    ${related.length?`<section class="src-block"><h2>${EN?'Related kitchens':'관련 주방'}</h2><div class="sibs">${related.map(x=>`<button type="button" data-kitchen="${esc(x.id)}">${esc(kName(x))}</button>`).join('')}</div></section>`:''}
    ${nearby.length?`<section class="src-block"><h2>${EN?'Related restaurants':'함께 볼 식당'}</h2><div class="sibs">${nearby.map(x=>`<a href="${pathPrefix}/r/${esc(x.id)}/">${esc(rName(x))}</a>`).join('')}</div></section>`:''}
    ${sourceRows(srcs)}
   </div>
   <div class="insp-foot">${list.length?`<button type="button" class="focus-cta" data-focus="${esc(k.id)}">${esc(T.focus(kName(k)))}</button>`:''}
   <a class="detail-link" href="${pathPrefix}/k/${esc(k.id)}/">${esc(T.detail)}</a></div>
  </div>`;
 }
 const r=restaurants.find(x=>x.id===state.sel.id)||restaurants.find(x=>x.id==='vinho');
 if(!r)return '';
 const kid=activeKid()||r.kitchen;
 const k=K[kid], venueKitchen=kitchenByVenue.get(r.id);
 const sibs=k?alumniOf(k.id).filter(x=>x.id!==r.id):[];
 const saved=savedIds().includes(r.id);
 const star=starLabel(r.michelin);
 const color=k?hueOf(k.id):'#C85A0E';
 const sub=[EN?r.name:r.name_en,cityOf(r),r.closed_at&&T.closed].filter(Boolean).join(' · ');
 const srcs=srcList(r);
 return `<div class="insp" style="--cluster:${color}">
  <div class="insp-head"><span>${esc(T.selectedR)}</span><a class="insp-go" href="${pathPrefix}/r/${esc(r.id)}/" aria-label="${esc(T.detail)}">›</a></div>
  <div class="insp-body">
   <p class="insp-kicker"><i></i>${esc(k?T.from(kName(k)):'')}</p>
   <div class="insp-title-row"><h1 class="insp-title">${esc(rName(r))}</h1><button type="button" class="save-ico" data-save="${esc(r.id)}" aria-pressed="${saved}">${saved?esc(T.savedOn):esc(T.save)}</button></div>
   <p class="insp-sub">${esc(sub)}</p>
   ${star?`<span class="badge star">${esc(star)}</span>`:''}
   ${specRows([[T.chef,chefName(r)||T.unconfirmed],[T.district,districtOf(r)],[T.opened,openedOf(r)],[T.sources,String(srcs.count)]])}
   ${venueKitchen?`<section class="src-block"><div class="sibs"><button type="button" data-kitchen="${esc(venueKitchen.id)}">${EN?'Kitchen profile':'주방 소개'} · ${esc(kName(venueKitchen))} →</button></div></section>`:''}
   ${sourceRows(srcs)}
   ${sibs.length?`<section class="src-block"><h2>${esc(T.siblings)}</h2><div class="sibs">${sibs.map(s=>`<button type="button" data-jump="${esc(s.id)}">${esc(rName(s))}</button>`).join('')}</div></section>`:''}
  </div>
  <div class="insp-foot">${k?`<button type="button" class="focus-cta" data-focus="${esc(k.id)}">${esc(T.focus(kName(k)))}</button>`:''}
  <a class="detail-link" href="${pathPrefix}/r/${esc(r.id)}/">${esc(T.detail)}</a></div>
 </div>`;
}
function bindInspector(root){
 if(!root)return;
 root.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>select('r',b.dataset.jump,activeKid()));
 root.querySelectorAll('[data-kitchen]').forEach(b=>b.onclick=()=>select('k',b.dataset.kitchen));
 root.querySelectorAll('[data-focus]').forEach(b=>b.onclick=()=>select('k',b.dataset.focus,null,null,true));
 root.querySelectorAll('[data-save]').forEach(b=>b.onclick=()=>{
  const id=b.dataset.save, cur=savedIds();
  setSaved(cur.includes(id)?cur.filter(x=>x!==id):cur.concat(id));
  renderInspector(); renderSaved();
 });
}
function renderInspector(){
 const html=inspectorHtml();
 const desk=$('#inspector'); if(desk){desk.innerHTML=html;bindInspector(desk)}
 const body=$('#sheet-body'); if(body){
  body.innerHTML=html;
  const head=body.querySelector('.insp-head');
  if(head){
   head.insertAdjacentHTML('beforeend',`<button type="button" class="sheet-close">${esc(T.close)}</button>`);
   head.querySelector('.sheet-close').onclick=()=>{state.sheet=false;redraw()};
  }
  bindInspector(body);
 }
 const sheet=$('#sheet');
 if(sheet){
  sheet.classList.toggle('open',state.sheet);
  sheet.inert=!state.sheet;
  $('#sheet-bar').setAttribute('aria-expanded',String(state.sheet));
 }
 const col=document.querySelector('.map-col'); if(col) col.classList.toggle('sheet-open',!!state.sheet);
 const sum=$('#sheet-sum');
 if(sum){
  if(state.sel.type==='k'&&K[state.sel.id]) sum.textContent=kName(K[state.sel.id]);
  else{const r=restaurants.find(x=>x.id===state.sel.id); const k=r&&K[activeKid()];
   sum.textContent=k?T.sheet(rName(r),kName(k)):r?rName(r):'Kitchen Genome'}
 }
}
function chooseGroup(id){
 state.filter=id;
 state.focus='';
 state.sheet=false;
 state.savedOpen=false;
 state.sel=id?{type:'k',id:groupKitchens(id)[0].id}:{type:'r',id:'vinho'};
 history.replaceState(null,'',`${pathPrefix}/${id?'#/group/'+id:''}`);
 redraw();
}
function renderChips(){
 const el=$('#chips'); if(!el)return;
 el.innerHTML=groups.map(g=>{
  const on=state.filter===g.id&&!state.focus;
  return `<button type="button" class="chip${on?' on':''}" aria-pressed="${on}" data-filter="${g.id}">${esc(g.label)} <span>${groupKitchens(g.id).length}</span></button>`;
 }).join('');
 el.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>chooseGroup(b.dataset.filter));
}
function renderLegend(){
 const el=$('#legend'); if(!el)return;
 const context=state.filter==='stars'?(EN?'Includes past ratings and other branches':'과거 3스타와 해외 지점 포함'):'';
 el.innerHTML=`${context?`<b>${context}</b>`:''}<b>${esc(T.legend)}</b><i class="heat" aria-hidden="true"></i><div class="axis"><span>1</span><span>3</span><span>5</span><span>7+</span></div>`;
}
function renderSaved(){
 const d=$('#saved-drawer'); if(!d)return;
 const button=$('#saved-btn'); if(button)button.setAttribute('aria-expanded',String(state.savedOpen));
 d.hidden=!state.savedOpen;
 if(!state.savedOpen)return;
 const ids=savedIds();
 d.innerHTML=`<h2>${esc(T.saved)}</h2>`+(ids.length?ids.map(id=>{
  const r=restaurants.find(x=>x.id===id); if(!r)return '';
  return `<button type="button" data-jump="${esc(id)}">${esc(rName(r))}</button>`;
 }).join(''):`<p class="muted">${esc(T.none)}</p>`);
 d.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>{state.savedOpen=false;select('r',b.dataset.jump)});
}

const careerRank=edge=>(ver(edge)?2:0)+(edge.relation==='current'?1:0);
function careerLabel(edge){
 const name=(EN&&edge.chef_name_en)||edge.chef_name||edge.chef_name_en;
 const kitchen=K[edge.kitchen_id];
 const relation=EN?{former:'Former staff',current:ver(edge)?'Current staff':'Affiliation',opening:'Opening',training:'Training'}
                   :{former:'과거 근무',current:ver(edge)?'재직':'재직 이력',opening:'개업',training:'수련'};
 const origin=kitchen&&(EN?`Origin · ${kName(kitchen)}`:`${kName(kitchen)} 출신`);
 const role=relation[edge.relation]||(!origin&&T.career);
 const status=careerStatus(edge,EN)||(EN?'Unverified':'미검증');
 const period=(edge.career_checking||[]).includes('period')?'':edge.period;
 return [name,origin,role,period,status].filter(Boolean).join(' · ');
}
const searchKey=value=>String(value||'').normalize('NFD').replace(/\p{M}/gu,'').normalize('NFC')
 .toLowerCase().replace(/[\s’'‘-]/g,'');
function searchHits(q){
 const key=searchKey(q); if(!key)return [];
 const matches=(...values)=>values.some(v=>searchKey(v).includes(key));
 const exact=[],partial=[];
 const guideTerms=['흑백요리사3','백수저','culinaryclasswars3','whitespoon'];
 if(guideTerms.some(term=>key.includes(term))){
  const hits=guideTerms.includes(key)?exact:partial;
  hits.push({kind:'guide',href:'/ccw3/',label:EN?'Culinary Class Wars 3':'흑백요리사3 백수저 식당',meta:EN?'Korean guide':'예고편 가이드'});
 }
 function add(row,kind,label){
  const edges=careers(row).filter(e=>matches(e.chef_name,e.chef_name_en))
   .sort((a,b)=>careerRank(b)-careerRank(a));
  const exactEdge=edges.find(e=>searchKey(e.chef_name)===key||searchKey(e.chef_name_en)===key);
  const edge=exactEdge||edges[0];
  const names=[row.name,row.en,row.name_en,row.chef,row.chef_en,row.id,...(row.aliases||[])].map(searchKey);
  if(!edge&&!names.some(name=>name.includes(key)))return;
  const hits=(exactEdge||names.includes(key))?exact:partial;
  const ratings=row.branches?.map(b=>EN?`${b.city_en} ${b.stars}★`:`${b.city} ${b.stars}스타`).join(' · ');
  const meta=kind==='k'?[T.kitchen,ratings,edge&&careerLabel(edge)].filter(Boolean).join(' · '):
   edge?careerLabel(edge):chefName(row)||'';
  hits.push({kind,id:row.id,label,meta,edge});
 }
 kitchens.forEach(k=>add(k,'k',kName(k)));
 restaurants.forEach(r=>add(r,origins(r).length?'r':'x',rName(r)));
 return exact.concat(partial).slice(0,12);
}
function renderSuggest(){
 const box=$('#suggest'), q=$('#q'); if(!box||!q)return;
 const hits=searchHits(q.value);
 if(!hits.length){box.hidden=true;box.innerHTML='';return}
 box.hidden=false;
 box.innerHTML=hits.map((h,i)=>{
  const text=`<span>${esc(h.label)}</span><small>${esc(h.meta)}</small>`;
  if(h.href)return `<a href="${esc(h.href)}">${text}</a>`;
  if(h.kind==='x')return `<a href="${pathPrefix}/r/${esc(h.id)}/">${text}</a>`;
  return `<button type="button" data-kind="${h.kind}" data-id="${esc(h.id)}" data-hit="${i}">${text}</button>`;
 }).join('');
 box.querySelectorAll('button').forEach(b=>b.onclick=()=>{
  box.hidden=true; q.value='';
  const hit=hits[b.dataset.hit];
  select(hit.kind,hit.id,null,hit.edge);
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
  zoomAt(e.deltaY<0?1.08:0.92,mx,my);
 },{passive:false});
 $('#zin').onclick=()=>zoomAt(1.35);
 $('#zout').onclick=()=>zoomAt(1/1.35);
 $('#zreset').onclick=()=>chooseGroup('');
 $('#theme-btn').onclick=()=>applyTheme(document.documentElement.dataset.theme==='light'?'dark':'light');
 const savedBtn=$('#saved-btn'); if(savedBtn) savedBtn.onclick=()=>{state.savedOpen=!state.savedOpen;renderSaved()};
 $('#q').addEventListener('input',()=>{
  if(state.savedOpen){state.savedOpen=false;renderSaved()}
  renderSuggest();
 });
 document.addEventListener('click',e=>{if(!e.target.closest('.search'))$('#suggest').hidden=true});
 document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){
   if($('#suggest').hidden&&!state.savedOpen&&state.sheet){state.sheet=false;redraw()}
   $('#suggest').hidden=true;state.savedOpen=false;renderSaved();
  }
 });
 $('#sheet-bar').onclick=()=>{state.sheet=!state.sheet;redraw()};
 addEventListener('resize',()=>{if(!mobileView())state.sheet=false;paintDust();redraw()});
}

function readHash(){
 const h=location.hash||'';
 const alias=route_aliases[h.slice(1).replace(/\/?$/,'/')];
 if(alias){location.replace(pathPrefix+alias);return}
 const match=h.match(/^#\/(k|r|group)\/([a-z0-9_-]+)\/?$/i);
 if(!match)return;
 const [,type,id]=match;
 if(type==='group'&&groups.some(g=>g.id===id)){
  state.filter=id;
  state.sel={type:'k',id:groupKitchens(id)[0].id};
 }else if((type==='k'&&Object.hasOwn(K,id))||(type==='r'&&restaurantById.has(id))){
  state.sel={type,id};
  state.sheet=mobileView();
 }
}

function boot(){
 if(!$('#kg-map'))return;
 const theme=localStorage.getItem('kg-theme')==='light'?'light':'dark';
 document.documentElement.dataset.theme=theme;
 const btn=$('#theme-btn'); if(btn) btn.textContent=theme==='dark'?T.light:T.dark;
 const q=$('#q'); if(q){q.placeholder=T.search; q.setAttribute('aria-label',T.search)}
 readHash();
 bindMap();
 paintDust();
 redraw();
 document.fonts.ready.then(()=>{if(state.scale===1){layout();fit();paint()}});
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
