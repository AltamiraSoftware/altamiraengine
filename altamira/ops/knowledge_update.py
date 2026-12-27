"""Check official sources on demand or via local cron; never approves automatically."""
import argparse,json
from altamira.web import app
from altamira.evidence import knowledge
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--check',choices=list(knowledge.CATALOG)+['all'])
if __name__=='__main__':
    a=p.parse_args()
    ids=list(knowledge.CATALOG) if a.check=='all' else [a.check] if a.check else []
    results=[knowledge.check(app.db,k) for k in ids] if ids else knowledge.list_items(app.db)
    print(json.dumps(results,ensure_ascii=False,indent=2))
