#!/usr/bin/env python3
"""Read back full stop-territory result; prepare compact private Visuals Catalogue handover."""
import base64,csv,hashlib,io,json,pathlib,subprocess,zipfile,collections
R='r-sousa/EU-transp-weekly';BR='mobilidade-norte-recovery-20260919';tag='mn-pt-stop-territory-50574312858';ROOT='statistics/derived/gtfs-stop-territory/50574312858'
def gh(*x):return subprocess.check_output(['gh',*x])
p=pathlib.Path('source.zip')
gh('release','download',tag,'--repo',R,'--pattern','MN-PT-STOP-TERRITORY.zip','--output',str(p))
assert hashlib.sha256(p.read_bytes()).hexdigest()=='2a43c02ac1d0d9855e87f81233d443af4d5768310b6975f73a6b81d48aeb4538'
with zipfile.ZipFile(p) as z:
    assert z.testzip() is None
    s=json.loads(z.read('summary.json'))
    rows=list(csv.DictReader(io.StringIO(z.read('system-class-day.csv').decode())))
    import gzip
    co=list(csv.DictReader(io.StringIO(gzip.decompress(z.read('stop-day-cohort.csv.gz')).decode())))
    assert len(co)==s['reference_cohort']*6
    assert len({(a['feed'],a['stop_id'],a['date']) for a in co})==len(co)
assert s['inventory_rows']==69948 and s['reference_cohort']==33634
ix=collections.defaultdict(list)
for r in rows:ix[r['feed'],r['territorial_class']].append(r)
assert all(len(z)==6 and len({r['reference_stop_count'] for r in z})==1 and all(r['reference_day']=='2026-12-15' for r in z) for z in ix.values())
assert sum(int(z[0]['reference_stop_count']) for z in ix.values())==33634
for r in rows:
    n=int(r['reference_stop_count']);v=int(r['valid_stop_count'])
    assert v in (0,n)
    if v:
        assert abs(float(r['departures_per_reference_stop'])-int(r['regular_departures'])/n)<1e-8
        assert 0<=float(r['gap_p50_min'])<=float(r['gap_p90_min'])<=840
        assert all(0<=float(r[a])<=1 for a in ('share_gap_ge_120','share_gap_ge_240','share_no_departures_07_21'))
    else:
        assert not r['regular_departures'] and not r['departures_per_reference_stop']
    r['comparison_status']='NV_NOT_VERIFIED' if not v else 'HOLD_CP_12_DEC_ANOMALOUS_DATE_COVERAGE' if r['feed']=='CP' and r['date']=='2026-12-12' else 'MATCHED_SUBSET_NOT_FULL_NETWORK' if r['feed'] in ('UNIR','UNIR_UT3') else 'INTERNAL_READY'
    r['day_context']={'2026-12-12':'SCHOOL_TERM_SATURDAY','2026-12-13':'SCHOOL_TERM_SUNDAY','2026-12-15':'SCHOOL_TERM_WEEKDAY','2026-12-16':'SCHOOL_INTERRUPTION_WEEKDAY','2026-12-19':'SCHOOL_INTERRUPTION_SATURDAY','2026-12-20':'SCHOOL_INTERRUPTION_SUNDAY'}[r['date']]
out=io.StringIO();w=csv.DictWriter(out,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
b=out.getvalue().encode()
handover={'state':'PASS_FIXED_REFERENCE_COHORT_INTERNAL_VISUALS_CANDIDATE','source_release':tag,'source_manifest':ROOT+'/manifest.json','visuals_table':ROOT+'/visuals-system-class-day.csv','aggregate_rows':len(rows),'reference_group_count':len(ix),'reference_cohort':33634,'reference_day':'2026-12-15','source_stop_references':69948,'scope':'13 native feed partitions; stop references not unique physical locations; no additive UNIR UT3; CP only rail regular boarding','source_day_context':'Despacho 8368/2024 Annex II: 16–31 Dec 2026 national interruption; 15 Dec school-term date. Use same archived feed editions. 12 Dec CP anomalously incomplete nationwide event count (196 versus 14,949 on 19 Dec) and is marked HOLD; 19/20 Dec is holiday weekend. Alto Tamega weekend coverage N/V; STCP no active calendar on 16 Dec.','categorisation':'GHSL 2025 modelled native seven classes; 30/23/22 urban, 21 periurban, 13/12/11 rural; official COS2025 independent 300m local land-use profile; exact native CAOP2025 PT11 filter.','method':'Regular boarding departures scheduled per native stop ID. Reference cohort positive scheduled school weekday boardings; denominator fixed per feed/class across all dates. No known valid data = N/V, not zero. Gap within 07–21 including both boundaries; no departures -> 840 min. Quantiles over fixed cohort. Shares are fractions, thresholds >=120/240 minutes; not waiting time or realized service.','no_publication_admission':True,'visuals_table_sha256':hashlib.sha256(b).hexdigest(),'qa':'All date groups fixed denominator; exact 6 rows per reference stop; no duplicate IDs/date; aggregate arithmetic and gap range valid. Does not verify realized services.'}
for name,bb in [('visuals-system-class-day.csv',b),('visuals-handover.json',json.dumps(handover,ensure_ascii=False,indent=2).encode())]:
    gh('api','--method','PUT',f'repos/{R}/contents/{ROOT}/{name}','-f','message=Register compact private MN stop territory visual handover','-f','branch='+BR,'-f','content='+base64.b64encode(bb).decode())
print(json.dumps(handover,ensure_ascii=False),flush=True)
