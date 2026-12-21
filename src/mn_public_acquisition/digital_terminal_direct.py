"""Specific verified producer endpoints; no authenticated source harvesting."""
import csv,io,json,re,sys
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,receipt,failure
from mn_public_acquisition.digital_terminal import xlsx_qa,csv_qa
def run(work,k):
    assets=[];results=[]
    if k=='itu-direct':
        urls=['https://www.itu.int/en/ITU-D/Statistics/Documents/ICT_Prices/ITU_ICTPriceBaskets_2008-2025.xlsx','https://www.itu.int/en/ITU-D/Statistics/Documents/ICT_Prices/ITU_ICTPriceBaskets_Allowance_2025.xlsx']
    else:
        urls=['https://sdmx.oecd.org/public/rest/data/OECD.STI.DEP,DSD_BB_DATABASE@DF_BB_TEL_DATABASE,1.0/.A..ALL.?format=csvfile','https://sdmx.oecd.org/public/rest/data/OECD.CFE.EDS,DSD_REG_SOC@DF_BROADBAND,2.4/A....BB_ACC...?startPeriod=2020&format=csvfile']
    for i,url in enumerate(urls):
        try:
            b,u,_=public_get(url,max_bytes=120_000_000)
            profile=xlsx_qa(b) if k.startswith('itu') else csv_qa(b)
            if k.startswith('oecd') and not profile['rows']:raise RuntimeError('empty_observations')
            fmt='XLSX' if k.startswith('itu') else 'CSV'
            assets.append(write_asset(work,f'{k}-{i}__native.{fmt.lower()}',b,u,fmt,'source_native',profile))
            results.append({'index':i,'url':url,'state':'ACQUIRED_VALIDATED','asset':assets[-1]['asset_name']})
        except Exception as e:results.append({'index':i,'url':url,'state':'HOLD','error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if len(assets)==len(urls) else 'ACQUIRED_PARTIAL' if assets else 'HOLD','results':results,'scope':'Producer source-native, units and territorial dimensions kept as published; no unsupported regionalization; internal-only pending rights confirmation.'}
    return assets+[receipt(work,k,info,urls[0])],info
if __name__=='__main__':
    k=sys.argv[1]
    if k not in ('itu-direct','oecd-sdmx'):raise SystemExit(2)
    try:preserve('terminal-'+k,lambda w:run(w,k))
    except Exception as e:print('TERMINAL_DIRECT_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)
