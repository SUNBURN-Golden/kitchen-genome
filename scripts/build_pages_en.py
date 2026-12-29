"""English static pages under web/en/ from data/seed.json (run after enrich_en.py data exists).
Public facts only: never verdicts (과대평가/저평가), gap scores, newsletter, or outreach internals."""
import os, re, json, shutil, sys
from html import escape as e
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from en_terms import AREA, CITY, CUISINE, ROLE, michelin, VSTAT
from origin_kitchens import branch_ratings, kitchen_info, site_seed
from lineage_evidence import alias_pages, career_html, evidence_html, is_alum, kitchen_badge, kitchen_crews, people_jsonld, latest
CHK='<span class="tag">Checking</span>'
def chk(r,f): return (' '+CHK) if f in (r.get('career_checking') or []) else ''
def lineage(r):
    return evidence_html(r, 'Lineage evidence', {'lineage':'Origin kitchen', 'affiliation':'Opening or affiliation', 'location':'Location'}, 'Source', True)
BASE='https://kitchengenome.soulbound.co.kr'
here=os.path.dirname(os.path.abspath(__file__)); root=os.path.join(here,'..'); web=os.path.join(root,'web')
d=site_seed(json.load(open(os.path.join(root,'data','seed.json'),encoding='utf-8')))
K={k['id']:k for k in d['kitchens']}; R=d['restaurants']
RESTAURANTS={r['id']:r for r in R}
BY_VENUE={k['restaurant_id']:k for k in K.values() if k.get('restaurant_id')}
for restaurant in R:
    restaurant['name_en'] = restaurant.get('name_en') or restaurant['name']
kn=lambda k:k.get('name_en') or k.get('en') or k['name']
def kof(r): return K.get(r.get('kitchen'))
def area(r):
    city=(r.get('city') or '').strip()
    return AREA.get(r.get('area')) or (CITY.get(city,city) if city not in ('미확인','미기재') else None)
def cuisine(r): return CUISINE.get(r.get('cuisine'))
def role(r): return ROLE.get(r.get('role'))
def opened(r):
    m=re.match(r'\d{4}(-\d{2})?(-\d{2})?',str(r.get('opened') or '')); return m and m.group(0)
LOGO='<svg class="mark" viewBox="0 0 24 32" width="18" height="24" aria-hidden="true"><path d="M6 2C6 10 18 10 18 16S6 22 6 30" /><path d="M18 2C18 10 6 10 6 16S18 22 18 30" /><path class="r" d="M8 6H16M8 26H16" /></svg>'
def page(kopath,title,desc,body,ld):
    en=BASE+'/en'+kopath; ko=BASE+kopath
    return f'''<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark light">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{en}">
<link rel="alternate" hreflang="ko" href="{ko}"><link rel="alternate" hreflang="en" href="{en}"><link rel="alternate" hreflang="x-default" href="{ko}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{en}"><meta property="og:type" content="website"><meta property="og:site_name" content="Kitchen Genome"><meta property="og:locale" content="en_US"><meta property="og:locale:alternate" content="ko_KR">
<meta name="theme-color" content="#1e2428">
<script>try{{document.documentElement.dataset.theme=localStorage.getItem("kg-theme")==="light"?"light":"dark"}}catch(e){{document.documentElement.dataset.theme="dark"}}</script>
<link rel="alternate" type="application/rss+xml" title="Kitchen Genome" href="/en/rss.xml"><link rel="stylesheet" href="/style.css">
<script type="application/ld+json">{json.dumps(ld,ensure_ascii=False).replace("</","<\\/")}</script></head><body>
<header class="top"><div class="wrap bar"><a class="logo" href="/en/" aria-label="Kitchen Genome home"><span class="dot"></span><span class="wm">Kitchen Genome<small>SEOUL CHEF LINEAGE</small></span></a>
<nav id="nav" aria-label="Main"><a href="/en/">Home</a><a href="/en/directory/">Directory</a><span class="seg"><a href="{kopath}" hreflang="ko" lang="ko">한국어</a><a class="on" href="/en{kopath}" hreflang="en">EN</a></span><button type="button" class="theme-btn" data-theme-toggle>Light</button></nav></div></header>
<main class="wrap">{body}</main>
<footer class="wrap foot">Kitchen Genome · Every link between a kitchen and a chef cites a public source and a check date.</footer><script src="/auth.js"></script></body></html>
'''
def link(u,t): return f'<a href="{e(u)}" rel="nofollow noopener" target="_blank">{e(t)}</a>'
def srcs(r):
    L=[]
    for lab,k in (('Lineage source','lineage_src'),('MICHELIN Guide','michelin_src'),('Official source','official_source_url'),('Blue Ribbon','bluer_official_url'),('Price source','price_src'),('Closure source','closed_src'),('Official channel','url')):
        if r.get(k) and r[k] not in [u for _,u in L]: L.append((lab,r[k]))
    for i,u in enumerate(r.get('press') or []):
        if u not in [x for _,x in L]: L.append((f'Press {i+1}',u))
    return L
