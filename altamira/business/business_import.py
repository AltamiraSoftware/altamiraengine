"""Local aggregate CSV importer. Preview first; never calls Google or an AI."""
import argparse
import json
from pathlib import Path
import sys
from altamira.web import app
from altamira.business import business
from altamira.core import engine as e

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',required=True,choices=[c['id'] for c in e.clients()])
    parser.add_argument('--file',required=True,type=Path,help='CSV containing only aggregate daily first-contact cohorts.')
    parser.add_argument('--timezone',required=True,help='IANA timezone used to aggregate the dates, e.g. Europe/Madrid.')
    parser.add_argument('--source',required=True,choices=business.SOURCES)
    parser.add_argument('--commit',metavar='PREVIEW_FINGERPRINT',help='Exact fingerprint of a reviewed preview.')
    parser.add_argument('--reviewed',action='store_true',help='Confirm no identifying data, consolidated and deduplicated cohort counts.')
    args=parser.parse_args()
    if bool(args.commit)!=args.reviewed:parser.error('Use --commit with --reviewed; default is preview only.')
    try:
        # Read at most the allowed CSV size. No secrets go to logs or providers.
        with args.file.open('rb') as f:raw=f.read(250001)
        if len(raw)>250000:raise e.Problem('CSV demasiado grande.')
        payload={'csv':raw.decode('utf-8-sig'),'timezone':args.timezone,'source':args.source}
        c=e.client(args.client)
        if args.commit:
            with app.mutation_lock():
                result=business.commit(app.db,e.client(args.client),{**payload,'fingerprint':args.commit,'reviewed':True})
        else:result=business.preview(app.db,c,payload)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (e.Problem,UnicodeError,OSError) as exc:
        # Do not echo paths or arbitrary raw CSV cells.
        print(str(exc) if isinstance(exc,e.Problem) else 'No se pudo leer el CSV UTF-8.',file=sys.stderr)
        return 1

if __name__=='__main__':sys.exit(main())
