import datetime
import json
import pathlib
import re

root=pathlib.Path(__file__).resolve().parent
source=(root/'aimt-space9-results-filter.html').read_text(encoding='utf-8')
payloads={match[1]:match[2] for match in re.finditer(r'<script id="([^"]+)" type="application/json">(.*?)</script>',source,re.S)}
result_payload=json.loads(payloads['aimt-results-data-9'])
definition_payload=json.loads(payloads['aimt-definitions-data-9'])
result_count=len(result_payload if isinstance(result_payload,list) else result_payload['rows'])
definition_count=len(definition_payload if isinstance(definition_payload,list) else definition_payload['rows'])
metadata_path=root/'aimt-refresh-metadata.json'
metadata=json.loads(metadata_path.read_text(encoding='utf-8')) if metadata_path.exists() else {}
for key,actual in [('resultCount',result_count),('definitionVersionCount',definition_count)]:
    if key in metadata and metadata[key]!=actual:
        raise SystemExit('Refresh metadata does not match '+key)
refreshed_at=metadata.get('refreshedAt')
if refreshed_at:
    timestamp=datetime.datetime.fromisoformat(refreshed_at.replace('Z','+00:00'))
    if timestamp.tzinfo is None:
        raise SystemExit('Refresh timestamp must include its timezone offset.')
    snapshot_date=timestamp.astimezone(datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    date_context='was refreshed at '+refreshed_at+' (Asia/Shanghai)'
else:
    snapshot_date=metadata.get('snapshotDate') or '2026-11-25'
    datetime.date.fromisoformat(snapshot_date)
    date_context='is dated '+snapshot_date+'; its precise refresh time is unavailable'
snapshot_context='The embedded snapshot '+date_context+' and contains '+str(result_count)+' result records plus '+str(definition_count)+' case-definition version rows across ATM Spaces '+', '.join(map(str,metadata.get('spaceIds') or [9]))+'. It is context, not proof of fresh coverage.'
encoded_context=json.dumps(snapshot_context,ensure_ascii=False).replace('<','\\u003c')
template=(root/'aimt-space9-ai-explorer.template.html').read_text(encoding='utf-8')
assert template.count('__SNAPSHOT_CONTEXT__')==1
output=(template.replace('__AIMT_RESULT_DATA__',payloads['aimt-results-data-9'])
        .replace('__AIMT_DEFINITION_DATA__',payloads['aimt-definitions-data-9'])
        .replace('__SNAPSHOT_CONTEXT__',encoded_context))
path=root/'aimt-space9-ai-explorer.fragment.html'
path.write_text(output,encoding='utf-8')
assert '\ufffd' not in output
print(json.dumps({'output':str(path.resolve()),'bytes':path.stat().st_size,'under256KiB':path.stat().st_size<=256*1024,'resultRecords':result_count,'caseDefinitionVersions':definition_count,'snapshotDate':snapshot_date,'refreshedAt':refreshed_at,'liveAI':'window.openai.sendFollowUpMessage','questionStoredInWidgetState':False}))
