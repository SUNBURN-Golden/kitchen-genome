"""Generate static SEO pages from data/seed.json into web/r/<id>/, web/k/<id>/, web/directory/.
Public facts only: never verdicts (과대평가/저평가), gap scores, newsletter, or outreach internals."""
import os, re, json, shutil
from html import escape as e
if __package__:
    from .origin_kitchens import branch_ratings, kitchen_info, site_seed
    from .lineage_evidence import alias_pages, career_html, evidence_html, is_alum, kitchen_badge, kitchen_crews, people_jsonld, latest
else:
    from origin_kitchens import branch_ratings, kitchen_info, site_seed
    from lineage_evidence import alias_pages, career_html, evidence_html, is_alum, kitchen_badge, kitchen_crews, people_jsonld, latest
BASE='https://kitchengenome.soulbound.co.kr'
here=os.path.dirname(os.path.abspath(__file__)); root=os.path.join(here,'..'); web=os.path.join(root,'web')
with open(os.path.join(root,'data','seed.json'),encoding='utf-8') as seed:
    d=site_seed(json.load(seed))
K={k['id']:k for k in d['kitchens']}; R=d['restaurants']
RESTAURANTS={r['id']:r for r in R}
BY_VENUE={k['restaurant_id']:k for k in K.values() if k.get('restaurant_id')}
bad=lambda v:v is None or not str(v).strip() or bool(re.search('미확인|미기재',str(v)))
VS={'confirmed':'식당 확인 완료','contacted':'식당에 확인 요청함 (답변 대기)'}
CHK='<span class="tag">확인 중</span>'
def chk(r,f): return (' '+CHK) if f in (r.get('career_checking') or []) else ''
def lineage(r):
    return evidence_html(r, '계보 근거', {'lineage':'출신 주방', 'affiliation':'개업·재직', 'location':'지역'}, '출처')
def vstat(r): return VS.get(r.get('verification_status'),'공개 자료 기준 (식당 확인 전)')
def kname(r): k=K.get(r.get('kitchen')); return k['name'] if k else None
def chef(r): return None if bad(r.get('chef')) else r['chef']
def role(r): v=r.get('role'); return None if bad(v) or v=='출신' else v
LOGO='<svg class="mark" viewBox="0 0 24 32" width="18" height="24" aria-hidden="true"><path d="M6 2C6 10 18 10 18 16S6 22 6 30" /><path d="M18 2C18 10 6 10 6 16S18 22 18 30" /><path class="r" d="M8 6H16M8 26H16" /></svg>'
def page(path,title,desc,body,ld,*,has_english=True,og_image=None):
    url=BASE+path
    alternates = ''
    language = '<a href="/en/" lang="en">EN</a>'
    if has_english:
        alternates = (f'<link rel="alternate" hreflang="ko" href="{url}">'
                      f'<link rel="alternate" hreflang="en" href="{BASE}/en{path}">'
                      f'<link rel="alternate" hreflang="x-default" href="{url}">')
        language = f'<span class="seg"><a class="on" href="{path}" hreflang="ko">한국어</a><a href="/en{path}" hreflang="en" lang="en">EN</a></span>'
    image = f'<meta property="og:image" content="{e(BASE+og_image)}">' if og_image else ''
    guide = '<a href="/ccw3/">흑백요리사3</a>' if path != '/ccw3/' else ''
    return f'''<!doctype html><html lang="ko" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark light">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{url}">{alternates}
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{url}"><meta property="og:type" content="website"><meta property="og:site_name" content="키친 게놈"><meta property="og:locale" content="ko_KR">{image}
<meta name="theme-color" content="#1e2428">
<script>try{{document.documentElement.dataset.theme=localStorage.getItem("kg-theme")==="light"?"light":"dark"}}catch(e){{document.documentElement.dataset.theme="dark"}}</script>
<link rel="alternate" type="application/rss+xml" title="키친 게놈" href="/rss.xml"><link rel="stylesheet" href="/style.css">
<script type="application/ld+json">{json.dumps(ld,ensure_ascii=False).replace("</","<\\/")}</script></head><body>
<header class="top"><div class="wrap bar"><a class="logo" href="/" aria-label="키친 게놈 홈"><span class="dot"></span><span class="wm">키친 게놈<small>KITCHEN GENOME</small></span></a>
<nav id="nav" aria-label="주요 메뉴"><a href="/">셰프 DNA 계보도</a><a href="/directory/">식당 목록</a>{guide}{language}<button type="button" class="theme-btn" data-theme-toggle>라이트</button></nav></div></header>
<main class="wrap">{body}</main>
<footer class="wrap foot">키친 게놈 · 계보마다 출처와 확인일을 붙였어요.</footer><script src="/auth.js"></script></body></html>
'''
def link(u,t): return f'<a href="{e(u)}" rel="nofollow noopener" target="_blank">{e(t)}</a>'
def srcs(r):
    L=[]
    for lab,k in (('계보 출처','lineage_src'),('미쉐린 가이드','michelin_src'),('공식 출처','official_source_url'),('블루리본','bluer_official_url'),('가격 출처','price_src'),('폐업 출처','closed_src'),('공식 채널','url')):
        if r.get(k) and r[k] not in [u for _,u in L]: L.append((lab,r[k]))
    for i,u in enumerate(r.get('press') or []):
        if u not in [x for _,x in L]: L.append((f'보도 {i+1}',u))
    return L