def vstat(r): return VSTAT.get(r.get('verification_status'),'Based on public sources (not yet confirmed by the restaurant)')
def rtitle(r):
    k=kof(r); c=r.get('chef_en')
    t=r['name_en']+(f" by Chef {c}" if c else '')+(f" — {kn(k)} Alumni Restaurant" if k else '')
    return t+(f", {AREA.get(r.get('area'),'').split(',')[0]}" if AREA.get(r.get('area')) else '')+' | Kitchen Genome'
def rdesc(r):
    k=kof(r); c=r.get('chef_en'); a=area(r); cu=cuisine(r)
    s=f"{r['name_en']}"+(f" is a {cu} restaurant" if cu else ' is a restaurant')+(f" in {a}" if a else '')+'.'
    if c and k: s+=f" Chef {c} trained at {kn(k)}"+(f" ({role(r)})" if role(r) else '')+'.'
    elif k: s+=f" Its chef came from {kn(k)}."
    if opened(r): s+=f" Opened {opened(r)}."
    if r.get('closed_at'): s+=f" Closed {r['closed_at']}."
    return s+' Sources and verification status included.'
def rpage(r):
    kp=f"/r/{r['id']}/"; k=kof(r); c=r.get('chef_en')
    LBL={'romanized':' <small class="muted">(romanized)</small>','transliterated':' <small class="muted">(transliterated)</small>'}
    nm_note=LBL.get(r.get('name_en_type'),'')
    rows=[('Chef',e(c)+LBL.get(r.get('chef_en_type'),'') if c else 'Not confirmed'),
          ('Trained at',(f'<a href="/en/k/{k["id"]}/">{e(kn(k))}</a>' if k else 'Not confirmed')+chk(r,'kitchen')),('Role there',e(role(r) or 'Not stated in sources')+chk(r,'role')),
          ('Location',e(area(r) or 'Not confirmed')),('Cuisine',e(cuisine(r) or 'Not confirmed')),('Opened',e(opened(r) or 'Not confirmed'))]
    if venue := BY_VENUE.get(r['id']):
        rows.append(('Kitchen profile', f'<a href="/en/k/{venue["id"]}/">{e(kn(venue))}</a>'))
    if r.get('closed_at'): rows.append(('Closed',e(r['closed_at'])))
    if michelin(r.get('michelin')): rows.append(('MICHELIN',e(michelin(r['michelin']))))
    rows+=[('Korean name',f'<span lang="ko">{e(r["name"])}</span>'),('Verification',e(vstat(r))),('Data checked',e(latest(r,fallback=d['generated'])))]
    sib=[x for x in R if k and is_alum(x, k['id']) and x['id']!=r['id']]
    sibs=('<section class="card"><h2>Other '+e(kn(k))+' alumni</h2><ul>'+''.join(f'<li><a href="/en/r/{x["id"]}/">{e(x["name_en"])}</a>'+(f' · Chef {e(x["chef_en"])}' if x.get('chef_en') else '')+'</li>' for x in sib)+'</ul></section>') if sib else ''
    body=f'''<article class="card"><p class="muted">{('<a href="/en/k/'+k['id']+'/">'+e(kn(k))+' lineage</a> · ') if k else ''}Restaurant</p>
<h1>{e(r['name_en'])}{nm_note}{(' <span class="tag v">Source verified</span>' if r.get('lineage_status')=='verified' else ' '+CHK) if r.get('lineage_evidence') else ''}{' <span class="tag">Closed</span>' if r.get('closed_at') else ''}</h1>
<p class="lead">{e(rdesc(r))}</p>
<dl>{''.join(f'<dt>{a}</dt><dd>{b}</dd>' for a,b in rows)}</dl>
{('<h2>Chef employment history</h2><ul>'+''.join(f'<li>{e(c["date"])} · {e(c["text_en"])} ({link(c["src"],"source" if True else "")})</li>' for c in r.get('chef_career',[]))+'</ul>') if r.get('chef_career') else ''}{('<h2>Mentorship</h2><ul>'+''.join(f'<li>{e(c.get("text_en",""))} ({link(c["src"],"source")})</li>' for c in r.get('chef_mentorship',[]))+'</ul>') if r.get('chef_mentorship') else ''}{lineage(r)}{career_html(r,K,True,role_labels=ROLE)}{aisec(r)}<h2>Sources</h2><ul>{''.join(f'<li>{link(u,lab)}</li>' for lab,u in srcs(r)) or '<li>Collecting public sources</li>'}</ul>
<p class="cta"><a class="btn p" href="/en/#/r/{e(r['id'])}">Open in the lineage map</a>{f' <a class="btn g" href="/en/k/{k["id"]}/">All {e(kn(k))} alumni</a>' if k else ''}</p></article>{sibs}'''
    rest={'@type':'Restaurant','@id':BASE+'/en'+kp+'#restaurant','name':r['name_en'],'alternateName':r['name'],'url':BASE+'/en'+kp,'inLanguage':'en'}
    if cuisine(r): rest['servesCuisine']=cuisine(r)
    promoted = r['id'] in d.get('ai_promotion', {}).get('holders', {})
    country = r.get('country') or ('KR' if not promoted and r.get('city') in ('서울','울산') else None)
    if area(r) or country:
        rest['address'] = {'@type':'PostalAddress'}
        if area(r): rest['address']['addressLocality'] = area(r)
        if country: rest['address']['addressCountry'] = country
    if r.get('url'): rest['sameAs']=[r['url']]
    g=[rest]
    structured = people_jsonld(r, K, BASE+'/en',rest['@id'],True)
    if structured is not None:
        g.extend(structured)
    elif c:
        p={'@type':'Person','name':c,'jobTitle':'Chef'}
        if not {'chef', 'kitchen'}.intersection(r.get('career_checking') or []): p['worksFor']={'@id':rest['@id']}
        if not bad_chef(r): p['alternateName']=re.sub(r'\s*\(.*?\)','',r.get('chef') or c).strip()
        if k and (r.get('lineage_status')=='verified' or r.get('publication') and r.get('career_checking')) and 'kitchen' not in (r.get('career_checking') or []): p['alumniOf']={'@type':'Organization','name':kn(k),'url':f'{BASE}/en/k/{k["id"]}/'}
        g.append(p)
    return '/en'+kp,page(kp,rtitle(r),rdesc(r),body,{'@context':'https://schema.org','@graph':g})
