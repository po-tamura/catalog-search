from delivery import employee, verify_pair
import json, os, pathlib, urllib.request, time, re, html
ROOT=pathlib.Path(__file__).resolve().parents[1]
PATH=ROOT/'dev/catalogs.js'
def key(s): return s.replace('\\_', '_')
def load_old():
    return json.loads(PATH.read_text(encoding='utf-8').strip().removeprefix('window.CATALOGS=').removesuffix(';'))
def plain(p,n,k): return ''.join(t['plain_text'] for t in p[n][k])
def select(p,n):
    v=p[n]['select']
    return v['name'] if v else None
def safe(s):
    if not s or len(s)>500 or re.search(r'[<>&"\x00-\x1f]',s): raise RuntimeError('Unsafe public text')
    return s
def safe_company(s):
    # Company names may legitimately contain ampersands; reject markup and controls.
    if not s or len(s)>500 or re.search(r'[<>"\x00-\x1f]',s): raise RuntimeError('Unsafe company search text')
    return s
def company_search(p, companies, display_maker=None, include_groups=False):
    if display_maker is None:
        display_maker=plain(p,'メーカー','rich_text') if 'メーカー' in p else ''
    result={'aliases':[], 'brands':[], 'publishers':[], 'makerReading':''}
    if include_groups: result['companyGroups']=[]
    def add(key, values):
        for value in values:
            value=value.strip()
            if value and value not in result[key]: result[key].append(safe_company(value))
    for field in ('製造元マスター','発行元・取扱元マスター'):
        rel=p.get(field)
        if rel is None or rel.get('has_more'): raise RuntimeError('Incomplete company relation')
        for item in rel['relation']:
            c=companies.get(item['id'])
            if c is None: raise RuntimeError('Missing linked company')
            if select(c,'名称確認状況')!='確認済み': continue
            name=plain(c,'検索表示名','rich_text')
            legal=plain(c,'会社名','title')
            reading=plain(c,'読み仮名','rich_text')
            aliases=[legal]+re.split(r'[;；]',plain(c,'別名・表記ゆれ','rich_text'))
            brands=re.split(r'[;；]',plain(c,'ブランド名','rich_text'))
            add('aliases',[name,legal,reading]+aliases[1:])
            add('brands',brands)
            if field=='発行元・取扱元マスター': add('publishers',[name or legal])
            if include_groups and (name or legal):
                group={'id':item['id'],'name':safe_company(name or legal),'reading':safe_company(reading) if reading else '', 'role':'manufacturer' if field=='製造元マスター' else 'publisher'}
                # Keep role provenance for keyword matches without guessing from flat aliases.
                for field_name,values in [('aliases',aliases),('brands',brands)]:
                    terms=list(dict.fromkeys(safe_company(v.strip()) for v in values
                                             if v.strip() and v.strip() not in (group['name'],group['reading'])))
                    if terms: group[field_name]=terms
                if group not in result['companyGroups']: result['companyGroups'].append(group)
            if reading and name and name==display_maker: result['makerReading']=safe_company(reading)
    add('brands',re.split(r'[;；]',plain(p,'資料記載ブランド','rich_text')))
    return result
def confirmed_readings(companies):
    # Unlinked records can use a confirmed, unambiguous exact display name.
    # Never infer a pronunciation from an alias, brand or corporate suffix.
    matches = {}
    for company in companies.values():
        if select(company, "名称確認状況") != "確認済み":
            continue
        name = plain(company, "検索表示名", "rich_text").strip()
        if name:
            reading = plain(company, "読み仮名", "rich_text").strip()
            matches[name] = None if name in matches else reading
    return {k: v for k, v in matches.items() if v}


def excluded(p):
    return select(p,'整理区分') in ('削除候補','アーカイブ') or p.get('_archived') is True


def page_properties(page):
    p = page['properties']
    if page.get('archived') or page.get('in_trash'):
        return dict(p, _archived=True)
    return p

