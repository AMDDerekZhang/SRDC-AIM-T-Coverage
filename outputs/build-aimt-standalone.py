import collections
import datetime
import html
import json
import pathlib
import re

from aimt_categories import annotate_row
from aimt_release_summary import release_breakdown, release_groups


def ownership_catalogue(definitions):
    reviewed = []
    for row in definitions:
        review = row.get('stepReview') or {}
        if (review.get('source') == 'definition'
                and all(type(row.get(key)) is int and row[key] >= 0 for key in ('id', 'v', 'r'))
                and type(review.get('stepCount')) is int
                and all(isinstance(review.get(key), list) for key in ('provisioningSteps', 'unownSteps'))):
            reviewed.append((row, review))
    reviewed.sort(key=lambda item: ((item[0].get('name') or '').casefold(), item[0]['id'], item[0]['v'], item[0]['r']))
    result = ['<section class="ownership-catalogue" aria-labelledby="ownership-catalogue-heading">',
              '<h3 id="ownership-catalogue-heading">Catalogue evidence</h3>']
    result.append(f'<p>Across all projects and releases · {len(reviewed):,} of {len(definitions):,} '
                  'case versions reviewed for Provisioning and Unown.</p>')
    for category, field in [('Provisioning', 'provisioningSteps'), ('Unown', 'unownSteps')]:
        items = []
        for row, review in reviewed:
            positions = sorted({pos for pos in review[field] if type(pos) is int and 1 <= pos <= review['stepCount']})
            if not positions:
                continue
            case_id, version, revision = row['id'], row['v'], row['r']
            url = f'https://atm/atm/#/TestCases/{case_id}?V={version}&amp;R={revision}'
            name = html.escape(row.get('name') or f'Case {case_id}')
            steps = ('Step ' if len(positions) == 1 else 'Steps ') + ', '.join(map(str, positions))
            items.append(f'<li><a href="{url}" target="_blank" rel="noopener noreferrer">{name}</a>'
                         f' · Case {case_id}, v{version} r{revision} · {steps}</li>')
        label = category
        if reviewed:
            label += f' · {len(items):,} matching case version' + ('' if len(items) == 1 else 's')
        result.append('<details><summary>' + label + '</summary>')
        if items:
            result.append('<ul>' + ''.join(items) + '</ul>')
        elif reviewed:
            result.append('<p>No matching steps in the reviewed case versions.</p>')
        else:
            result.append('<p>This snapshot has no reviewed case versions for this function.</p>')
        result.append('</details>')
    return ''.join(result) + '</section>'


root=pathlib.Path(__file__).resolve().parent
fragment_path=root/'aimt-space9-ai-explorer.fragment.html'
if not fragment_path.exists():
    raise SystemExit('Build aimt-space9-ai-explorer.fragment.html first.')
fragment=fragment_path.read_text(encoding='utf-8')
if re.search(r'<(?:!doctype|html|head|body)(?:\s|>)',fragment,re.I):
    raise SystemExit('The explorer input must be the ChatGPT fragment, not a standalone document.')
results=json.loads((root/'aimt-space9-execution-results-data.json').read_text(encoding='utf-8'))
definitions=json.loads((root/'aimt-test-cases-filter-data.json').read_text(encoding='utf-8'))
status=collections.Counter(row.get('status') or 'Unknown' for row in results)
projects={row['project'] for row in results if row.get('project') and row['project']!='Unspecified'}
counts={
    'resultCount':len(results),
    'definitionVersionCount':len(definitions),
    'caseCount':len({row['id'] for row in definitions}),
    'planCount':len({(row.get('spaceId',9),row['planId']) for row in results if row.get('planId') not in (None,'')}),
    'namedProjectCount':len(projects),
    'unspecifiedProjectRecords':sum(not row.get('project') or row['project']=='Unspecified' for row in results),
}
metadata_path=root/'aimt-refresh-metadata.json'
metadata=json.loads(metadata_path.read_text(encoding='utf-8')) if metadata_path.exists() else {}
for key,value in counts.items():
    if key in metadata and metadata[key]!=value:
        raise SystemExit('Refresh metadata does not match '+key)
if 'statuses' in metadata and metadata['statuses']!=dict(status):
    raise SystemExit('Refresh metadata does not match status counts.')
