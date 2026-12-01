import collections
import datetime
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from urllib.parse import unquote

root = pathlib.Path(__file__).parent
page = (root/'SRDC-AIMT-Coverage.html').read_text(encoding='utf-8')
fragment = (root/'aimt-space9-ai-explorer.fragment.html').read_text(encoding='utf-8')
source_results=json.loads((root/'aimt-space9-execution-results-data.json').read_text(encoding='utf-8'))
source_definitions=json.loads((root/'aimt-test-cases-filter-data.json').read_text(encoding='utf-8'))
expected_counts={
    'resultCount':len(source_results),
    'definitionVersionCount':len(source_definitions),
    'caseCount':len({r['id'] for r in source_definitions}),
    'planCount':len({(r.get('spaceId',9),r['planId']) for r in source_results if r.get('planId') not in (None,'')}),
    'namedProjectCount':len({r['project'] for r in source_results if r.get('project') and r['project']!='Unspecified'}),
    'unspecifiedProjectRecords':sum(not r.get('project') or r['project']=='Unspecified' for r in source_results),
}
expected_statuses=dict(collections.Counter(r.get('status') or 'Unknown' for r in source_results))

class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]; self.links=[]; self.script_resources=[]; self.resources=[]; self.references=[]; self.elements={}
    def handle_starttag(self,tag,attributes):
        attrs=dict(attributes)
        if attrs.get('id'):
            self.ids.append(attrs['id'])
            self.elements[attrs['id']]={'tag':tag,'attributes':attrs}
        if tag=='a' and attrs.get('href','').startswith('#'): self.links.append(attrs['href'][1:])
        if tag=='script' and attrs.get('src'): self.script_resources.append(attrs['src'])
        if tag in ['link','img','iframe'] and (attrs.get('src') or attrs.get('href')): self.resources.append(attrs)
        if attrs.get('for'): self.references.append(attrs['for'])
        for name in ['aria-labelledby','aria-describedby']:
            self.references.extend(attrs.get(name,'').split())

parsed=Document(); parsed.feed(page)
assert page.lower().startswith('<!doctype html>')
assert len(re.findall(r'<html\b',page,re.I))==1
assert len(re.findall(r'<body\b',page,re.I))==1
assert len(parsed.ids)==len(set(parsed.ids)), 'Duplicate element IDs'
assert set(parsed.links)<=set(parsed.ids), 'Broken section navigation'
assert set(parsed.references)<=set(parsed.ids), 'Broken form or ARIA reference'
assert not parsed.script_resources and not parsed.resources, 'Page requires an external resource'
assert fragment in page, 'Fragment was changed by the standalone builder'

def verify_project_summary(document, results):
    summary=json.loads(re.search(r'<script id="aimt-project-summary-data" type="application/json">(.*?)</script>',document,re.S)[1])
    grouped=collections.defaultdict(list)
    for row in results:
        key=(row.get('spaceId') or 9,row.get('project') or 'Unspecified',row.get('release') or 'Unspecified')
        grouped[key].append(row)
    by_key={(group['spaceId'],group['project'],group['release']):group for group in summary}
    assert len(by_key)==len(summary) and by_key.keys()==grouped.keys()
    for key,rows in grouped.items():
        group=by_key[key]
        assert group['resultCount']==len(rows)
        assert group['statuses']==dict(collections.Counter(row.get('status') or 'Unknown' for row in rows))
        plans=group['plans']
        expected_ids={row['planId'] for row in rows if type(row.get('planId')) is int and row['planId']>0}
        assert sorted(plan['id'] for plan in plans)==sorted(expected_ids)
        for plan in plans:
            assert unquote(plan['url'])==f"https://atm/atm/#/Spaces/{key[0]}/CoverageMapTestPlan/browse/(list:folder//detail:testPlan|{plan['id']}|Manual)"
    return by_key

