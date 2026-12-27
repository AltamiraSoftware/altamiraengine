"""Optional headless review for cron/systemd timer, only applies pre-delegated activation/bidding with --apply-authorized."""
import argparse,json,sys,os
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import assistant as ai
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',required=True,choices=[c['id'] for c in e.clients()]+['all'])
    parser.add_argument('--days',type=int,default=30)
    parser.add_argument('--learning',action='store_true',help='Collect read-only campaign opportunities and matured change comparisons (no model needed).')
    parser.add_argument('--seo',action='store_true',help='Collect read-only SEO snapshots independently of Ads and AI.')
    parser.add_argument('--cro',action='store_true',help='Collect read-only SEO/Search Ads/GA4 evidence by approved service.')
    parser.add_argument('--audit-pages',action='store_true',help='With --cro, inspect static HTML of up to five approved pages.')
    parser.add_argument('--ai',action='store_true',help='Generate an AI plan (OpenRouter calls may incur cost).')
    parser.add_argument('--apply-authorized',action='store_true',help='Only execute pre-delegated activation or bidding; never budget increases.')
    args=parser.parse_args();failed=False
    if args.audit_pages and not args.cro:parser.error('--audit-pages requires --cro')
    if args.apply_authorized and not args.ai:parser.error('--apply-authorized requires --ai')
    for c in e.clients():
        if args.client not in ('all',c['id']):continue
        try:
            learning_result=None;seo_result=None;cro_result=None
            if args.cro:
                if not 1<=args.days<=90:raise e.Problem('Días entre 1 y 90.')
                record=app.cro.scan(app.db,c,7 if args.days<=7 else 14 if args.days<=14 else 28,audit_pages=args.audit_pages)
                cro_result=app.cro.compact(record)
                if record['status']!='COMPLETE':failed=True
                if not args.learning and not args.seo and not args.ai:
                    print(json.dumps({'client':c['id'],'cro':cro_result},ensure_ascii=False))
                    continue
            if args.seo:
                if not 1<=args.days<=90:raise e.Problem('Días entre 1 y 90.')
                record=app.seo_monitor.scan(app.db,c,7 if args.days<=7 else 14 if args.days<=14 else 28)
                seo_result=app.seo_monitor.compact(record)
                if record['status']!='COMPLETE':failed=True
                if not args.learning and not args.ai:
                    print(json.dumps({'client':c['id'],'seo':seo_result,**({'cro':cro_result} if args.cro else {})},ensure_ascii=False))
                    continue
            if args.learning or args.apply_authorized:
                if not 1<=args.days<=90:raise e.Problem('Días entre 1 y 90.')
                scan=app.learning.scan(app.db,c,7 if args.days<=7 else 14 if args.days<=14 else 28)
                learning_result={'id':scan['id'],'status':scan['status'],'opportunities':len(scan['result']['opportunities']),'followups':scan['result']['followups'],'business_comparison':scan.get('business_comparison')}
                if scan['status']!='COMPLETE':failed=True
                if not args.ai:
                    print(json.dumps({'client':c['id'],'learning':learning_result,'seo':seo_result,**({'cro':cro_result} if args.cro else {})},ensure_ascii=False))
                    continue
            if args.ai:
                allow=bool(args.apply_authorized and learning_result and learning_result['status']=='COMPLETE' and (not args.cro or cro_result['status']=='COMPLETE'))
                msg=f'Realiza revisión programada de {args.days} días de las campañas de Google Ads con diagnose_account. Si los datos permiten justificar cambios, guarda propuestas de optimización; si no, explica bloqueos.'
                # Never word an authorized run as read-only: run_chat honours
                # that request and would block the delegated execution too.
                msg+=' '+app.scheduler.DELEGATED_HINT if allow else ' No apliques nada.'
                if args.cro:msg+=' Contrasta el análisis integrado guardado por servicio; distingue hechos e hipótesis.'
                result=app.run_chat(c,msg,apply_authorized=allow,scheduled=True)
                print(json.dumps({'client':c['id'],'plans':result['changes'],'diagnoses':result['audits'],'autonomous':result['autonomous'],'learning':learning_result,'seo':seo_result,**({'cro':cro_result} if args.cro else {})},ensure_ascii=False))
            else:
                r=app.save_work(c,'diagnosis',o.diagnosis(c,args.days),'COMPLETE')
                print(json.dumps({'client':c['id'],'diagnosis':r['id'],'errors':list(r['payload']['errors'])},ensure_ascii=False))
        except Exception as ex:
            failed=True;print(json.dumps({'client':c['id'],'error':str(ex)[:500]},ensure_ascii=False),file=sys.stderr)
    return int(failed)
if __name__=='__main__':sys.exit(main())