def build(old,pages,legacy,retired=None,companies=None,verified_titles=None, preview_titles=False):
    readings = confirmed_readings(companies or {})
    verified_titles=verified_titles or {}
    retired=dict(retired or {})
    previous={key(r['id']):r for r in old}
    if len(previous)!=len(old) or len(legacy)!=615: raise RuntimeError('Invalid baseline')
    rows={}
    created={}
    for page in pages:
        p=page_properties(page)
        ident=key(plain(p,'DriveファイルID','rich_text'))
        if not ident:
            if select(p,'公開可否')=='公開可': raise RuntimeError('Missing approved ID')
            continue
        if ident in rows: raise RuntimeError('Duplicate ID')
        rows[ident]=p
        stamp=page.get('created_time','')
        if isinstance(stamp,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z',stamp):
            created[ident]=stamp
    if not (set(previous)|legacy|set(retired)).issubset(rows): raise RuntimeError('Missing known rows; no write')
    new=[]
    for ident in list(previous)+sorted(set(rows)-set(previous)):
        p=rows[ident]
        approval=select(p,'公開可否')
        if approval not in (None,'公開可','承認待ち','公開対象外'): raise RuntimeError('Invalid approval')
        if excluded(p) or approval=='公開対象外': continue
        if ident in previous and approval!='公開対象外' and approval!='公開可' and not (ident in legacy and approval is None): raise RuntimeError('Published row requires explicit exclusion')
        if ident in retired and approval!='公開可': continue
        if approval!='公開可' and not (ident in legacy and approval is None): continue
        title=plain(p,'カタログ名','title')
        maker=plain(p,'メーカー','rich_text')
        notes=plain(p,'備考','rich_text')
        if re.search(r'架空|共有テスト|公開対象外|TEST-\d',title+' '+maker+' '+notes,re.I): raise RuntimeError('Flagged public candidate')
        if not re.fullmatch(r'[A-Za-z0-9_-]+',ident): raise RuntimeError('Invalid ID')
        link=p['PDFリンク']['url']
        if not link or not re.fullmatch(r'https://drive\.google\.com/file/d/'+re.escape(ident)+r'/view(?:\?[^\s<>"&]*)?',link): raise RuntimeError('PDF link mismatch')
        if any(x['name']=='価格表' for x in p['資料種別']['multi_select']) and (ident not in previous or '価格表' not in previous[ident]['kinds']): raise RuntimeError('Price list requires review')
        if ident in previous:
            prior=previous[ident]
            out={k:prior[k] for k in ('id','title','maker','link')}
            if approval=='公開可':
                # Existing approved display text may contain a literal ampersand.
                # Keep all other public-text restrictions and reject changed unsafe text.
                out['title']=safe_company(title) if title==prior['title'] else safe(title)
                out['maker']=safe_company(maker) if maker==prior['maker'] else safe(maker)
            elif ident in verified_titles:
                if title!=verified_titles[ident]: raise RuntimeError('Verified title changed; review required')
                out['title']=safe(title)
            elif preview_titles and title!=prior['title']:
                try:
                    out['title']=safe(title)
                except RuntimeError:
                    print('Title review required:',ident)

            if preview_titles and approval!='公開可' and maker!=prior['maker']:
                try: out['maker']=safe(maker)
                except RuntimeError: print('Maker review required:',ident)
        else:
            out={'id':retired.get(ident,ident),'title':safe(title),'maker':safe(maker),'link':'https://drive.google.com/file/d/'+ident+'/view'}
        for dest,src in [('fields','製品分野'),('parts','使用部位・対象'),('kinds','資料種別')]:
            out[dest]=[safe(x['name']) for x in p[src]['multi_select']]
        status=select(p,'状態')
        if status not in ('最新','旧版','要確認'): raise RuntimeError('Invalid status')
        out['status']=status
        if select(p,'整理区分')=='旧版・参考資料':
            out['referenceOnly']=True
        size=p['ファイルサイズ（bytes）']['number']
        if type(size) is not int or size<=0: raise RuntimeError('Invalid size')
        out['size']=size
        if companies is not None:
            out.update(company_search(p,companies,out['maker'],os.getenv('CATALOG_COMPANY_GROUPS')=='1'))
            if not out['makerReading'] and out['maker'] in readings:
                out['makerReading'] = safe_company(readings[out['maker']])
        if ident in created:
            out['registeredAt']=created[ident]
        elif ident in previous and 'registeredAt' in previous[ident]:
            out['registeredAt']=previous[ident]['registeredAt']
        new.append(out)
    return new
def candidate_digest(rows):
    import hashlib
    payload=json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()
def verify_candidate(rows, expected):
    if not expected or not re.fullmatch(r'[a-f0-9]{64}',expected) or candidate_digest(rows)!=expected:
        raise RuntimeError('Candidate differs from approved fingerprint; no write')
def replace_outputs(outputs):
    originals={p:p.read_bytes() if p.exists() else None for p in outputs}
    staged={p:p.with_suffix(p.suffix+'.pending') for p in outputs}
    replaced=[]
    try:
        for p,tmp in staged.items():
            tmp.write_text(outputs[p],encoding='utf-8')
        for p,tmp in staged.items():
            tmp.replace(p)
            replaced.append(p)
    except Exception:
        for p in reversed(replaced):
            if originals[p] is None: p.unlink()
            else: p.write_bytes(originals[p])
        raise
    finally:
        for tmp in staged.values(): tmp.unlink(missing_ok=True)
def select_baseline(dev,live,mode):
    def index(rows):
        result={key(r['id']):r for r in rows}
        if len(result)!=len(rows): raise RuntimeError('Duplicate baseline ID')
        return result
    d,l=index(dev),index(live)
    if mode in ('release','preview','promote') and d!=l and employee(dev)==live:
        verify_pair(dev,live)
        return dev  # Include historical IDs in coverage and retirement checks.
    if mode in ('preview','promote'): return live
    if mode!='release' or d!=l: raise RuntimeError('App baselines differ; no write')
    return dev
def main():
    old=load_old()
    legacy=set(json.loads((ROOT/'scripts/legacy_catalog_ids.json').read_text()))
    token=os.environ['NOTION_TOKEN']
    source=os.environ['NOTION_DATA_SOURCE_ID']
    if not token or not re.fullmatch(r'[a-fA-F0-9-]{36}',source): raise RuntimeError('Missing or invalid configuration')
    pages=[]; cursor=None; seen=set()
    while True:
        body={'page_size':100}
        if cursor: body['start_cursor']=cursor
        req=urllib.request.Request('https://api.notion.com/v1/data_sources/'+source+'/query',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+token,'Notion-Version':'2025-09-03','Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=60) as response: result=json.load(response)
        pages.extend(result['results'])
        if not result['has_more']: break
        cursor=result['next_cursor']
        if not cursor or cursor in seen: raise RuntimeError('Invalid cursor')
        seen.add(cursor); time.sleep(.4)
    live=json.loads((ROOT/'live/catalogs.js').read_text(encoding='utf-8').strip().removeprefix('window.CATALOGS=').removesuffix(';'))
    mode=os.getenv('CATALOG_WRITE_MODE','release')
    if mode not in ('preview','release','promote'): raise RuntimeError('Invalid write mode')
    preview=old
    old=select_baseline(old,live,mode)
    ledger=ROOT/'scripts/retired_catalog_ids.json'
    retired=json.loads(ledger.read_text()) if ledger.exists() else {}
    if any(key(v)!=k for k,v in retired.items()): raise RuntimeError('Invalid retirement ledger')
    companies=None
    if os.getenv('CATALOG_COMPANY_SEARCH')=='1':
        from backfill_catalog_distributors import query
        company_pages=query(os.environ['NOTION_COMPANY_DATA_SOURCE_ID'])
        companies={p['id']:p['properties'] for p in company_pages}
    title_manifest=ROOT/'scripts/verified_catalog_titles.json'
    verified_titles=json.loads(title_manifest.read_text()) if title_manifest.exists() else {}
    if not isinstance(verified_titles,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in verified_titles.items()): raise RuntimeError('Invalid verified title manifest')
    preview_titles=os.getenv('CATALOG_TITLE_PREVIEW')=='1'
    if preview_titles and os.getenv('SYNC_WRITE')=='1' and not os.getenv('CATALOG_APPROVED_SHA256'): raise RuntimeError('Title preview cannot write without exact approval')
    new=build(old,pages,legacy,retired,companies,verified_titles,preview_titles)
    prev={key(r['id']):r for r in old}; nxt={key(r['id']):r for r in new}
    print('Validated approved rows:',len(new),'added:',len(nxt.keys()-prev.keys()),'removed:',len(prev.keys()-nxt.keys()),'changed:',sum(prev.get(k)!=v for k,v in nxt.items()))
    by_id={key(plain(page['properties'],'DriveファイルID','rich_text')):page_properties(page) for page in pages}
    for ident in sorted(prev.keys()-nxt.keys()):
        p=by_id[ident]
        if not (excluded(p) or select(p,'公開可否')=='公開対象外'): raise RuntimeError('Unexpected removal')
        print('Validated removal:',ident,'deletion candidate' if excluded(p) else 'explicit exclusion')
    for ident in sorted(prev.keys() & nxt.keys()):
        if prev[ident]['title']!=nxt[ident]['title']: print('Title change candidate:',ident)
        if prev[ident]['maker']!=nxt[ident]['maker']: print('Maker change candidate:',ident)
    for ident in sorted(nxt.keys()-prev.keys()):
        print('Validated addition:',ident)
    if preview_titles:
        # Emit a deterministic fingerprint of the exact reviewed candidate dataset.
        # No names or other metadata are written to logs or public files.
        print('Candidate SHA256:',candidate_digest(new))
    if os.getenv('SYNC_WRITE')=='0':
        return old, new, by_id
    if os.getenv('SYNC_WRITE')=='1':
        from release_gate import check_delivery
        verify_candidate(new,os.getenv('CATALOG_APPROVED_SHA256'))
        check_delivery(new, employee(new))
        if mode=='promote' and candidate_digest(preview)!=candidate_digest(new):
            raise RuntimeError('Preview differs from release candidate; no write')
        # Prepare all outputs before replacing any existing file.
        # Git publication must commit all three together; local replacements
        # are not a cross-file atomic transaction.
        retired.update({k:prev[k]['id'] for k in prev.keys()-nxt.keys()})
        payload='window.CATALOGS='+json.dumps(new,ensure_ascii=False,separators=(',',':'))+';\n'
        live_payload='window.CATALOGS='+json.dumps(employee(new),ensure_ascii=False,separators=(',',':'))+';\n'
        outputs={PATH:payload, ROOT/'live/catalogs.js':live_payload,
                 ledger:json.dumps(retired,ensure_ascii=False,sort_keys=True)+'\n'}
        mode=os.getenv('CATALOG_WRITE_MODE','release')
        if mode=='preview':
            # Preview does not retire IDs or modify the employee baseline.
            outputs={PATH:payload}
        elif mode not in ('release','promote'): raise RuntimeError('Invalid write mode')
        replace_outputs(outputs)
if __name__=='__main__': main()