def aisec(x):
    """Findings published by the DeepSeek review stage: verbatim source quote + source link, always badged."""
    items=x.get('ai_reviewed') or []
    if not items: return ''
    return ('<h2>AI 검토 소식</h2><ul class="ai-reviewed">'+''.join(f'<li><span class="tag ai">AI 검토</span> {e(i.get("label_ko") or i["label"])} · “{e(i["quote"])}”'+(f' · {e(i["date"])}' if i.get('date') else '')+f' ({link(i["src"],"출처")})</li>' for i in items)
            +'</ul><p class="muted">AI가 원문 인용을 검토해 자동으로 올린 정보예요. 아직 사람이 확인하지 않았어요.</p>')
def rtitle(r):
    c=chef(r); k=kname(r)
    return f"{r['name']}"+(f" {c} 셰프" if c else '')+(f" — {k} 출신" if k else '')+" | 키친 게놈"
def rdesc(r):
    c=chef(r); k=kname(r); bits=[f"{r['name']}"+(f"({', '.join(v for v in (r.get('area'),r.get('cuisine')) if not bad(v))})" if any(not bad(r.get(x)) for x in('area','cuisine')) else '')]
    if c: bits.append(f"{c} 셰프"+(f"는 {k}" if k else '')+(f" {role(r)}" if role(r) and k else '')+(' 출신' if k else ''))
    if not bad(r.get('opened')) and re.match(r'\d{4}',r['opened']): bits.append(f"{r['opened'][:7]} 오픈")
    if r.get('closed_at'): bits.append(f"{r['closed_at']} 폐업")
    return '. '.join(bits)+'. 출처와 확인 상태를 함께 정리했어요.'