verify_project_summary(page,source_results)
assert page.index('id="page-title"') < page.index('id="aimt-project-summary"') < page.index('class="metric-grid"') < page.index('id="outcomes-heading"') < page.index('id="explorer-workspace"')
assert 'hidden' not in parsed.elements['aimt-project-summary']['attributes']
assert '<details id="original-plan-details">' in page
for expected in [format(value,',') for value in expected_counts.values()]+['29 Passed','11 Blocked','5 Failed','ORIGINAL REVIEW']:
    assert expected in page, expected
assert not re.search(r'__(?:DASHBOARD|EXPLORER|RESULT_COUNT|PLAN_COUNT|OUTCOME_BUTTONS|SNAPSHOT)[A-Z_]*__',page)
assert '\ufffd' not in page
payload=json.loads(re.search(r'<script id="aimt-results-data-9" type="application/json">(.*?)</script>',page,re.S)[1])
assert len(payload['rows'])==expected_counts['resultCount']
definitions=json.loads(re.search(r'<script id="aimt-definitions-data-9" type="application/json">(.*?)</script>',page,re.S)[1])
assert len(definitions['rows'])==expected_counts['definitionVersionCount']
metadata=json.loads(re.search(r'<script id="aimt-refresh-metadata-9" type="application/json">(.*?)</script>',page,re.S)[1])
for key,value in expected_counts.items():
    assert metadata[key]==value,(key,metadata[key],value)
assert metadata['statuses']==expected_statuses
assert metadata['spaceIds']==sorted({row.get('spaceId',9) for row in source_results}|{space_id for row in source_definitions for space_id in (row.get('spaceIds') or [9])}) and metadata['schemaVersion']==2
if metadata.get('refreshedAt'):
    timestamp=datetime.datetime.fromisoformat(metadata['refreshedAt'].replace('Z','+00:00'))
    assert timestamp.tzinfo is not None
    expected_date=timestamp.astimezone(datetime.timezone(datetime.timedelta(hours=8))).date()
else:
    expected_date=datetime.date.fromisoformat(metadata.get('snapshotDate') or '2026-11-25')
assert metadata['snapshotDate']==expected_date.isoformat()
assert '>'+str(expected_date.day)+' '+expected_date.strftime('%b %Y')+'</strong>' in page
assert str(expected_date.day)+' '+expected_date.strftime('%B %Y') in page
context=json.loads(re.search(r'("The embedded snapshot(?:[^"\\]|\\.)*")',fragment)[1])
assert 'contains '+str(expected_counts['resultCount'])+' result records plus '+str(expected_counts['definitionVersionCount'])+' case-definition version rows' in context
assert (metadata.get('refreshedAt') or expected_date.isoformat()) in context
assert "document.getElementById('aimt-view-9')" in page
assert parsed.elements['aimt-view-9']['tag']=='select'
assert '<option value="results"' in page and '<option value="definitions"' in page
assert '<aside' not in page and 'class="sidebar' not in page and 'data-nav=' not in page
assert page.index('<header class="topbar">')<page.index('<main class="dashboard-main">')
assert re.search(r'<header class="topbar">[\s\S]*?class="brand"[\s\S]*?id="aimt-refresh-button"[\s\S]*?</header>',page)
for name in expected_statuses:
    assert 'data-outcome-filter="'+name+'"' in page
window_ids=['aimt-ai-window','aimt-ai-window-title','aimt-ai-window-body','aimt-ai-minimize','aimt-ai-close','aimt-ai-launcher']
assert all(name in parsed.elements for name in window_ids)
window=parsed.elements['aimt-ai-window']['attributes']
assert window.get('role')=='dialog'
assert window.get('aria-modal')=='false'
assert window.get('aria-labelledby')=='aimt-ai-window-title'
assert 'hidden' not in window
assert 'hidden' in parsed.elements['aimt-ai-window-body']['attributes']
assert 'hidden' in parsed.elements['aimt-ai-launcher']['attributes']
for button in ['aimt-ai-minimize','aimt-ai-close','aimt-ai-launcher']:
    assert parsed.elements[button]['tag']=='button'
    assert parsed.elements[button]['attributes'].get('type')=='button'