def bad_chef(r): return bool(re.search('미기재|출신|팀',r.get('chef') or ''))
def kpage(k):
    kp=f"/k/{k['id']}/"; al=[r for r in R if is_alum(r, k['id'])]
    if al:
        title=f"{kn(k)} Alumni Restaurants — {len(al)} Places by {kn(k)}-Trained Chefs | Kitchen Genome"
        desc=f"Where did chefs from {kn(k)} go? {len(al)} restaurants opened or led by {kn(k)} alumni, with sources."
    else:
        title=f"{kn(k)}: Alumni Chef Lineage | Kitchen Genome"
        desc=f"{kn(k)} origin kitchen page. No restaurants opened or led by {kn(k)} alumni are recorded yet."
    mi=k.get('michelin_en') or michelin(k.get('michelin'))
    if k.get('branches'):
        desc += " Seoul holds 2 MICHELIN Stars and New York holds 3 (2026)."
    elif mi:
        desc+=f" {kn(k)}: {mi}."
    lis=''.join(f'<li><a href="/en/r/{r["id"]}/">{e(r["name_en"])}</a>{" <span class=tag>Closed</span>" if r.get("closed_at") else ""}'+(f' · {e(crew)}' if (crew:=kitchen_crews(r,k["id"],True)) else '')+(f' · {e(area(r))}' if area(r) else '')+kitchen_badge(r, k['id'], True)+'</li>' for r in al)
    rating=branch_ratings(k, True) if k.get('branches') else f"""<dt>MICHELIN</dt><dd>{e(mi or 'Not confirmed')}{(' · '+link(k['michelin_src'].replace('/kr/ko/','/kr/en/'),'source')) if k.get('michelin_src') else ''}</dd>"""
    body=f'''<article class="card"><p class="muted">Origin kitchen</p><h1>{e(kn(k))} <small class="muted" lang="ko">{e(k['name'])}</small></h1>
<p class="lead">{e(desc)}</p>{kitchen_info(k, K, RESTAURANTS, True)}<dl>{rating}<dt>Data checked</dt><dd>{e(latest(k,*al,fallback=d['generated']))}</dd></dl>
<h2>Restaurants by {e(kn(k))} alumni</h2><ul>{lis or '<li>No records yet</li>'}</ul>{career_html(k,K,True,role_labels=ROLE)}{aisec(k)}
<p class="cta"><a class="btn p" href="/en/#/k/{e(k['id'])}">See this lineage on the map</a> <a class="btn g" href="/en/directory/">Full directory</a></p></article>'''
    ld={'@context':'https://schema.org','@type':'Restaurant','@id':BASE+'/en'+kp+'#kitchen','name':kn(k),'alternateName':k['name'],'url':BASE+'/en'+kp,
        'subjectOf':{'@type':'ItemList','name':f'{kn(k)} alumni restaurants','numberOfItems':len(al),'itemListElement':[{'@type':'ListItem','position':i+1,'url':f'{BASE}/en/r/{r["id"]}/','name':r['name_en']} for i,r in enumerate(al)]}}
    return '/en'+kp,page(kp,title,desc,body,ld)
