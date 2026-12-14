"""Latest real data date for public pages (자료 확인일 / Data checked / sitemap lastmod).
The seed's generated date is only a fallback for pages with no data date at all;
never stamp pages with the build date."""
import re, datetime

KST=datetime.timezone(datetime.timedelta(hours=9))

def ymd(s):
    m=re.match(r'(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?',str(s or ''))
    return m and datetime.date(int(m[1]),int(m[2] or 1),int(m[3] or 1))

def kst_date(s):
    """ISO timestamps are UTC and convert to the KST calendar date; plain dates pass through."""
    s=str(s or '')
    if 'T' not in s: return ymd(s)
    try: dt=datetime.datetime.fromisoformat(s.replace('Z','+00:00'))
    except ValueError: return ymd(s)
    if dt.tzinfo is None: dt=dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(KST).date()

def row_dates(row):
    for f in ('checked','contacted_at','confirmed_at','closed_at','crawl_checked'):
        d=kst_date(row.get(f))
        if d: yield d
    for i in row.get('ai_reviewed') or []:
        for f in ('reviewed_at','date'):
            d=kst_date(i.get(f))
            if d: yield d
    edges=(*row.get('origins',()),*row.get('career_affiliations',()))
    for e in (*row.get('lineage_evidence',()),*(x for edge in edges for x in edge.get('evidence',()))):
        d=kst_date(e.get('date'))
        if d: yield d

def latest(*rows,fallback=None):
    ds=[d for row in rows for d in row_dates(row)]
    return max(ds).isoformat() if ds else fallback