assert parsed.elements['aimt-ai-minimize']['attributes'].get('aria-controls')=='aimt-ai-window-body'
assert parsed.elements['aimt-ai-launcher']['attributes'].get('aria-controls')=='aimt-ai-window'
assert parsed.ids.count('aimt-ai-form-9')==1
assert parsed.ids.count('aimt-ai-question-9')==1
assert re.search(r'<button\b[^>]*\bid="aimt-ai-submit-9"[^>]*>\s*Ask Me\s*</button>',page)

def luminance(color):
    c=[int(color[i:i+2],16)/255 for i in [1,3,5]]
    c=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in c]
    return sum(v*w for v,w in zip(c,[.2126,.7152,.0722]))
def contrast(a,b):
    low,high=sorted([luminance(a),luminance(b)])
    return (high+.05)/(low+.05)
pairs={'primary':('#ffffff','#d9363e'),'passed':('#24704d','#e9f4ee'),'failed':('#ad3341','#fdeef0'),'blocked':('#946510','#fff4dc'),'pending':('#406798','#eaf0fb'),'neutral':('#626f81','#eef1f5'),'metadata':('#657289','#ffffff'),'headers':('#637188','#f7f9fc'),'footer':('#5f6d83','#f4f6fa')}
ratios={name:round(contrast(*pair),2) for name,pair in pairs.items()}
assert all(r>=4.5 for r in ratios.values()), ratios