AI_LABEL_EN={'career': 'Career', 'employment_claim': 'Employment', 'opening': 'Opening', 'closure': 'Closure', 'relocation': 'Relocation', 'rename': 'Rename', 'menu': 'Menu', 'collab': 'Collaboration', 'mentorship_claim': 'Mentorship'}
def aisec(x):
    """Findings published by the DeepSeek review stage: verbatim (Korean) source quote + source link, always badged."""
    items=x.get('ai_reviewed') or []
    if not items: return ''
    return ('<h2>AI-reviewed updates</h2><ul class="ai-reviewed">'+''.join(f'<li><span class="tag ai">AI-reviewed</span> {e(AI_LABEL_EN.get(i["label"],i["label"]))} · “{e(i["quote"])}”'+(f' · {e(i["date"])}' if i.get('date') else '')+f' ({link(i["src"],"source")})</li>' for i in items)
            +'</ul><p class="muted">Published automatically after an AI review of the original quote; not yet checked by a person. Quotes are shown in the original Korean.</p>')
def alumni_label(k, *, home=False):
    count=sum(is_alum(r, k['id']) for r in R)
    if home:
        return f"{count} alumni restaurants" if count else "no alumni restaurants recorded yet"
    return str(count) if count else "No records yet"
def dirpage():
    other = [r for r in R if not r['origins']]
    kp='/directory/'; desc=f"We’ve recorded origin kitchens for {len(R)-len(other)} of the {len(R)} restaurants in this directory."
    sec=''.join(f'<section class="card"><h2><a href="/en/k/{k["id"]}/">{e(kn(k))}</a> <small class="muted">{alumni_label(k)}</small></h2><ul>'+''.join(f'<li><a href="/en/r/{r["id"]}/">{e(r["name_en"])}</a>'+(f' · {e(crew)}' if (crew:=kitchen_crews(r,k["id"],True)) else '')+kitchen_badge(r, k['id'], True)+'</li>' for r in R if is_alum(r, k['id']))+'</ul></section>' for k in d['kitchens'])
    if other:
        sec += '<section class="card"><h2>Origin kitchen not yet recorded</h2><ul>' + ''.join(
            f'<li><a href="/en/r/{r["id"]}/">{e(r["name_en"])}</a></li>' for r in other) + '</ul></section>'
    body=f'<h1>Directory</h1><p class="lead">{e(desc)}</p>{sec}'
    return '/en'+kp,page(kp,'Restaurant Directory and Chef Lineage | Kitchen Genome',desc,body,{'@context':'https://schema.org','@type':'CollectionPage','name':'Kitchen Genome directory','url':BASE+'/en'+kp,'inLanguage':'en'})
