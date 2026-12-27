"""Preview or commit an aggregate JSON contract or Supabase view (never raw leads)."""
import argparse,json
from altamira.web import app
from altamira.core import engine as e
from altamira.business import business_sources as s
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--client',required=True);p.add_argument('--file')
    p.add_argument('--start');p.add_argument('--end');p.add_argument('--timezone',default='Europe/Madrid')
    p.add_argument('--commit');p.add_argument('--reviewed',action='store_true')
    a=p.parse_args()
    try:
        with app.mutation_lock():
            c=e.client(a.client)
            data=s.from_file(c,a.file) if a.file else s.supabase(c,a.start,a.end,a.timezone)
            result=s.commit(app.db,c,data,a.commit,a.reviewed) if a.commit else s.preview(app.db,c,data)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except e.Problem as ex:p.exit(1,str(ex)+'\n')
if __name__=='__main__':main()