def verify_dynamic_staged_build():
    # The refresh service stages an entire bundle; test that exact build shape
    # with changed counts, a newer date, an empty result set, and invalid metadata.
    with tempfile.TemporaryDirectory(prefix='.aimt-builder-test-',dir=root) as folder:
        stage=pathlib.Path(folder).resolve()
        assert stage.is_relative_to(root.resolve())
        for pattern in ['build-aimt-*.py','aimt_categories.py','aimt_release_summary.py','*.template.html','*.css','*.js']:
            for source in root.glob(pattern):
                if source.is_file():
                    shutil.copy2(source,stage/source.name)
        def write_data(results,definitions):
            (stage/'aimt-space9-execution-results-data.json').write_text(json.dumps(results),encoding='utf-8')
            (stage/'aimt-test-cases-filter-data.json').write_text(json.dumps(definitions),encoding='utf-8')
            meta={'schemaVersion':1,'spaceId':9,'refreshedAt':'2026-11-26T09:30:00+08:00','resultCount':len(results),'definitionVersionCount':len(definitions),'caseCount':len({r['id'] for r in definitions}),'planCount':len({(r.get('spaceId',9),r['planId']) for r in results if r.get('planId') not in (None,'')}),'namedProjectCount':len({r['project'] for r in results if r.get('project') and r['project']!='Unspecified'}),'unspecifiedProjectRecords':sum(not r.get('project') or r['project']=='Unspecified' for r in results),'statuses':dict(collections.Counter(r.get('status') or 'Unknown' for r in results)),'queries':[]}
            (stage/'aimt-refresh-metadata.json').write_text(json.dumps(meta),encoding='utf-8')
            return meta
        def build_bundle():
            commands=[['build-aimt-results-filter.py','--results',str(stage/'aimt-space9-execution-results-data.json'),'--output',str(stage/'aimt-space9-results-filter.html')],['build-aimt-ai-explorer.py'],['build-aimt-standalone.py']]
            for command in commands:
                completed=subprocess.run([sys.executable,str(stage/command[0]),*command[1:]],cwd=stage,capture_output=True,text=True)
                assert completed.returncode==0,completed.stdout+completed.stderr
            return (stage/'SRDC-AIMT-Coverage.html').read_text(encoding='utf-8')
        # Repeat a plan number across spaces and include HTML-sensitive snapshot text.
        sample={'caseId':9001,'project':'Example </script>','release':'PI1000','name':'AIM-T Discover',
                'planId':12,'planName':'Commercial','spaceId':9,'status':'Passed','defects':[]}
        changed_results=[{**sample,'id':1},
                         {**sample,'id':2,'status':'Failed','defects':['PLAT-101','PLAT-101']},
                         {**sample,'id':3,'spaceId':203,'defects':['PLAT-102']}]
        changed_definitions=[
            {**source_definitions[0],'id':701,'v':1,'r':0,'name':'Ownership <check>',
             'stepReview':{'source':'definition','stepCount':3,'provisioningSteps':[2,2],
                           'unownSteps':[3],'matches':{},'tools':{}}},
            {**source_definitions[1],'id':702,'v':0,'r':1,'name':'Legacy review',
             'stepReview':{'source':'definition','stepCount':3,'provisioningSteps':[1],'matches':{},'tools':{}}},
        ]
        meta=write_data(changed_results,changed_definitions)
        fresh=build_bundle()
        groups=verify_project_summary(fresh,changed_results)
        catalogue=re.search(r'<section class="ownership-catalogue".*?</section>',fresh,re.S)[0]
        assert '1 of 2 case versions reviewed' in catalogue and catalogue.count('<details>')==2
        assert catalogue.count('<a href="https://atm/atm/#/TestCases/701?V=1&amp;R=0"')==2
        assert 'Ownership &lt;check&gt;' in catalogue and 'Legacy review' not in catalogue
        assert 'Provisioning · 1 matching case version' in catalogue and 'v1 r0 · Step 2</li>' in catalogue
        assert 'Unown · 1 matching case version' in catalogue and 'v1 r0 · Step 3</li>' in catalogue
        group=groups[9,sample['project'],'PI1000']
        assert group['issues']==['PLAT-101'] and groups[203,sample['project'],'PI1000']['issues']==['PLAT-102']
        discover=next(item for item in group['categoryCoverage'] if item['category']=='Discover')
        assert (discover['verdict'],discover['passedChecks'],discover['failedChecks'])==('MIXED',1,1)
        assert discover['failureScenarios'][0]['issues']==['PLAT-101']
        embedded=json.loads(re.search(r'<script id="aimt-refresh-metadata-9" type="application/json">(.*?)</script>',fresh,re.S)[1])
        assert embedded['resultCount']==len(changed_results)
        assert embedded['definitionVersionCount']==len(changed_definitions)
        assert embedded['refreshedAt']==meta['refreshedAt']
        assert '>26 Nov 2026</strong>' in fresh
        assert '26 November 2026' in fresh
        assert 'ORIGINAL REVIEW' in fresh and '25 NOV 2026' in fresh
        assert 'contains '+str(len(changed_results))+' result records plus '+str(len(changed_definitions))+' case-definition version rows' in fresh
        last_good=(stage/'SRDC-AIMT-Coverage.html').read_bytes()
        meta['resultCount']+=1
        (stage/'aimt-refresh-metadata.json').write_text(json.dumps(meta),encoding='utf-8')
        failed=subprocess.run([sys.executable,str(stage/'build-aimt-standalone.py')],cwd=stage,capture_output=True,text=True)
        assert failed.returncode!=0 and 'does not match resultCount' in failed.stdout+failed.stderr
        assert (stage/'SRDC-AIMT-Coverage.html').read_bytes()==last_good
        write_data([],[])
        empty=build_bundle()
        assert verify_project_summary(empty,[])=={}
        assert '0 of 0 case versions reviewed' in empty
        assert empty.count('This snapshot has no reviewed case versions for this function.')==2
        empty_metadata=json.loads(re.search(r'<script id="aimt-refresh-metadata-9" type="application/json">(.*?)</script>',empty,re.S)[1])
        assert empty_metadata['resultCount']==0 and empty_metadata['definitionVersionCount']==0
        assert 'contains 0 result records plus 0 case-definition version rows' in empty
    return True

dynamic_staging_verified=verify_dynamic_staged_build()
print(json.dumps({'passed':True,'completeHtml':True,'uniqueIds':len(parsed.ids),'workingAnchorTargets':len(parsed.links),'results':expected_counts['resultCount'],'versions':expected_counts['definitionVersionCount'],'snapshotDate':metadata['snapshotDate'],'dynamicStagedBuild':dynamic_staging_verified,'fragmentPreserved':True,'externalResources':0,'floatingNonmodalAIWindow':True,'singleAIForm':True,'contrastRatios':ratios,'visualBrowserVerified':False}))
