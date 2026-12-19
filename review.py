"""Optional headless review for cron/systemd timer, only applies pre-delegated activation/bidding with --apply-authorized."""
import argparse,json,sys,os
import app,engine as e,optimization as o,assistant as ai
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',required=True,choices=[c['id'] for c in e.clients()]+['all'])
    parser.add_argument('--days',type=int,default=30)
    parser.add_argument('--ai',action='store_true',help='Generate an AI plan (OpenRouter calls may incur cost).')
    parser.add_argument('--apply-authorized',action='store_true',help='Only execute pre-delegated activation or bidding; never budget increases.')
    args=parser.parse_args();failed=False
    if args.apply_authorized and not args.ai:parser.error('--apply-authorized requires --ai')
    for c in e.clients():
        if args.client not in ('all',c['id']):continue
        try:
            if args.ai:
                msg={'role':'user','content':f'Realiza revisión programada de {args.days} días con diagnose_account. Si los datos permiten justificar cambios, guarda un plan de optimización; si no, explica bloqueos. No apliques nada.'}
                result=ai.chat(c,[msg],app.save_plan,lambda c,p:app.save_work(c,'optimization',p),lambda c,d:app.save_work(c,'diagnosis',d,'COMPLETE'))
                result['autonomous']=app.auto_apply(c,result['changes']) if args.apply_authorized and result.get('completion')=='model' else []
                app.add_chat(c,'assistant','[Revisión programada] '+result['answer']+'\n'+json.dumps(result['autonomous'],ensure_ascii=False))
                print(json.dumps({'client':c['id'],'plans':result['changes'],'diagnoses':result['audits'],'autonomous':result['autonomous']},ensure_ascii=False))
            else:
                r=app.save_work(c,'diagnosis',o.diagnosis(c,args.days),'COMPLETE')
                print(json.dumps({'client':c['id'],'diagnosis':r['id'],'errors':list(r['payload']['errors'])},ensure_ascii=False))
        except Exception as ex:
            failed=True;print(json.dumps({'client':c['id'],'error':str(ex)[:500]},ensure_ascii=False),file=sys.stderr)
    return int(failed)
if __name__=='__main__':sys.exit(main())
