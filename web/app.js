// 판정(과대평가/저평가)은 데이터가 모일 때까지 비공개. true로 바꾸면 카드·배지·필터·#/gap이 다시 보여요.
const SHOW_VERDICTS=false;
const SHOW_NEWSLETTER=false;
const SHOW_SUBMIT=false;
const {kitchens,restaurants,sources,route_aliases={}}=window.SEED;const K=Object.fromEntries(kitchens.map(k=>[k.id,k]));
const $=s=>document.querySelector(s);const esc=s=>(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const origins=r=>r.origins||(r.kitchen?[{kitchen_id:r.kitchen,chef_name:r.chef,role:r.role,period:r.period,
 lineage_status:r.lineage_status,career_checking:r.career_checking,evidence:r.lineage_evidence}]:[]);
const member=(r,kid)=>origins(r).some(o=>o.kitchen_id===kid);
const alumni=restaurants.filter(r=>origins(r).length);const ver=r=>r.lineage_status==='verified';
// 확인일은 데이터에서 계산해요: 확인·연락·폐업·크롤 날짜와 AI 검토 시각(UTC→KST) 중 가장 최신. 없으면 숨겨요
const kstDate=v=>{const t=Date.parse(v??'');return isNaN(t)?'':new Date(t+9*3600e3).toISOString().slice(0,10)};
const rowDates=r=>[r.checked,r.contacted_at,r.confirmed_at,r.closed_at,r.crawl_checked,
 ...(r.ai_reviewed||[]).flatMap(i=>[i.reviewed_at,i.date]),...(r.lineage_evidence||[]).map(x=>x.date)].map(kstDate).filter(Boolean);
const checkedLatest=restaurants.flatMap(rowDates).sort().pop()||'';
// 점수 로직은 초안(site/app.js)과 같아요
function stars(m){m=m||'';if(/3스타/.test(m))return 3;if(/2스타/.test(m))return 2;if(/1스타/.test(m))return 1;return 0}
function expertPts(m){m=m||'';const s=stars(m);if(s)return s+2; if(/빕/.test(m))return 2; if(/선정|등재/.test(m))return 1;return 0}
function rising(r){const k=K[r.kitchen];let ped=stars(k?.michelin)*10+5; if(/헤드|수석|수셰프|창립/.test(r.role))ped+=10; if(/실습/.test(r.role))ped-=10;
 const y=parseInt(r.opened);const rec=isNaN(y)?5:(y>=2022?20:y>=2017?8:2);const noStar=stars(r.michelin)?0:(/선정|등재/.test(r.michelin)?10:20);const price=0;
 let t=ped+rec+noStar+price; if(!ver(r))t*=0.5; return {t:Math.round(t),ped,rec,noStar,price}}
// 판정 공식 v2: 전문가(미쉐린 공식 등급)와 화제성(계보 출처 기사 제외)을 0–1로 맞춰 비교. 한쪽이라도 없으면 null → 판정 대기
const EXP={'3 star':1,'2 star':0.8,'1 star':0.6,'bib':0.4,'plate':0.2};const BMAX=5,TH=0.15;
function expertN(r){const m=r.michelin_official;if(m&&EXP[m]!=null)return EXP[m];if(!r.official_source_url&&!('michelin_official' in r)){const s=stars(r.michelin);if(s)return EXP[s+' star'];}return null}
function buzzN(r){const n=[...new Set([...(r.reddit_threads||[]),...(r.press||[])])].filter(u=>u&&u!==r.lineage_src).length;return n?Math.min(n,BMAX)/BMAX:null}
const r2=x=>Math.round(x*100)/100;
function gap(r){const e=expertN(r),b=buzzN(r);if(e==null||b==null)return {e,b,g:null};return {e:r2(e),b:r2(b),g:r2(e-b)}}
const vk=g=>g>TH?'under':g<-TH?'over':'even';const VT={under:'저평가',over:'과대평가',even:'균형'};
const badge=r=>(r.career_checking||[]).length?'<span class="tag">확인 중</span>':ver(r)?'<span class="tag v">출처 확인</span>':r.lineage_status==='unverified'?'<span class="tag">미검증</span>':r.lineage_status==='conflict'?'<span class="tag">출처 상충</span>':r.lineage_status==='related'?'<span class="tag">관련 이력</span>':'';
function sourceUrl(u){
 if(!u||/[\s\x00-\x1f\x7f\\#]/.test(u))return '';
 try{const p=new URL(u);return /^https?:$/.test(p.protocol)&&!p.username&&!p.password?u:''}catch{return ''}
}
const link=(u,t)=>sourceUrl(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${t||'출처'}</a>`:'<span>출처 없음</span>';
function edgeBadge(edge){
 const checking=edge.career_checking||[];
 return badge({...edge,career_checking:checking.filter(f=>f==='chef'||f==='kitchen')})+
  (checking.some(f=>f==='role'||f==='period')&&!checking.includes('chef')&&!checking.includes('kitchen')?'<span class="tag">확인 중</span>':'');
}
function careerEdges(r){
 const relation={former:'이전 근무',current:'재직',training:'수련',opening:'개업'};
 return [...origins(r),...(r.career_affiliations||[])].filter(o=>o.relation).map(o=>{
  const k=K[o.kitchen_id];
  return `<li>${k?`<a href="#/k/${k.id}">${esc(k.name)}</a> · `:''}${esc(o.chef_name)} · ${relation[o.relation]||''}${prole(o.role)}${o.period?' · '+esc(o.period):''} ${edgeBadge(o)}${lineageEvidence({lineage_evidence:o.evidence})}</li>`;
 }).join('');
}
function lineageEvidence(r){
 const labels={lineage:'출신 주방',affiliation:'개업·재직',location:'지역'};
 const items=(r.lineage_evidence||[]).filter(x=>x.quote&&sourceUrl(x.src));
 return items.length?`<ul>${items.map(x=>`<li>${labels[x.kind]||'근거'}${x.badge==='AI 검토'?' <span class="tag ai">AI 검토</span>':''} · “${esc(x.quote)}” (${link(x.src)})</li>`).join('')}</ul>`:'';
}
const news=()=>!SHOW_NEWSLETTER?"":`<section class="card" id="news"><h2 style="margin-top:0">뉴스레터</h2><p class="muted">새로 문 연 계보 식당과 셰프 이동 소식을 한 주에 한 번 보내 드려요. 지금은 준비 중이에요.</p><div class="news"><input type="email" placeholder="이메일 주소" aria-label="이메일 주소" disabled><button class="btn p" disabled>구독하기</button></div></section>`;
const cut=(t,n)=>{t=(t??'').toString();return t.length>n?t.slice(0,n-1)+'…':t};
const legend=`<div class="legend"><span><i></i>출처 확인</span><span><i class="d"></i>미검증</span></div>`;
// 판정: 기존 gap() 점수만 써요. 서울 밖이거나 신호가 하나도 없으면 '판정 대기'
function vd(r){const g=gap(r);if(r.city!=='서울'||g.g==null)return {k:'wait',t:'판정 대기',g};const k=vk(g.g);return {k,t:VT[k],g}}
let VF='';const shown=a=>!VF||vd(a).k===VF;
// 짧은 직책만 이름 옆 같은 줄에 보여요. 괄호 안을 빼고 8자 이하면 표시하고, 아니면 생략해요
const srole=r=>{if(norole(r))return '';const t=(r||'').replace(/\s*[(（][^)）]*[)）]/g,'').trim();return t&&t!=='출신'&&t.length<=8?` <span class="r">${esc(t)}</span>`:''};
// 근거 패널에는 길이 제한 없이 직책을 그대로 붙여요. 없거나 '출신'뿐이면 생략해요
const prole=r=>{if(norole(r))return '';const t=(r||'').replace(/\s*[(（][^)）]*[)）]/g,'').trim();return t&&t!=='출신'?' · '+esc(t):''};
// 식당 카드 메타는 한 줄만: 지역 · 업종. 둘 다 없으면 줄 자체를 생략해요
const tmeta=a=>{const m=[a.area,a.cuisine].filter(Boolean).join(' · ');return m?`<span class="m">${esc(m)}</span>`:''};
const VST={under:'fill:var(--accent);stroke:var(--accent)',over:'fill:var(--surface);stroke:var(--ink)',even:'fill:var(--surface);stroke:var(--ink-2)',wait:'fill:none;stroke:var(--dash)'};
const VTX={under:'fill:var(--on-accent)',over:'fill:var(--ink)',even:'fill:var(--ink-2)',wait:'fill:var(--ink-2)'};
// 이름 미기재 셰프(출신 셰프/셀프)는 묶지 않아요. 나머지는 (주방, 셰프)로 묶어요
const anon=c=>!(c||'').trim()||/출신\s*(셰프|셀프)/.test(c);const norole=r=>!r||/^출신\s*\(?직책 미기재\)?$/.test(r);
function chefs(L){const seen={},out=[];L.forEach(a=>{const key=a.chef_id||(anon(a.chef)?a.id:a.kitchen+'|'+a.chef);
 if(seen[key]){if(!seen[key].role&&a.role)seen[key].role=a.role;seen[key].items.push(a)}else{const n={chef:a.chef,role:a.role||'',items:[a]};seen[key]=n;out.push(n)}});return out}
function tree(kid){const k=K[kid];const all=alumni.filter(a=>member(a,kid));
 const rows=all.filter(shown).flatMap(a=>origins(a).filter(o=>o.kitchen_id===kid).map(o=>({...a,...o,
  kitchen:kid,chef:o.chef_name,role:o.role,origin:o})));
 const nodes=chefs(rows);
 nodes.forEach(n=>{n.items=[...new Map(n.items.map(a=>[a.id,a])).values()]});
 const nr=new Set(rows.map(a=>a.id)).size;
 const careers=careerEdges(k);
 const s=`<div class="tree"><div class="torg"><b>${esc(k.name)}</b><span>셰프 ${nodes.length}명 · 식당 ${nr}곳</span></div>`;
 if(!nodes.length&&careers)return s+`<ul>${careers}</ul></div>`;
 if(!nodes.length)return s+`<p class="muted tempty">${all.length?'이 판정에 해당하는 식당이 없어요.':'아직 수집된 출신 셰프 기록이 없어요.'}</p></div>`;
 return s+'<ul class="tnodes">'+nodes.map(n=>`<li class="tnode${n.items.some(ver)?' v':''}"><div class="tchef">${esc(n.chef)}${srole(n.role)}${n.items.length>1?`<span class="tc">식당 ${n.items.length}</span>`:''}</div><ul class="titems">${n.items.map(a=>`<li class="${ver(a)?'':'u'}${a.closed_at?' x':''}"><button type="button" class="tn${ver(a)?'':' u'}${a.closed_at?' x':''}" data-id="${a.id}" aria-haspopup="dialog" aria-label="${esc(a.name)}${a.closed_at?' (폐업)':''} 근거 열기"><b>${esc(a.name)}${a.closed_at?' <span class="cl">폐업</span>':''}</b>${tmeta(a)}${a.origin.relation?edgeBadge(a.origin):a.career_checking?.length?badge(a):''}${vbadge(a)}</button></li>`).join('')}</ul></li>`).join('')+'</ul></div>'}
const vbadge=a=>{if(!SHOW_VERDICTS)return '';const v=vd(a);return `<span class="vb ${v.k}">${v.t}${v.k!=='wait'?' '+(v.g.g>0?'+':'')+v.g.g:''}</span>`};
function vfilter(){if(!SHOW_VERDICTS)return '';return `<div class="chips" role="group" aria-label="판정 필터">${[['','전체'],['under','저평가만 보기'],['over','과대평가만 보기'],['even','균형만 보기']].map(([k,t])=>`<button type="button" class="chip ${VF===k?'on':''}" aria-pressed="${VF===k}" data-vf="${k}">${t}</button>`).join('')}</div>`}
function panel(id,btn){const a=restaurants.find(x=>x.id===id);const v=vd(a);const dl=$('#panel');
 const originLinks=origins(a).map(o=>K[o.kitchen_id]?`<a href="#/k/${K[o.kitchen_id].id}">${esc(K[o.kitchen_id].name)}</a>`:'').filter(Boolean).join(' · ');
 dl.innerHTML=`<form method="dialog" class="pclose"><button class="btn g" aria-label="닫기">닫기</button></form><p class="mono" style="margin:0">근거 패널</p><h2 id="ptitle" style="margin:var(--s1) 0">${esc(a.name)} ${badge(a)} ${vbadge(a)}</h2>
 <p class="muted why">${!SHOW_VERDICTS?'':v.k==='wait'?'판정 대기 · 비교할 신호가 아직 없거나 서울 밖이에요':'전문가 '+v.g.e+' − 화제성 '+v.g.b+' = '+(v.g.g>0?'+':'')+v.g.g}  · ${esc(a.michelin)} · ${link(a.michelin_src,'미쉐린 출처')}</p>
 ${originLinks?`<p class="why">출신 주방: ${originLinks}${prole(a.role)} · ${link(a.lineage_src,'계보 출처')}${a.checked?' · 확인일 '+esc(a.checked):''}</p>`:''}${lineageEvidence(a)}${careerEdges(a)?`<ul>${careerEdges(a)}</ul>`:''}
 <p><a class="btn g" href="#/r/${a.id}" data-close-panel>식당 페이지로</a> ${saveBtn(a.id)}</p>`;
 dl.setAttribute('aria-labelledby','ptitle');dl.showModal();dl.querySelector('.pclose button').focus();dl.addEventListener('close',()=>{btn&&btn.focus()},{once:true});
 dl.querySelector('[data-close-panel]')?.addEventListener('click',()=>dl.close());bindSave(dl)}
function bindTree(){document.querySelectorAll('.tn').forEach(n=>{n.onclick=()=>panel(n.dataset.id,n)});
 document.querySelectorAll('[data-vf]').forEach(b=>b.onclick=()=>{VF=b.dataset.vf;route.keep=1;route();route.keep=0;const f=document.querySelector(`[data-vf="${VF}"]`);f&&f.focus()});
 bindKitchenFilters();bindSave(document)}
function verdict(){if(!SHOW_VERDICTS)return news();const L=alumni.filter(a=>a.city==='서울'&&ver(a)&&a.official_source_url).map(r=>({r,g:gap(r)})).filter(x=>x.g.g!=null).sort((a,b)=>Math.abs(b.g.g)-Math.abs(a.g.g));if(!L.length)return news();const {r,g}=L[0];const v=VT[vk(g.g)];
 return `<section class="card verdict" aria-label="이번 주 판정"><p class="mono" style="margin:0">이번 주 판정 · 초안</p>
 <h2 style="margin:var(--s1) 0"><a href="#/r/${r.id}" style="color:var(--ink);text-decoration:none">${esc(r.name)}</a> <span class="vd">${v} ${g.g>0?'+':''}${g.g}</span></h2>
 <p class="why muted" style="margin:0">전문가 ${g.e} − 화제성 ${g.b} · ${esc(r.michelin)} · ${link(r.michelin_src,'미쉐린 출처')}</p>
 <a class="chip lb" href="#/k/${r.kitchen}">${esc(K[r.kitchen].name)} 출신 · ${esc(cut(r.role,14))} → 계보 보기</a>
 <a class="muted" href="#/gap" style="display:inline-flex;min-height:var(--tap);align-items:center">과대평가 vs 저평가 전체 보기</a></section>${news()}`}
const GROUPS=[['all','전체'],['star','미슐랭 3스타'],['white','흑백요리사 백수저'],['seoul','서울 핵심 주방']];
const GROUP_LABEL={star:'미슐랭 3스타',white:'흑백요리사 백수저',seoul:'서울 핵심 주방'};
const GROUP_COLOR={star:'#1B4FD8',white:'#0E7C5B',seoul:'#D98A16',all:'#DF5327'};
const FOLDER_COLORS=['#1B4FD8','#0E7C5B','#DF5327','#D98A16'];
const ART=[['#243447','#c8453a','#e7d7c8'],['#1d1a14','#d98aa0','#c8453a'],['#1c2420','#e9dcc8','#c9587a'],['#3b2a1e','#c8453a','#e7d7c8'],['#2a2f35','#dfe6e4','#8d9aa0'],['#4a3520','#efe6d2','#c9b48a']];
let KF='all',KQ='',SQ='',ST='all';
function groupsOf(k){const c=k.categories||[];const g=[];
 if(c.includes('michelin_3star_kr')||c.includes('michelin_3star_global'))g.push('star');
 if(c.some(x=>String(x).startsWith('ccw_')))g.push('white');
 if(c.includes('kr_curated_hub'))g.push('seoul');
 return g}
function groupBadges(k){return groupsOf(k).map(g=>`<span class="tag">${GROUP_LABEL[g]}</span>`).join('')}
function kitchenCount(k){return alumni.filter(a=>member(a,k.id)).length}
function folderColor(k,i){const g=groupsOf(k);if(g.includes('star'))return GROUP_COLOR.star;if(g.includes('white'))return GROUP_COLOR.white;if(g.includes('seoul'))return GROUP_COLOR.seoul;return FOLDER_COLORS[i%FOLDER_COLORS.length]}
function hashHue(id){let n=0;for(const ch of String(id||''))n=(n*33+ch.charCodeAt(0))>>>0;return ART[n%ART.length]}
function visibleKitchens(){const q=(KQ||SQ).trim().toLowerCase();
 return kitchens.filter(k=>(KF==='all'||groupsOf(k).includes(KF))&&(!q||[k.name,k.en,k.chef,k.city].filter(Boolean).join(' ').toLowerCase().includes(q)))}
function savedIds(){try{const v=JSON.parse(localStorage.getItem('kg-saved')||'[]');return Array.isArray(v)?v:[]}catch(e){return []}}
function isSaved(id){return savedIds().includes(id)}
function toggleSaved(id){const next=savedIds();const i=next.indexOf(id);if(i>=0)next.splice(i,1);else next.push(id);try{localStorage.setItem('kg-saved',JSON.stringify(next))}catch(e){} }
function saveBtn(id){const on=isSaved(id);return `<button type="button" class="save plus" data-save="${esc(id)}" aria-pressed="${on}" aria-label="${on?'저장 해제':'저장'}"><span class="sr">${on?'저장됨':'저장'}</span></button>`}
function bindSave(root){(root||document).querySelectorAll('[data-save]').forEach(b=>b.onclick=e=>{e.preventDefault();e.stopPropagation();toggleSaved(b.dataset.save);
 const on=isSaved(b.dataset.save);b.setAttribute('aria-pressed',on);b.setAttribute('aria-label',on?'저장 해제':'저장');
 const lab=b.querySelector('.sr');if(lab)lab.textContent=on?'저장됨':'저장';else b.textContent=on?'저장됨':'저장';
 if((location.hash||'')==='#/saved'){route.keep=1;route();route.keep=0}})}
function galleryCard(r){const art=hashHue(r.id);const meta=[r.chef||'셰프 미확인',r.kitchen&&K[r.kitchen]?K[r.kitchen].name:'',r.area].filter(Boolean).join(' · ');
 return `<article class="gcard"><a class="cover" href="#/r/${esc(r.id)}"><div class="gart" style="--c0:${art[0]};--c1:${art[1]};--c2:${art[2]}"></div><div class="gcap"><b>${esc(r.name)}</b><span>${esc(meta)}</span>${ver(r)?'<i>출처 확인</i>':''}</div></a>${saveBtn(r.id)}</article>`}
function chefRows(){const seen=new Map();restaurants.forEach(r=>{const name=(r.chef||'').trim();if(!name||/출신/.test(name))return;if(!seen.has(name))seen.set(name,[]);seen.get(name).push(r)});return [...seen.entries()]}
function searchBar(){const tabs=[['all','전체'],['kitchens','모태 주방 '+kitchens.length],['restaurants','식당 '+restaurants.length],['chefs','셰프']];
 return `<div class="museum-search"><div class="search-tabs" role="tablist" aria-label="검색 범위">${tabs.map(([k,t])=>`<button type="button" class="search-tab" role="tab" aria-selected="${ST===k}" data-st="${k}">${t}</button>`).join('')}</div>
 <form class="search-bar" data-search><input id="sq" type="search" value="${esc(SQ)}" placeholder="주방, 식당, 셰프를 찾아요" aria-label="검색" autocomplete="off"><button class="search-go" type="submit">검색</button></form></div>
 <div class="search-results" id="search-results">${searchResults()}</div>`}
function searchResults(){const q=SQ.trim().toLowerCase();if(!q)return '';
 const hit=t=>String(t||'').toLowerCase().includes(q);
 const ks=(ST==='all'||ST==='kitchens')?kitchens.filter(k=>hit([k.name,k.en,k.chef,k.city].filter(Boolean).join(' '))):[];
 const rs=(ST==='all'||ST==='restaurants')?restaurants.filter(r=>hit([r.name,r.chef,r.area,r.cuisine,r.city,r.kitchen&&K[r.kitchen]&&K[r.kitchen].name].filter(Boolean).join(' '))):[];
 const cs=(ST==='all'||ST==='chefs')?chefRows().filter(([name])=>hit(name)):[];
 if(!ks.length&&!rs.length&&!cs.length)return '<p class="muted">해당하는 기록이 없어요.</p>';
 return `${ks.length?`<p class="muted">모태 주방 ${ks.length}곳</p><div class="folder-stack">${folderRows(ks)}</div>`:''}${cs.length?`<p class="muted">셰프 ${cs.length}명</p><ul class="kitchen-list">${cs.map(([name,items])=>`<li><a href="#/r/${esc(items[0].id)}"><span>${esc(name)}</span><small>${items.length}곳 · ${esc(items[0].name)}</small></a></li>`).join('')}</ul>`:''}${rs.length?`<p class="muted">식당 ${rs.length}곳</p><div class="gallery">${rs.map(galleryCard).join('')}</div>`:''}`}
function folderTab(k,sel,i){return `<a class="folder-tab${k.id===sel?' on':''}" href="#/k/${esc(k.id)}" style="--fc:${folderColor(k,i)}">${esc(k.name)}<small>${kitchenCount(k)?kitchenCount(k)+'곳':'기록 없음'}</small></a>`}
function folderRows(list,sel){const rows=[];for(let i=0;i<list.length;i+=3)rows.push(list.slice(i,i+3));
 return rows.map((chunk,ri)=>`<div class="folder-row" style="--fc:${folderColor(chunk[0],ri)}"><div class="folder-body"><span class="folder-meta">${esc(groupsOf(chunk[0]).map(g=>GROUP_LABEL[g]).join(' · ')||'모태 주방')}</span></div><div class="folder-tabs">${chunk.map((k,j)=>folderTab(k,sel,ri*3+j)).join('')}</div></div>`).join('')}
function groupFolders(){return `<div class="folder-stack">${GROUPS.filter(([k])=>k!=='all').map(([k,t])=>{
 const n=kitchens.filter(x=>groupsOf(x).includes(k)).length;
 return `<div class="folder-row" style="--fc:${GROUP_COLOR[k]}"><div class="folder-body"><span class="folder-meta">${n}곳</span></div><div class="folder-tabs"><button type="button" class="folder-tab ${KF===k?'on':''}" data-kf="${k}" style="--fc:${GROUP_COLOR[k]}">${t}<small>${n}곳</small></button></div></div>`}).join('')}</div>`}
function kitchenList(sel){const L=visibleKitchens();
 return `<label class="muted" for="kq">주방 찾기</label><input id="kq" type="search" value="${esc(KQ)}" placeholder="주방, 셰프, 도시" autocomplete="off">
 <div class="folder-stack">${L.length?folderRows(L,sel):'<p class="muted">해당하는 주방이 없어요.</p>'}</div>`}
function groupFilters(){return `<div class="chips" role="group" aria-label="모태 주방 구분">${GROUPS.map(([k,t])=>`<button type="button" class="chip ${KF===k?'on':''}" aria-pressed="${KF===k}" data-kf="${k}">${t}</button>`).join('')}</div>`}
function bindKitchenFilters(){document.querySelectorAll('[data-kf]').forEach(b=>b.onclick=()=>{KF=b.dataset.kf;route.keep=1;route();route.keep=0;const f=document.querySelector(`[data-kf="${KF}"]`);f&&f.focus()});
 document.querySelectorAll('[data-st]').forEach(b=>b.onclick=()=>{ST=b.dataset.st;route.keep=1;route();route.keep=0;const f=document.querySelector(`[data-st="${ST}"]`);f&&f.focus()});
 const q=$('#kq');if(q){q.oninput=()=>{KQ=q.value;route.keep=1;route();route.keep=0;const n=$('#kq');if(n){n.focus();n.setSelectionRange(n.value.length,n.value.length)}}}
 const s=$('#sq');if(s){s.oninput=()=>{SQ=s.value;KQ=s.value;
  if($('#list')&&$('#fk')){renderList();return}
  route.keep=1;route();route.keep=0;const n=$('#sq');if(n){n.focus();n.setSelectionRange(n.value.length,n.value.length)}}}
 const form=document.querySelector('[data-search]');if(form)form.onsubmit=e=>{e.preventDefault();SQ=($('#sq')&&$('#sq').value)||'';KQ=SQ;
  if($('#list')&&$('#fk')){renderList();return}
  route.keep=1;route();route.keep=0}}
function citeKitchen(k){const src=k.michelin_src||k.official_source_url||(k.sources||[])[0];
 return `<p class="cite">${k.checked?'확인일 '+esc(k.checked):'확인일 기록 없음'}${src?' · '+link(src,'출처'):''}</p>`}
function sourceNotes(k){const src=k.michelin_src||k.official_source_url||(k.sources||[])[0];
 const notes=[['출처 메모',(k.michelin||'미확인')+(k.checked?' · '+k.checked:'')],['확인일',k.checked||'기록 없음']];
 if(src)notes.push(['원문',src]);
 return `<div class="notes">${notes.map((n,i)=>`<article class="note-card"><h3>${esc(n[0])}</h3><p>${i===2&&src?link(src,'출처 열기'):esc(n[1])}</p></article>`).join('')}</div>`}
function chainBlock(title,ids){const rows=ids.map(id=>K[id]).filter(Boolean);
 if(!rows.length)return '';
 return `<div class="chain"><p class="kicker">${title}</p>${rows.map((k,i)=>`<a href="#/k/${esc(k.id)}" style="--fc:${folderColor(k,i)}"><span>${esc(k.name)}${groupBadges(k)}</span><small>${kitchenCount(k)?kitchenCount(k)+'곳':'기록 없음'}</small></a>`).join('')}</div>`}
function kitchenDossier(id){const k=K[id];if(!k)return '<p class="muted">찾는 주방이 없어요.</p>';
 const parents=(k.parent_ids||[]).filter(pid=>K[pid]);
 const children=kitchens.filter(x=>(x.parent_ids||[]).includes(id)).map(x=>x.id);
 const home=k.restaurant_id&&restaurants.find(r=>r.id===k.restaurant_id);
 const color=folderColor(k,0);
 return `<article class="binder dossier" style="--fc:${color}">
 <nav class="side-tabs" aria-label="계보 단계">${parents.map(pid=>`<a class="side-tab" href="#/k/${esc(pid)}" style="--sc:${folderColor(K[pid],1)}">${esc(K[pid].name)}</a>`).join('')}${children.map(cid=>`<a class="side-tab" href="#/k/${esc(cid)}" style="--sc:${folderColor(K[cid],2)}">${esc(K[cid].name)}</a>`).join('')}</nav>
 <div class="binder-sheet"><div class="binder-holes" aria-hidden="true"><i style="top:36px"></i><i style="top:50%"></i><i style="bottom:36px"></i></div><div class="binder-clip" aria-hidden="true"></div><nav class="crumb" aria-label="계보 경로"><a href="#/">계보도</a>${parents.map(pid=>`<span aria-hidden="true">/</span><a href="#/k/${esc(pid)}">${esc(K[pid].name)}</a>`).join('')}<span aria-hidden="true">/</span><span>${esc(k.name)}</span></nav>
 <p class="kicker">모태 주방</p><h3>${esc(k.name)} <small class="muted">${esc(k.en||'')}</small></h3>
 <p>${groupBadges(k)}</p>
 <p class="muted">${[k.chef,k.city,k.country].filter(Boolean).map(esc).join(' · ')}</p>
 <p>${esc(k.michelin||'미확인')}</p>${citeKitchen(k)}${sourceNotes(k)}
 ${home?`<p><a href="#/r/${esc(home.id)}">${esc(home.name)}</a> 식당 기록</p>`:''}
 ${chainBlock('이전 주방',parents)}${chainBlock('이어진 주방',children)}
 ${tree(id)}</div></article>`}
function home(sel){sel=K[sel]?sel:'';
 const hero=`<section class="archive-hero"><p class="kicker">서울 셰프 계보</p><h1><span class="display-en">Chef Lineage</span><span class="display-ko">그 셰프, 어느 주방에서 왔을까요?</span></h1><p class="lead">모태 주방 ${kitchens.length}곳을 기준으로, 그 주방을 거친 셰프들이 어느 식당을 열었거나 이끄는지 출처와 함께 따라가요. 주방을 누르면 이전 주방과 이어진 식당까지 볼 수 있어요.</p>
 <div class="cta"><a class="btn p" href="#lineage">셰프 DNA 계보도 보기</a><a class="btn g" href="#/dir">식당 목록</a></div>
 <ul class="stats"><li><b>${kitchens.length}</b><span>모태 주방</span></li><li><b>${alumni.length}</b><span>계보 식당</span></li><li><b>${restaurants.length}</b><span>전체 식당</span></li></ul>
 ${searchBar()}</section>`;
 if(sel)return `<section class="folder-desk" id="lineage"><p class="cta"><a class="btn g" href="#/">주방 목록으로</a></p>${kitchenDossier(sel)}<h2>셰프 DNA 계보도 <span class="mono">LINEAGE MAP</span></h2>${legend}${vfilter()}${groupFilters()}${kitchenList(sel)}</section>`;
 return `${verdict()}${hero}
 <section class="folder-desk" id="lineage"><h2>셰프 DNA 계보도 <span class="mono">LINEAGE MAP</span></h2>${legend}${vfilter()}${groupFilters()}${groupFolders()}${kitchenList()}
 <div class="binder" style="--fc:#1B4FD8"><div class="binder-sheet"><div class="binder-holes" aria-hidden="true"><i style="top:36px"></i><i style="top:50%"></i><i style="bottom:36px"></i></div><div class="binder-clip" aria-hidden="true"></div><p class="muted">주방을 누르면 2–3단계 계보가 열려요. 미슐랭 3스타, 흑백요리사 백수저, 서울 핵심 주방으로 나눠 볼 수 있어요.</p><p><a href="/ccw3/">흑백요리사 3 가이드</a></p></div></div></section>
 <p class="muted wrap">원조 주방 ${kitchens.length}곳 · 계보 식당 ${alumni.length}곳(출처 확인 ${alumni.filter(ver).length}, 확인 중 ${alumni.filter(a=>(a.career_checking||[]).length).length}, 미검증 ${alumni.filter(a=>!ver(a)&&!(a.career_checking||[]).length).length}) · 비교용 레스토랑 ${restaurants.length-alumni.length}곳${checkedLatest?' · 확인일 '+esc(checkedLatest):''}</p>${news()}`}
function dir(){const ks=[...new Set(alumni.flatMap(a=>origins(a).map(o=>o.kitchen_id)))];return `<section class="museum-band"><p class="page-display">Restaurant Directory</p><h1>식당 목록</h1><p class="lead">동네와 모태 주방으로 바로 걸러 볼 수 있어요.</p>${searchBar()}</section>${groupFilters()}<div class="filters"><select id="fk" aria-label="원조 주방"><option value="">원조 주방 전체</option>${ks.map(k=>`<option value="${k}">${esc(K[k].name)}</option>`).join('')}</select>
 <select id="fc" aria-label="도시"><option value="">도시 전체</option>${[...new Set(restaurants.map(r=>r.city).filter(Boolean))].sort().map(c=>`<option>${esc(c)}</option>`).join('')}</select><select id="fa" aria-label="동네"><option value="">동네 전체</option>${[...new Set(restaurants.map(r=>r.area).filter(Boolean))].sort().map(c=>`<option>${esc(c)}</option>`).join('')}</select><select id="ft" aria-label="유형"><option value="">유형 전체</option><option value="alumni">계보 식당</option><option value="established">비교용 레스토랑</option></select><select id="fv" aria-label="검증"><option value="">검증 전체</option><option value="verified">출처 확인</option><option value="unverified">미검증</option></select></div><div id="list"></div>`}
function renderList(){const f={k:$('#fk').value,c:$('#fc').value,a:$('#fa')?$('#fa').value:'',t:$('#ft').value,v:$('#fv').value};
 const q=SQ.trim().toLowerCase();
 const L=restaurants.filter(r=>(!f.k||member(r,f.k))&&(!f.c||r.city===f.c)&&(!f.a||r.area===f.a)&&(!f.t||r.type===f.t)&&(!f.v||r.lineage_status===f.v)&&(KF==='all'||origins(r).some(o=>K[o.kitchen_id]&&groupsOf(K[o.kitchen_id]).includes(KF)))&&(!q||[r.name,r.chef,r.area,r.cuisine].filter(Boolean).join(' ').toLowerCase().includes(q)));
 $('#list').innerHTML=`<p class="muted">${L.length}곳</p><div class="gallery-wall"><div class="gallery">`+L.map(galleryCard).join('')+'</div></div>';bindSave($('#list'))}
function risingPage(){const L=alumni.filter(a=>a.city==='서울'&&!a.closed_at).map(a=>({a,s:rising(a)})).sort((x,y)=>y.s.t-x.s.t);
 return `<p class="draft" role="note">비공개 초안이에요. 데이터를 모으는 중이라 순위가 바뀔 수 있어요.</p><h1>다음에 뜰 집</h1><p class="lead">출신 주방의 별 수와 직책, 오픈 연도, 아직 별이 없는지를 더한 초안 점수예요. 가격은 수집 전이라 0점이고, 미검증 계보는 절반만 반영해요. 서울만 넣었어요.</p>
 <ol class="rows">${L.map((x,i)=>`<li><span class="n">${i+1}</span><a href="#/r/${x.a.id}">${esc(x.a.name)}</a><span class="sc">${x.s.t}점</span><span class="why">출신 ${x.s.ped} + 최근성 ${x.s.rec} + 별 없음 ${x.s.noStar} + 가격 ${x.s.price}${ver(x.a)?'':' × 0.5(미검증)'} · ${esc(K[x.a.kitchen].name)} ${esc(x.a.role)} · ${link(x.a.lineage_src,'계보 출처')}</span></li>`).join('')}</ol>${SHOW_VERDICTS?'<p><a class="btn g" href="#/gap">과대평가 vs 저평가 보기</a></p>':''}`}
function gapPage(){const L=restaurants.filter(r=>r.city==='서울').map(r=>({r,g:gap(r)})).filter(x=>x.g.g!=null).sort((a,b)=>b.g.g-a.g.g);
 return `<p class="draft" role="note">비공개 초안이에요. 데이터를 모으는 중이라 순위가 바뀔 수 있어요.</p><h1>과대평가 vs 저평가</h1><p class="lead">미쉐린 등급 점수에서 화제성(Reddit 스레드와 기사 수, 직접 모은 표본)을 뺐어요. 플러스면 저평가(평가에 비해 덜 알려짐), 마이너스면 과대평가(평가보다 화제가 큼)로 봐요. 표본이 작아서 참고로만 봐 주세요.</p>
 <ol class="rows">${L.map(({r,g},i)=>`<li><span class="n">${i+1}</span><a href="#/r/${r.id}">${esc(r.name)}</a><span class="sc">${g.g>0?'+':''}${g.g}</span><span class="why">${VT[vk(g.g)]} · 전문가 ${g.e} − 화제성 ${g.b} · ${esc(r.michelin)} ${link(r.michelin_src,'미쉐린 출처')}</span></li>`).join('')}</ol>`}
function rpage(id){const r=restaurants.find(x=>x.id===id);if(!r)return '<h1>찾는 식당이 없어요</h1>';const g=gap(r);const edges=careerEdges(r);
 const originRows=origins(r).map(o=>{const k=K[o.kitchen_id];if(!k)return '';const parents=(k.parent_ids||[]).filter(pid=>K[pid]);
  return `<p>${parents.map(pid=>`<a href="#/k/${esc(pid)}">${esc(K[pid].name)}</a>`).join(' · ')}${parents.length?' → ':''}<a href="#/k/${k.id}">${esc(k.name)}</a> ${esc(o.role||r.role||'')} → ${esc(r.name)}${r.opened?' ('+esc(r.opened)+')':''}</p>`}).join('');
 const notes=`<div class="notes">${r.lineage_src?`<article class="note-card"><h3>계보 출처</h3><p>${link(r.lineage_src,'계보 출처')}${r.checked?' · '+esc(r.checked):''}</p></article>`:''}${r.michelin_src?`<article class="note-card"><h3>미쉐린</h3><p>${link(r.michelin_src,'미쉐린 출처')}</p></article>`:''}</div>`;
 return `<section class="folder-desk"><article class="binder dossier" style="--fc:#1B4FD8"><div class="binder-sheet"><div class="binder-holes" aria-hidden="true"><i style="top:36px"></i><i style="top:50%"></i><i style="bottom:36px"></i></div><div class="binder-clip" aria-hidden="true"></div><p class="kicker">식당</p><h1>${esc(r.name)} ${badge(r)}</h1><p class="lead">${esc(r.chef)}${r.area?' · '+esc(r.area):''}${r.cuisine?' · '+esc(r.cuisine):''}${r.city?' · '+esc(r.city):''}</p>
 <p>${saveBtn(r.id)}</p>${notes}
 ${r.kitchen||edges||origins(r).length?`<section class="card"><h2 style="margin-top:0">셰프 DNA 계보</h2>${originRows}${r.lineage_src?`<p class="muted">${link(r.lineage_src,'계보 출처')}${r.checked?' · 확인일 '+esc(r.checked):''}${r.note?' · '+esc(r.note):''}</p>`:''}${lineageEvidence(r)}${edges?`<ul>${edges}</ul>`:''}</section>`:''}
 <section class="card"><h2 style="margin-top:0">평판</h2><dl><dt>미쉐린</dt><dd>${esc(r.michelin)} · ${link(r.michelin_src)}</dd><dt>블루리본</dt><dd>${esc(r.bluer)}</dd>
 <dt>Reddit</dt><dd>${(r.reddit_threads||[]).length?r.reddit_threads.map((u,i)=>link(u,'스레드 '+(i+1))).join(' · '):'없음'}</dd>
 <dt>언론</dt><dd>${(r.press||[]).length?r.press.map((u,i)=>link(u,'기사 '+(i+1))).join(' · '):'없음'}</dd>
 <dt>가격</dt><dd>${esc(r.price||'미수집')} ${r.price_src?link(r.price_src):''}</dd>${SHOW_VERDICTS?`<dt>차이 점수</dt><dd>${g.g==null?'판정 대기':(g.g>0?'+':'')+g.g} (초안)</dd>`:''}</dl></section>
 ${sourceUrl(r.url)?`<p><a class="btn g" href="${esc(r.url)}" target="_blank" rel="noopener">공식 채널</a></p>`:''}</div></article></section>`}
function savedPage(){const ids=savedIds();const L=ids.map(id=>restaurants.find(r=>r.id===id)).filter(Boolean);
 return `<h1>저장</h1><p class="lead">이 기기에만 남는 목록이에요. 식당 카드의 저장을 누르면 여기에 모여요.</p>${L.length?`<div class="gallery-wall"><div class="gallery">${L.map(galleryCard).join('')}</div></div>`:'<p class="muted">아직 저장한 식당이 없어요.</p>'}`}
function submit(){return `<h1>제보하기</h1><p class="lead">어느 주방에서 어떤 일을 하셨는지 알려 주세요. 출처를 확인한 뒤 반영해요. 지금은 저장되지 않아요.</p><div class="card">
 <input placeholder="가게 이름" disabled><input placeholder="셰프 이름" disabled><input placeholder="거쳐 간 주방과 직책 (예: 밍글스 수셰프 2019–2022)" disabled><input placeholder="확인할 수 있는 링크" disabled><textarea rows="3" placeholder="남길 말" disabled></textarea><button class="btn p" disabled>보내기</button></div>`}
function route(){const dl=$('#panel');if(dl&&dl.open)dl.close();if(!route.keep){SQ='';KQ=''}const h=location.hash||'#/';
 const alias=route_aliases[h.slice(1).replace(/\/?$/,'/')];if(alias){location.replace('#'+alias.slice(0,-1));return}if(h==='#/gap'&&!SHOW_VERDICTS){location.replace('#/');return}if((h==='#/submit'&&!SHOW_SUBMIT)){location.replace('#/');return}if(h==='#lineage'||h==='#news')return;let m;
 document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.getAttribute('href')===h||(h.startsWith('#/k/')&&a.getAttribute('href')==='#/')));
 const app=$('#app');if(m=h.match(/^#\/k\/(.+)/)){app.innerHTML=home(m[1]);bindTree()}else if(h==='#/dir'){app.innerHTML=dir();['#fk','#fc','#fa','#ft','#fv'].forEach(s=>$(s)&&($(s).onchange=renderList));bindKitchenFilters();renderList()}
 else if(h==='#/rising')app.innerHTML=risingPage();else if(h==='#/gap'){app.innerHTML=gapPage();document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.getAttribute('href')==='#/rising'))}else if(m=h.match(/^#\/r\/(.+)/)){app.innerHTML=rpage(m[1]);bindSave(app)}else if(h==='#/saved'){app.innerHTML=savedPage();bindSave(app)}else if(h==='#/submit')app.innerHTML=submit();else{app.innerHTML=home();bindTree()}if(!route.keep)scrollTo(0,0)}
if(!SHOW_VERDICTS)document.querySelectorAll('[data-verdict]').forEach(e=>e.remove());
addEventListener('hashchange',route);route();
