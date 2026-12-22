"""Acquire original official TED result notice, reconcile structured award data by lot references.
Do not infer contract amounts from procurement budget or secondary mirror."""
import json,hashlib,io,re,os
from defusedxml import ElementTree as ET
from mn_public_acquisition.anacom_territorial_recovery import *
NOTICE='499781-2026'
URL=f'https://ted.europa.eu/pt/notice/{NOTICE}/xml'
def local(tag):return tag.rsplit('}',1)[-1]
def first(node,tag):return next((x.text.strip() for x in node.iter() if local(x.tag)==tag and x.text and x.text.strip()),None)
def children(node,tag):return [x for x in node if local(x.tag)==tag]
def entities(node):
    """Selected structured award fields preserving original XML local-name paths."""
    out=[]
    def visit(n,path):
        k=local(n.tag);p=path+'/'+k
        if not len(n) and n.text and n.text.strip() and (k in ('ID','Name','Description','AwardDate','IssueDate','SigningDate','ContractConclusionDate','NoticePublicationID','PublicationDate','LotResultCode','WinnerSelectionStatusCode','TenderResultCode','TotalAmount','EstimatedOverallContractAmount','PayableAmount','Amount','TenderAmount','TenderRank','Rank','ReceivedTenderQuantity','ReceivedSubmissionsCount','CompanyID','RegistrationName','TenderLotIdentifier','LotIdentifier','TenderingPartyIdentifier','TenderIdentifier','LotResultIdentifier','SettledContractIdentifier','ContractIdentifier','Title','ProcedureCode','AwardedTenderID') or re.search(r'(Amount|Date|StatusCode|Identifier|Quantity)$',k)):
            v=n.text.strip()
            if len(v)<=500 and not re.search(r'@|https?://',v):out.append({'path':p,'value':v,'attributes':dict(n.attrib)})
        for c in n:visit(c,p)
    visit(node,'');return out
def run(work):
    a=[];b,u,_=public_get(URL,max_bytes=12000000);root=ET.fromstring(b)
    if NOTICE not in b.decode('utf-8','replace') or 'CPI.AGRUP.2023.CONET' not in b.decode('utf-8','replace'):raise RuntimeError('wrong_notice_identity')
    tags=Counter(local(x.tag) for x in root.iter());groups={}
    for tag in ('ProcurementProjectLot','LotResult','LotTender','SettledContract','TenderingParty','Organization','TenderResult','NoticeResult'):
        nodes=[x for x in root.iter() if local(x.tag)==tag]
        groups[tag]=[entities(x) for x in nodes]
    info={'producer':'Publications Office of the European Union / contracting authority','source_url':u,'notice_id':NOTICE,'original_xml_sha256':hashlib.sha256(b).hexdigest(),'root':local(root.tag),'published_date':first(root,'PublicationDate'),'scope':'Public eForms result notice source XML, selected structured fields preserving XML path and attributes, no inference of amount, lot outcome, subsidy or execution.','tag_counts':dict(tags),'structured_result_groups':groups,'state':'ACQUIRED_VERIFIED_OFFICIAL_TED_RESULT_XML'}
    a.append(write_asset(work,'TED__499781-2026__official-result.xml',b,u,'XML','producer_original_eforms_contract_award_result',{'notice_id':NOTICE,'root':local(root.tag)}))
    a.append(receipt(work,'ted-conet-award-result',info,u));return a,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=run(work);sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-ted-conet-award-'+sig[:20]
        return a,i
    preserve('ted-conet-award',f);stage(result['tag'])
