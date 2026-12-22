"""Reconcile exact official IMPIC archive records with public TED lot references.
Retain only public institutional contracting-party fields and source factual contract fields."""
import hashlib,io,json,zipfile,re
from mn_public_acquisition.anacom_territorial_recovery import *
URL='https://dados.gov.pt/s/resources/contratos-publicos-portal-base-impic-contratos-de-2012-a-2026/20261220-105841-c7ecaf29/contratos2026.zip'
SHA='889d23d2bd619292a9c3d860cef9b4a6221fe9600974054ff59719c3a699dcde'
IDS={'15283861','15316112','15320589','15421435'}
def institutional(x):
    # Keep organization labels (and legal-entity registration identifier if present);
    # restrict to named public CCDR and Dstelecom corporate parties. No personal data.
    if isinstance(x,list):return [z for v in x if (z:=institutional(v)) not in (None,[],{})]
    if isinstance(x,dict):
        names=[str(v) for k,v in x.items() if isinstance(v,str) and re.search(r'dstelecom|comiss[aã]o de coordena',v,re.I)]
        if not names:return None
        return {k:v for k,v in x.items() if isinstance(v,(str,int)) and (re.search(r'nome|designa|name|nif|nipc|^id$',k,re.I) or str(v) in names)}
    if isinstance(x,str) and re.search(r'dstelecom|comiss[aã]o de coordena',x,re.I):return x
    return None
def run(work):
    a=[];info={'source_url':URL,'source_archive_sha256_expected':SHA,'scope':'Same pinned official December 20 snapshot, exact procedure and corporate parties only. Search broader title matches as leads without adding unmatched procedures.'}
    try:
        b,u,_=public_get(URL,max_bytes=100000000)
        if hashlib.sha256(b).hexdigest()!=SHA:raise RuntimeError('source_archive_sha_mismatch')
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            members=[i for i in z.infolist() if i.filename.lower().endswith('.json') and i.file_size<1500000000]
            if len(members)!=1:raise RuntimeError('unexpected_archive_members')
            obj=json.loads(z.read(members[0]).decode('utf-8-sig'))
            if isinstance(obj,dict):obj=next((v for v in obj.values() if isinstance(v,list)),[])
            if not isinstance(obj,list):raise RuntimeError('unexpected_json_root')
            rows=[];leads=[];partykeys=set()
            for ordinal,x in enumerate(obj,1):
                if not isinstance(x,dict):continue
                cid=str(x.get('idcontrato',''));proc=str(x.get('idprocedimento',''));notice=str(x.get('nAnuncio',''));title=str(x.get('objectoContrato',''))
                exact=cid in IDS or proc=='6813894' and notice=='21366/2023'
                lead=bool(re.search(r'capacidade muito elevada',title,re.I) and re.search(r'instala[cç][aã]o|gest[aã]o|explora[cç][aã]o',title,re.I))
                if not exact and not lead:continue
                party={}
                for k,v in x.items():
                    if re.search(r'adjudic|contratante|contratada|entidade',k,re.I):
                        value=institutional(v)
                        if value not in (None,[],{}):party[k]=value;partykeys.add(k)
                r={'source_ordinal':ordinal,'contract_id':cid,'procedure_id':proc,'announcement':notice,'title':title,'contractual_price_source':x.get('precoContratual'),'signing_date_source':x.get('dataCelebracaoContrato'),'publication_date_source':x.get('dataPublicacao'),'decision_date_source':x.get('dataDecisaoAdjudicacao'),'institutional_party_fields':party,'source_venue_fields':{k:v for k,v in x.items() if re.search(r'localExecu|^localidade|^municipio|^concelho|^distrito',k,re.I) and isinstance(v,(str,int))}}
                if exact:rows.append(r)
                else:leads.append(r)
            info.update({'archive_sha256_verified':True,'source_records_scanned':len(obj),'exact_procedure_rows':len(rows),'exact_rows_with_institutional_party_fields':sum(bool(x['institutional_party_fields']) for x in rows),'institutional_party_field_names':sorted(partykeys),'exact_rows':rows,'related_title_leads_not_admitted':leads[:30],'related_title_lead_count':len(leads),'state':'ACQUIRED_PINNED_BASE_FULL_PARTY_RECHECK'})
            if rows:a.append(write_asset(work,'base-conet__exact-procedure-institutional-parties.json',js(rows),u,'JSON','producer_exact_procedure_corporate_party_fields',{'rows':len(rows),'with_institutional_party_fields':info['exact_rows_with_institutional_party_fields'],'source_archive_sha256':SHA}))
    except Exception as e:info.update({'state':'NO_VERIFIED_FULL_PARTY_DATA_ACQUIRED','error':failure(e)})
    a.append(receipt(work,'base-conet-full-party-reconciliation',info,URL));return a,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=run(work);sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-conet-base-full-parties-'+sig[:20]
        return a,i
    preserve('conet-base-full-parties',f);stage(result['tag'])