def home():
    desc=f"Explore {len(R)} restaurants and trace chefs’ paths from {len(K)} kitchens including Mingles, Jungsik and Mosu, with sources for recorded connections."
    ks=''.join(f'<li><a href="/en/k/{k["id"]}/">{e(kn(k))}</a> · {alumni_label(k, home=True)}</li>' for k in d['kitchens'])
    html=f'''<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>Kitchen Genome — Seoul Chef Lineage: Where Top Kitchens’ Alumni Cook Now</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{BASE}/en/">
<link rel="alternate" hreflang="ko" href="{BASE}/">
<link rel="alternate" hreflang="en" href="{BASE}/en/">
<link rel="alternate" hreflang="x-default" href="{BASE}/">
<meta property="og:title" content="Kitchen Genome — Seoul Chef Lineage: Where Top Kitchens’ Alumni Cook Now">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{BASE}/en/">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Kitchen Genome">
<meta property="og:locale" content="en_US">
<meta property="og:locale:alternate" content="ko_KR">
<meta name="theme-color" content="#1e2428">
<script>try{{document.documentElement.dataset.theme=localStorage.getItem("kg-theme")==="light"?"light":"dark"}}catch(e){{document.documentElement.dataset.theme="dark"}}</script>
<link rel="alternate" type="application/rss+xml" title="Kitchen Genome" href="/en/rss.xml">
<link rel="stylesheet" href="/style.css">
<script type="application/ld+json">{json.dumps({'@context':'https://schema.org','@type':'WebSite','name':'Kitchen Genome','alternateName':'키친 게놈','url':BASE+'/en/','inLanguage':'en','description':desc},ensure_ascii=False).replace("</","<\\/")}</script>
</head>
<body class="map-body">
<div id="kg-map" class="kg-app" data-lang="en">
  <div class="map-col">
    <svg id="kg-dust" aria-hidden="true"></svg>
    <div class="map-stage" id="stage">
      <div class="map-world" id="world">
        <svg id="tracks" aria-hidden="true"></svg>
        <div id="nodes"></div>
      </div>
    </div>
    <header class="hud">
      <div class="hud-row">
        <a class="brand" href="/en/" aria-label="Kitchen Genome home"><i></i><span>Kitchen Genome</span></a>
        <div class="search">
          <input id="q" type="search" placeholder="Search chefs or restaurants" autocomplete="off" aria-label="Search chefs or restaurants">
          <div class="suggest" id="suggest" hidden></div>
        </div>
        <nav class="hud-actions" id="nav" aria-label="Main">
          <span class="seg" role="group" aria-label="Language">
            <a href="/" hreflang="ko" lang="ko">한국어</a>
            <a class="on" href="/en/" hreflang="en">EN</a>
          </span>
          <a href="/en/directory/">Directory</a>
          <button type="button" id="saved-btn" aria-controls="saved-drawer" aria-expanded="false">Saved</button>
          <button type="button" class="theme-btn" id="theme-btn">Light</button>
        </nav>
      </div>
      <div class="chips" id="chips" role="toolbar" aria-label="Origin kitchen filters"></div>
    </header>
    <div class="legend" id="legend"></div>
    <div class="zoom">
      <button type="button" id="zin" aria-label="Zoom in">+</button>
      <button type="button" id="zout" aria-label="Zoom out">−</button>
      <button type="button" id="zreset" aria-label="Reset map"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="10" cy="10" r="6"/><path d="M10 1v5m0 8v5M1 10h5m8 0h5"/></svg></button>
    </div>
    <div class="saved-drawer" id="saved-drawer" hidden></div>
    <button type="button" class="sheet-bar" id="sheet-bar"><span id="sheet-sum">VINHO · Mingles lineage</span><span>Open</span></button>
    <div class="sheet" id="sheet"><div class="grab"></div><div id="sheet-body"></div></div>
  </div>
  <div class="rule" aria-hidden="true" style="background:var(--line)"></div>
  <aside class="inspector" id="inspector" aria-live="polite"></aside>
</div>
<nav class="visually-hidden" aria-label="Kitchen index"><a href="/en/directory/">Directory</a><a href="/en/">Lineage map</a></nav>
<ul class="visually-hidden">{ks}</ul>
<script src="/data.js"></script>
<script src="/app.js"></script>
<script src="/auth.js"></script>
</body>
</html>
'''
    return '/en/', html
shutil.rmtree(os.path.join(web,'en'),ignore_errors=True)
os.makedirs(os.path.join(web,'en','login'),exist_ok=True); shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)),'templates','en_login.html'),os.path.join(web,'en','login','index.html'))
out=[home()]+[rpage(r) for r in R]+[kpage(k) for k in d['kitchens']]+[dirpage()]
out.extend(alias_pages(d, BASE, True))
for path,html in out:
    p=os.path.join(web,path.strip('/'),'index.html'); os.makedirs(os.path.dirname(p),exist_ok=True); open(p,'w',encoding='utf-8').write(html)
print('en pages:',len(out))
