import argparse
import collections
import json
import pathlib
from aimt_categories import CATEGORY_NAMES, annotate_row, summarize_category_results

root=pathlib.Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('--results',default=str(root/'aimt-space9-execution-results-data.json'))
parser.add_argument('--definitions',default=str(root/'aimt-test-cases-filter-data.json'))
parser.add_argument('--output',default=str(root/'aimt-space9-results-filter.html'))
args=parser.parse_args()
results=json.loads(pathlib.Path(args.results).read_text(encoding='utf-8'))
definitions=json.loads(pathlib.Path(args.definitions).read_text(encoding='utf-8'))
results=[annotate_row(row) for row in results]
definitions=[annotate_row(row) for row in definitions]
assert len({r['id'] for r in results})==len(results),'Duplicate result IDs'
assert len({(r['id'],r.get('v',0)) for r in definitions})==len(definitions),'Duplicate case versions'
fields=['id','caseId','name','v','r','status','project','release','label','planId','planName','instance','configurationId','configuration','date','tester','defects','spaceId','categories','categoryBasis','stepReview']
string_fields={'name','status','project','release','label','planName','instance','configuration','date','tester','defects','categoryBasis'}
strings=[]
string_indices={}
def intern(value):
    if isinstance(value,(dict,list)):
        value=json.dumps(value,ensure_ascii=False,separators=(',',':'))
    elif value is None:
        value=''
    else:
        value=str(value)
    if value not in string_indices:
        string_indices[value]=len(strings)
        strings.append(value)
    return string_indices[value]
packed={'strings':strings,'rows':[[intern(row.get(key)) if key in string_fields else row.get(key) for key in fields] for row in results]}
definition_strings=[]
definition_indices={}
def intern_definition(value):
    if value not in definition_indices:
        definition_indices[value]=len(definition_strings)
        definition_strings.append(value)
    return definition_indices[value]
definition_fields=['id','name','status','v','r','released','tool','feature','spaceIds','categories','categoryBasis','stepReview']
packed_definitions={'strings':definition_strings,'rows':[[intern_definition(row.get(key)) if index in (1,2,6,7,10) else row.get(key) for index,key in enumerate(definition_fields)] for row in definitions]}
def encoded(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
template=(root/'aimt-space9-results-filter.template.html').read_text(encoding='utf-8')
output=template.replace('__AIMT_RESULT_DATA__',encoded(packed)).replace('__AIMT_DEFINITION_DATA__',encoded(packed_definitions))
path=pathlib.Path(args.output)
path.parent.mkdir(parents=True,exist_ok=True)
path.write_text(output,encoding='utf-8')
category_summaries={group['category']:group for group in summarize_category_results(results)}
analysis={
    'method':'All available steps and expected outcomes are evaluated per case revision or result record. Matching step positions and named tools are recorded in stepReview. Additional categories indicated only by a case title are identified separately. Category counts describe case intent across all result statuses.',
    'caseCount':len({row['id'] for row in definitions}),
    'caseVersionCount':len(definitions),
    'resultCount':len(results),
    'spaceIds':sorted({row.get('spaceId',9) for row in results}|{space for row in definitions for space in row.get('spaceIds',[9])}),
    'categories':list(CATEGORY_NAMES),
    'counts':[{'category':category,
               'distinctCases':len({row['id'] for row in definitions if category in row['categories']}),
               'caseVersions':sum(category in row['categories'] for row in definitions),
               'resultRecords':sum(category in row['categories'] for row in results),
               **{key:value for key,value in category_summaries[category].items() if key!='category'}}
              for category in [*CATEGORY_NAMES,'Needs review']],
    'cases':[{key:row.get(key) for key in ['id','v','r','name','spaceIds','categories','categoryBasis','stepReview']} for row in definitions],
    'results':[{key:row.get(key) for key in ['id','caseId','v','r','spaceId','categories','categoryBasis','stepReview']} for row in results],
}
(path.parent/'aimt-case-category-analysis.json').write_text(json.dumps(analysis,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'executions':len(results),'cases':len({r['caseId'] for r in results}),'projects':len({r.get('project') or 'Unspecified' for r in results}),'definitions':len(definitions),'bytes':path.stat().st_size,'under256KiB':path.stat().st_size<=256*1024,'statuses':dict(collections.Counter(r['status'] for r in results))}))