refreshed_at=metadata.get('refreshedAt')
if refreshed_at:
    timestamp=datetime.datetime.fromisoformat(refreshed_at.replace('Z','+00:00'))
    if timestamp.tzinfo is None:
        raise SystemExit('Refresh timestamp must include its timezone offset.')
    snapshot_date=timestamp.astimezone(datetime.timezone(datetime.timedelta(hours=8))).date()
else:
    snapshot_date=datetime.date.fromisoformat(metadata.get('snapshotDate') or '2026-11-25')
space_ids=metadata.get('spaceIds') or ([metadata['spaceId']] if metadata.get('spaceId') else sorted({row.get('spaceId',9) for row in results}|{space_id for row in definitions for space_id in (row.get('spaceIds') or [9])}))
public_metadata={'schemaVersion':2,'spaceIds':space_ids,'spaces':metadata.get('spaces',[]),'refreshedAt':refreshed_at,'snapshotDate':snapshot_date.isoformat(),**counts,'statuses':dict(status),'queries':metadata.get('queries',[])}
outcomes=[]
known_statuses=['Passed','Failed','Blocked','Defect','Cancelled','NotApplicable','Pending','Not Started']
status_order=[name for name in known_statuses if status[name]]+sorted(set(status)-set(known_statuses))
for name in status_order:
    slug={'NotApplicable':'not-applicable'}.get(name,re.sub(r'\s+','-',name.lower())) if name in known_statuses else 'unknown'
    label='Not applicable' if name=='NotApplicable' else name
    outcomes.append('<button type="button" class="outcome-button status-{}" data-outcome-filter="{}" aria-label="Filter {} results"><span>{}</span><strong>{:,}</strong></button>'.format(slug,html.escape(name,quote=True),html.escape(label,quote=True),html.escape(label),status[name]))
values={
    '__DASHBOARD_CSS__':(root/'aimt-dashboard.css').read_text(encoding='utf-8'),
    '__EXPLORER_FRAGMENT__':fragment,
    '__RESULT_COUNT__':format(counts['resultCount'],','),
    '__PLAN_COUNT__':format(counts['planCount'],','),
    '__PROJECT_COUNT__':format(counts['namedProjectCount'],','),
    '__UNSPECIFIED_COUNT__':format(counts['unspecifiedProjectRecords'],','),
    '__CASE_COUNT__':format(counts['caseCount'],','),
    '__VERSION_COUNT__':format(counts['definitionVersionCount'],','),
    '__EXCEPTION_COUNT__':format(sum(status[name] for name in ['Failed','Blocked','Defect']),','),
    '__OUTCOME_BUTTONS__':''.join(outcomes),
    '__OWNERSHIP_CATALOGUE__':ownership_catalogue(definitions),
    '__SNAPSHOT_DATE__':str(snapshot_date.day)+' '+snapshot_date.strftime('%b %Y'),
    '__SNAPSHOT_LONG_DATE__':str(snapshot_date.day)+' '+snapshot_date.strftime('%B %Y'),
}
page=(root/'aimt-dashboard-shell.template.html').read_text(encoding='utf-8')
for marker,value in values.items():
    assert marker in page,marker
    page=page.replace(marker,value)
summary_rows=[annotate_row(row) for row in results]
summary=release_breakdown(release_groups(summary_rows,include_provisioning=True),summary_rows)
for script_id,payload in [('aimt-refresh-metadata-9',public_metadata),('aimt-project-summary-data',summary)]:
    if f'id="{script_id}"' in page:
        raise SystemExit(f'The shell must not duplicate the builder-owned {script_id} script.')
    encoded=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    page=page.replace('</head>',f'<script id="{script_id}" type="application/json">{encoded}</script>\n</head>',1)
assert all(marker not in page for marker in values)
assert '\ufffd' not in page
output=root/'SRDC-AIMT-Coverage.html'
output.write_text(page,encoding='utf-8')
print(json.dumps({'output':str(output.resolve()),'bytes':output.stat().st_size,**counts,'snapshotDate':snapshot_date.isoformat(),'refreshedAt':refreshed_at,'standalone':True,'embeddedStyles':True,'externalResources':False}))
