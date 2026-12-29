import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement_plan as mp
from altamira.measurement import measurement_provision as p

CLIENT={'id':'fixture','domain':'example.com','ga4_property':'99','gtm_account':'1','gtm_container':'2',
        'gtm_test_workspace':'3','gtm_test_destination':'G-ABCD1234'}
EVENTS=['generate_lead','click_whatsapp']


def record():
    evidence={'scope':mp.scope(CLIENT),'inventory':{},'web':[]}
    return {'id':'local','fingerprint':'plan','plan':mp.build(CLIENT,EVENTS,evidence),'evidence':evidence}


def snapshot():
    return {'workspace':'3','workspace_fingerprint':'workspace','destination':'G-ABCD1234',
            'stream':'properties/99/dataStreams/7','target':{'tag':[],'variable':[],'trigger':[]},
            'live':{'tag':[],'variable':[],'trigger':[]},'other_dirty':[]}


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'runs.sqlite3'

    def db(self):
        d=sqlite3.connect(self.path)
        d.row_factory=sqlite3.Row
        return d

    def test_multi_event_diff_is_ordered_and_safe(self):
        with patch.object(e,'request',side_effect=AssertionError('network')):
            diff=p.build_diff(CLIENT,record(),EVENTS,snapshot())
        self.assertEqual(diff['status'],'DRAFT')
        self.assertEqual([x['entity'] for x in diff['create']],['variable','trigger','trigger','trigger','tag','tag','tag'])
        tags=[x['body'] for x in diff['create'] if x['entity']=='tag']
        self.assertEqual(tags[0]['type'],'googtag')
        self.assertEqual(tags[1]['type'],'gaawe')
        self.assertTrue(all(x['consentSettings']['consentStatus']=='needed' for x in tags))
        self.assertIn('{{AME - GA4 Measurement ID}}',str(tags))
        self.assertNotIn('eventParameters',str(tags))

    def test_base_reuses_and_conflicting_destination_blocks(self):
        s=snapshot()
        base={'tagId':'1','name':'Existing','type':'googtag','parameter':[p._param('tagId','G-ABCD1234')],'firingTriggerId':['1']}
        s['target']['tag']=[base]
        out=p.build_diff(CLIENT,record(),EVENTS,s)
        self.assertEqual(out['status'],'DRAFT')
        self.assertTrue(any(x['key']=='base' for x in out['reuse']))
        base['parameter'][0]['value']='G-OTHER1234'
        self.assertEqual(p.build_diff(CLIENT,record(),EVENTS,s)['status'],'BLOCKED')

    def test_existing_event_wrong_trigger_blocks_not_duplicates(self):
        s=snapshot()
        s['target']['tag']=[{'tagId':'1','name':'Existing','type':'googtag','parameter':[p._param('tagId','G-ABCD1234')],'firingTriggerId':['1']},
                            {'tagId':'2','name':'Event','type':'gaawe','parameter':[p._param('eventName','generate_lead')],'firingTriggerId':['9']}]
        out=p.build_diff(CLIENT,record(),EVENTS,s)
        self.assertEqual(out['status'],'BLOCKED')
        self.assertFalse(any(x['key']=='event:generate_lead' for x in out['create']))

    def test_other_workspace_and_alternatives_block(self):
        s=snapshot()
        s['other_dirty']=['8']
        self.assertEqual(p.build_diff(CLIENT,record(),EVENTS,s)['status'],'BLOCKED')
        r=record()
        r['plan']['events'][0]['existing_alternatives']=['form_submit']
        self.assertEqual(p.build_diff(CLIENT,r,EVENTS,snapshot())['status'],'BLOCKED')

    def test_diff_changes_with_consent_or_inventory(self):
        a=snapshot()
        b=copy.deepcopy(a)
        b['target']['variable']=[{'variableId':'7','type':'c','name':'External','parameter':[p._param('value','other')]}]
        self.assertNotEqual(p.build_diff(CLIENT,record(),EVENTS,a)['fingerprint'],
                            p.build_diff(CLIENT,record(),EVENTS,b)['fingerprint'])

    def test_published_version_change_invalidates_review_even_when_entities_match(self):
        old=snapshot()
        old['live'].update(containerVersionId='10',fingerprint='old-version')
        new=copy.deepcopy(old)
        new['live'].update(containerVersionId='11',fingerprint='new-version')
        self.assertNotEqual(p.build_diff(CLIENT,record(),EVENTS,old)['fingerprint'],
                            p.build_diff(CLIENT,record(),EVENTS,new)['fingerprint'])

    def test_published_version_change_during_apply_requires_review(self):
        old=snapshot()
        old['live'].update(containerVersionId='10',fingerprint='old-version')
        new=copy.deepcopy(old)
        new['live'].update(containerVersionId='11',fingerprint='new-version')
        r=record()
        diff=p.build_diff(CLIENT,r,EVENTS,old)
        remote={}
        counter=[0]
        def post(url,body):
            counter[0]+=1
            entity=next(k for k,(collection,_) in p.TYPES.items() if url.endswith('/'+collection))
            collection,id_field=p.TYPES[entity]
            ident=str(counter[0])
            raw={**copy.deepcopy(body),id_field:ident,'path':p._path(CLIENT,'3')+'/'+collection+'/'+ident}
            remote[url+'/'+ident]=raw
            old['target'][entity].append(raw)
            new['target'][entity].append(copy.deepcopy(raw))
            return raw
        with patch.object(p.mw,'_flag',return_value=True),patch.object(p.control,'require'),patch.object(mp,'get',return_value=r),patch.object(p,'capture',side_effect=[copy.deepcopy(old),new]),patch.object(p.mw,'_gtm_post',side_effect=post),patch.object(p.m,'get',side_effect=lambda url:remote[url]):
            result=p.apply(self.db,CLIENT,'local',EVENTS,fingerprint=diff['fingerprint'],confirm=diff['confirmation'],reviewed=True,signals_reviewed=True,consent_reviewed=True)
        self.assertEqual(result['status'],'REVIEW_REQUIRED')

    def test_apply_requires_flag_review_and_current_diff(self):
        s=snapshot()
        r=record()
        diff=p.build_diff(CLIENT,r,EVENTS,s)
        args=dict(fingerprint=diff['fingerprint'],confirm=diff['confirmation'],reviewed=True,signals_reviewed=True,consent_reviewed=True)
        with patch.object(p.mw,'_gtm_post',side_effect=AssertionError('no write')),patch.object(p.control,'require'),patch.object(mp,'get',return_value=r),patch.object(p,'capture',return_value=s):
            with patch.object(p.mw,'_flag',return_value=False),self.assertRaises(e.Problem):
                p.apply(self.db,CLIENT,'local',EVENTS,**args)
            with patch.object(p.mw,'_flag',return_value=True):
                for change in ({'consent_reviewed':False},{'fingerprint':'stale'},{'confirm':'bad'}):
                    with self.assertRaises(e.Problem):
                        p.apply(self.db,CLIENT,'local',EVENTS,**{**args,**change})

    def test_apply_creates_and_rereads_entities_without_publishing(self):
        s=snapshot()
        r=record()
        diff=p.build_diff(CLIENT,r,EVENTS,s)
        posts=[]
        remote={}
        def post(url,body):
            entity=next(k for k,(collection,_) in p.TYPES.items() if url.endswith('/'+collection))
            collection,id_field=p.TYPES[entity]
            ident=str(len(posts)+1)
            raw={**copy.deepcopy(body),id_field:ident,'path':p._path(CLIENT,'3')+'/'+collection+'/'+ident}
            remote[url+'/'+ident]=raw
            posts.append(url)
            s['target'][entity].append(raw)
            return raw
        with patch.object(p.mw,'_flag',return_value=True),patch.object(p.control,'require'),patch.object(mp,'get',return_value=r),patch.object(p,'capture',side_effect=lambda c:copy.deepcopy(s)),patch.object(p.mw,'_gtm_post',side_effect=post),patch.object(p.m,'get',side_effect=lambda url:remote[url]):
            result=p.apply(self.db,CLIENT,'local',EVENTS,fingerprint=diff['fingerprint'],confirm=diff['confirmation'],reviewed=True,signals_reviewed=True,consent_reviewed=True)
            with self.assertRaises(e.Problem):
                p.apply(self.db,CLIENT,'local',EVENTS,fingerprint=diff['fingerprint'],confirm=diff['confirmation'],reviewed=True,signals_reviewed=True,consent_reviewed=True)
        self.assertEqual(result['status'],'WORKSPACE_CREATED')
        self.assertEqual(len(posts),7)
        self.assertFalse(result['published'])
        self.assertFalse(any('publish' in url for url in posts))
        self.assertEqual(p.runs(self.db,CLIENT)[0]['status'],'WORKSPACE_CREATED')

    def test_uncertain_write_blocks_retry(self):
        s=snapshot()
        r=record()
        diff=p.build_diff(CLIENT,r,EVENTS,s)
        args=dict(fingerprint=diff['fingerprint'],confirm=diff['confirmation'],reviewed=True,signals_reviewed=True,consent_reviewed=True)
        with patch.object(p.mw,'_flag',return_value=True),patch.object(p.control,'require'),patch.object(mp,'get',return_value=r),patch.object(p,'capture',return_value=s),patch.object(p.mw,'_gtm_post',side_effect=TimeoutError()) as post:
            self.assertEqual(p.apply(self.db,CLIENT,'local',EVENTS,**args)['status'],'REVIEW_REQUIRED')
            with self.assertRaises(e.Problem):
                p.apply(self.db,CLIENT,'local',EVENTS,**args)
            self.assertEqual(post.call_count,1)

    def test_quick_preview_uses_empty_body_and_separate_permission(self):
        view={'workspace':'3','fingerprint':'x','blocked':False,'confirmation':'COMPILAR WORKSPACE 3'}
        with patch.object(p.mw,'_flag',return_value=True),patch.object(p.control,'require'),patch.object(p,'inspect_compile',return_value=view),patch.object(e,'token',return_value='fixture'),patch.object(e,'request',return_value={'containerVersion':{'tag':[]},'syncStatus':{},'compilerError':False}) as req:
            out=p.quick_preview(self.db,CLIENT,fingerprint='x',confirm=view['confirmation'],reviewed=True)
        self.assertEqual(out['status'],'COMPILED')
        self.assertEqual(req.call_args.kwargs['method'],'POST')
        self.assertEqual(len(req.call_args.args),1)
        self.assertTrue(req.call_args.args[0].endswith('/workspaces/3:quick_preview'))
        self.assertEqual(out['runtime'],'NOT_TESTED')

    def test_compile_approval_changes_when_published_version_changes(self):
        old=snapshot()
        old['live'].update(containerVersionId='10',fingerprint='old-version')
        new=copy.deepcopy(old)
        new['live'].update(containerVersionId='11',fingerprint='new-version')
        with patch.object(p,'capture',side_effect=[old,new]):
            first=p.inspect_compile(CLIENT)
            second=p.inspect_compile(CLIENT)
        self.assertNotEqual(first['fingerprint'],second['fingerprint'])
