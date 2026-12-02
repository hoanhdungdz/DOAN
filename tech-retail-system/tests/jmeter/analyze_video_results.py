"""Compute Summary Report-style metrics and match created orders to MySQL."""
import argparse
from collections import Counter
import csv
from datetime import datetime,timezone,timedelta
import json
import math
from pathlib import Path
import statistics


def percentile(values,p):
    values=sorted(values);rank=p*(len(values)+1)
    if rank<=1:return values[0]
    if rank>=len(values):return values[-1]
    index=int(rank)
    return round(values[index-1]+(rank-index)*(values[index]-values[index-1]),2)


parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--run-dir',required=True)
args=parser.parse_args();run=Path(args.run_dir)
result={}
for name in ['homepage-100','homepage-1000','login-1000','order-1000']:
    with (run/(name+'.jtl')).open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    assert len(rows)==(100 if name.endswith('-100') else 1000)
    values=[int(r['elapsed']) for r in rows]
    good=[r for r in rows if r['success']=='true']
    bad=[r for r in rows if r['success']!='true']
    start=min(int(r['timeStamp']) for r in rows)
    end=max(int(r['timeStamp'])+int(r['elapsed']) for r in rows)
    duration=(end-start)/1000
    result[name]={'samples':len(rows),'successes':len(good),'errors':len(bad),
        'error_percent':round(len(bad)*100/len(rows),2),
        'average_ms':round(statistics.mean(values),2),'minimum_ms':min(values),'maximum_ms':max(values),
        'stddev_ms':round(statistics.pstdev(values),2),'p95_ms':percentile(values,.95),
        'successful_p95_ms':percentile([int(r['elapsed']) for r in good],.95) if good else None,
        'duration_seconds':round(duration,3),'throughput_requests_per_second':round(len(rows)/duration,2),
        'successful_requests_per_second':round(len(good)/duration,2),
        'received_kb_per_second':round(sum(int(r['bytes']) for r in rows)/1024/duration,2),
        'sent_kb_per_second':round(sum(int(r['sentBytes']) for r in rows)/1024/duration,2),
        'average_response_bytes':round(statistics.mean(int(r['bytes']) for r in rows),2),
        'response_codes':dict(Counter(r['responseCode'] for r in rows)),
        'business_errors':dict(Counter(r.get('business_code') for r in bad if r.get('business_code'))),
        'request_start_spread_ms':max(int(r['timeStamp']) for r in rows)-start,
        'start':datetime.fromtimestamp(start/1000,timezone(timedelta(hours=7))).isoformat(),
        'end':datetime.fromtimestamp(end/1000,timezone(timedelta(hours=7))).isoformat(),
        'failure_messages':dict(Counter(r.get('failureMessage') or r.get('responseMessage') for r in bad))}
    dashboard=json.loads((run/(name+'-report')/'statistics.json').read_text())['Total']
    assert dashboard['sampleCount']==len(rows) and dashboard['errorCount']==len(bad)
    assert math.isclose(dashboard['meanResTime'],statistics.mean(values),abs_tol=.001)
    assert math.isclose(dashboard['pct2ResTime'],result[name]['p95_ms'],abs_tol=.011)
    if name=='order-1000':
        database=json.loads((run/'database-results.json').read_text())
        observed={int(r['order_id']):int(r['user_no']) for r in good}
        stored={r['id']:r['customer_id'] for r in database['orders']}
        # Fixture customer and user IDs are both sequential from 1 in fresh tables.
        assert observed==stored, 'HTTP successes and stored orders/owners disagree'
        assert database['main_orders']==len(good)
        result[name]['mysql_order_id_and_owner_match']=True
with (run/'summary-report.csv').open('w',newline='',encoding='utf-8-sig') as f:
    fields=['scenario','samples','successes','errors','error_percent','average_ms','minimum_ms','maximum_ms','stddev_ms','p95_ms','successful_p95_ms','throughput_requests_per_second','received_kb_per_second','sent_kb_per_second','average_response_bytes']
    writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
    for name,metrics in result.items():writer.writerow({'scenario':name,**{field:metrics[field] for field in fields if field!='scenario'}})
(run/'summary.json').write_text(json.dumps(result,indent=2))
for name,m in result.items():print(name,json.dumps({k:m[k] for k in ['samples','successes','errors','error_percent','average_ms','stddev_ms','successful_p95_ms','request_start_spread_ms']}))