def rpage(r):
    path=f"/r/{r['id']}/"; k=K.get(r.get('kitchen')); c=chef(r)
    rows=[('셰프',c or '미확인'),('출신 주방',(f'<a href="/k/{k["id"]}/">{e(k["name"])}</a>' if k else '미확인')+chk(r,'kitchen')),('직책·기간',e(role(r) or '미기재')+chk(r,'role')),
          ('지역',e(' · '.join(v for v in (r.get('city'),r.get('area')) if not bad(v)) or '미확인')),('요리',e(r.get('cuisine') or '미확인')),
          ('오픈',e(r.get('opened') or '미확인')),]
    if venue := BY_VENUE.get(r['id']):
        rows.append(('주방 소개', f'<a href="/k/{venue["id"]}/">{e(venue["name"])}</a>'))
    if r.get('closed_at'): rows.append(('폐업',e(r['closed_at'])))
    if not bad(r.get('michelin')): rows.append(('미쉐린',e(r['michelin'])))
    rows+= [('확인 상태',e(vstat(r))),('자료 확인일',e(latest(r,fallback=d['generated'])))]
    rows=[(a,e(b) if a=='셰프' else b) for a,b in rows]
    sib=[x for x in R if k and is_alum(x, k['id']) and x['id']!=r['id']]
    sibs=('<section class="card"><h2>같은 주방 출신</h2><ul>'+''.join(f'<li><a href="/r/{x["id"]}/">{e(x["name"])}</a> · {e(chef(x) or "셰프 미확인")}</li>' for x in sib)+'</ul></section>') if sib else ''
    body=f'''<article class="card"><p class="muted">{('<a href="/k/'+k['id']+'/">'+e(k['name'])+' 계보</a> · ') if k else ''}식당</p>
<h1>{e(r['name'])}{(' <span class="tag v">출처 확인</span>' if r.get('lineage_status')=='verified' else ' '+CHK) if r.get('lineage_evidence') else ''}{' <span class="tag">폐업</span>' if r.get('closed_at') else ''}</h1>
<p class="lead">{e(rdesc(r))}</p>
<dl>{''.join(f'<dt>{a}</dt><dd>{b}</dd>' for a,b in rows)}</dl>
{f'<p class="note muted">{e(r["note"])}{chk(r,"note")}</p>' if r.get('note') else ''}
{('<h2>셰프 근무 이력</h2><ul>'+''.join(f'<li>{e(c["date"])} · {e(c["text"])} ({link(c["src"],"source" if True else "")})</li>' for c in r.get('chef_career',[]))+'</ul>') if r.get('chef_career') else ''}{('<h2>사제 관계</h2><ul>'+''.join(f'<li>{e(c.get("text",""))} ({link(c["src"],"source")})</li>' for c in r.get('chef_mentorship',[]))+'</ul>') if r.get('chef_mentorship') else ''}{lineage(r)}{career_html(r,K)}{aisec(r)}<h2>출처</h2><ul>{''.join(f'<li>{link(u,lab)}</li>' for lab,u in srcs(r)) or '<li>공개 출처 수집 중</li>'}</ul>
<p class="cta"><a class="btn p" href="/#/r/{e(r['id'])}">계보 지도에서 보기</a>{f' <a class="btn g" href="/k/{k["id"]}/">{e(k["name"])} 출신 전체</a>' if k else ''}</p></article>
{sibs}'''
    rest={'@type':'Restaurant','@id':BASE+path+'#restaurant','name':r['name'],'url':BASE+path}
    if not bad(r.get('cuisine')): rest['servesCuisine']=r['cuisine']
    loc=[v for v in (r.get('area'),r.get('city')) if not bad(v)]
    if loc or r.get('country'):
        promoted = r['id'] in d.get('ai_promotion', {}).get('holders', {})
        country = r.get('country') or ('KR' if not promoted and r.get('city') == '서울' else None)
        rest['address']={'@type':'PostalAddress','addressCountry':country}
        if loc: rest['address']['addressLocality']=' '.join(loc)
    if rest.get('address') and rest['address']['addressCountry'] is None: del rest['address']['addressCountry']
    if r.get('url'): rest['sameAs']=[r['url']]
    g=[rest]
    structured = people_jsonld(r, K, BASE,rest['@id'])
    if structured is not None:
        g.extend(structured)
    elif c:
        p={'@type':'Person','name':c,'jobTitle':'셰프'}
        if not {'chef', 'kitchen'}.intersection(r.get('career_checking') or []):
            p['worksFor']={'@id':rest['@id']}
        if k and (r.get('lineage_status')=='verified' or r.get('publication') and r.get('career_checking')) and 'kitchen' not in (r.get('career_checking') or []): p['alumniOf']={'@type':'Organization','name':k['name'],'url':f'{BASE}/k/{k["id"]}/'}
        g.append(p)
    return path,page(path,rtitle(r),rdesc(r),body,{'@context':'https://schema.org','@graph':g})
def kpage(k):
    path=f"/k/{k['id']}/"; al=[r for r in R if is_alum(r, k['id'])]
    if al:
        title=f"{k['name']} 출신 셰프와 식당 {len(al)}곳 | 키친 게놈"
        desc=f"{k['name']}({k.get('en','')}) 주방을 거친 셰프들이 열거나 이끄는 식당 {len(al)}곳을 출처와 함께 정리했어요."
    else:
        title=f"{k['name']} 출신 셰프 계보 | 키친 게놈"
        desc=f"{k['name']}({k.get('en','')}) 출신 주방을 소개해요. 출신 셰프가 열거나 이끄는 식당은 아직 수집된 기록이 없어요."
    if k.get('branches'):
        desc += " 2026 미쉐린 가이드 기준 서울점은 2스타, 뉴욕점은 3스타예요."
    elif not bad(k.get('michelin')):
        desc+=f" {k['michelin']}."
    lis=''.join(f'<li><a href="/r/{r["id"]}/">{e(r["name"])}</a>{" <span class=tag>폐업</span>" if r.get("closed_at") else ""} · {e(kitchen_crews(r,k["id"]) or "셰프 미확인")}{kitchen_badge(r, k["id"])} · {e(" ".join(v for v in (r.get("area"),r.get("cuisine")) if not bad(v)))}</li>' for r in al)
    rating=branch_ratings(k) if k.get('branches') else f"""<dt>미쉐린</dt><dd>{e(k.get('michelin') or '미확인')}{(' · '+link(k['michelin_src'],'출처')) if k.get('michelin_src') else ''}</dd>"""
    body=f'''<article class="card"><p class="muted">출신 주방</p><h1>{e(k['name'])} <small class="muted">{e(k.get('en',''))}</small></h1>
<p class="lead">{e(desc)}</p>{kitchen_info(k, K, RESTAURANTS)}<dl>{rating}<dt>자료 확인일</dt><dd>{e(latest(k,*al,fallback=d['generated']))}</dd></dl>
<h2>출신 셰프가 열거나 이끄는 식당</h2><ul>{lis or '<li>아직 수집된 기록이 없어요</li>'}</ul>{career_html(k,K)}{aisec(k)}
<p class="cta"><a class="btn p" href="/#/k/{e(k['id'])}">셰프 DNA 계보도 보기</a> <a class="btn g" href="/directory/">전체 식당 목록</a></p></article>'''
    ld={'@context':'https://schema.org','@type':'Restaurant','@id':BASE+path+'#kitchen','name':k['name'],'alternateName':k.get('en'),'url':BASE+path,
        'subjectOf':{'@type':'ItemList','numberOfItems':len(al),'itemListElement':[{'@type':'ListItem','position':i+1,'url':f'{BASE}/r/{r["id"]}/','name':r['name']} for i,r in enumerate(al)]}}
    return path,page(path,title,desc,body,ld)
def alumni_label(k):
    count=sum(is_alum(r, k['id']) for r in R)
    return f"{count}곳" if count else "기록 없음"
def dirpage():
    other=[r for r in R if not r['origins']]
    path='/directory/'; desc=f"식당 {len(R)}곳 중 {len(R)-len(other)}곳의 출신 주방을 기록했어요."
    sec=''.join(f'<section class="card"><h2><a href="/k/{k["id"]}/">{e(k["name"])}</a> <small class="muted">{alumni_label(k)}</small></h2><ul>'+''.join(f'<li><a href="/r/{r["id"]}/">{e(r["name"])}</a> · {e(kitchen_crews(r,k["id"]) or "셰프 미확인")}'+kitchen_badge(r, k['id'])+'</li>' for r in R if is_alum(r, k['id']))+'</ul></section>' for k in d['kitchens'])
    if other: sec+='<section class="card"><h2>출신 주방 미확인</h2><ul>'+''.join(f'<li><a href="/r/{r["id"]}/">{e(r["name"])}</a></li>' for r in other)+'</ul></section>'
    body=f'<h1>식당 목록</h1><p class="lead">{e(desc)}</p>{sec}<p class="cta"><a class="btn p" href="/#/dir">식당 목록 (필터)</a></p>'
    ld={'@context':'https://schema.org','@type':'CollectionPage','name':'키친 게놈 식당 목록','url':BASE+path}
    return path,page(path,'셰프 계보 식당 목록 | 키친 게놈',desc,body,ld)

def build():
    for sub in ('r','k','directory'):
        shutil.rmtree(os.path.join(web,sub),ignore_errors=True)
    out=[rpage(r) for r in R]+[kpage(k) for k in d['kitchens']]+[dirpage()]
    out.extend(alias_pages(d, BASE))
    for path,html in out:
        p=os.path.join(web,path.strip('/'),'index.html')
        os.makedirs(os.path.dirname(p),exist_ok=True)
        with open(p,'w',encoding='utf-8') as file:
            file.write(html)
    print('pages:',len(out))

if __name__ == '__main__':
    build()
