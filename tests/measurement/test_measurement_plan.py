import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement_plan as p

CLIENT = {'id':'fixture','domain':'example.com','ga4_property':'99','gtm_account':'1','gtm_container':'2',
          'gtm_test_workspace':'3','gtm_test_destination':'G-ABCD1234','gsc_site':'sc-domain:example.com'}


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'plans.sqlite3'

    def db(self):
        d = sqlite3.connect(self.path)
        d.row_factory = sqlite3.Row
        return d

    def evidence(self):
        return {'scope':p.scope(CLIENT),'read_at':'2026-01-01T00:00:00Z',
                'inventory':{},'ga4_stream':{'data':{'state':'MATCHED','measurement_id':'G-ABCD1234'}},
                'gsc':{'state':'UNAVAILABLE','data':None}}

    def test_new_client_and_explicit_events(self):
        plan = p.build(CLIENT,['generate_lead','click_whatsapp'],self.evidence())
        self.assertEqual(len(plan['events']),2)
        lead, click = plan['events']
        self.assertTrue(lead['ads_candidate'])
        self.assertFalse(click['ads_candidate'])
        self.assertEqual(lead['signal'],'lead_form_success')
        self.assertEqual(lead['parameters'],[])
        self.assertEqual(lead['runtime'],'NOT_TESTED')
        self.assertIsNone(lead['observed_count'])
        self.assertIsNone(lead['key_event'])

    def test_reject_arbitrary_and_duplicate_events(self):
        for events in ([], ['patient_email'], ['generate_lead','generate_lead'], [None]):
            with self.subTest(events=events), self.assertRaises(e.Problem):
                p.build(CLIENT,events,self.evidence())

    def test_existing_form_submit_requires_review(self):
        ev = self.evidence()
        ev['inventory'] = {'ga4':{'observed':{'rows':[{'event':'form_submit','eventCount':4}]}}}
        row = p.build(CLIENT,['generate_lead'],ev)['events'][0]
        self.assertEqual(row['status'],'REVIEW_EXISTING')
        self.assertEqual(row['existing_alternatives'],['form_submit'])
        self.assertIsNone(row['observed_count'])

    def test_save_is_local_idempotent_and_bound_to_scope(self):
        with patch.object(e,'request',side_effect=AssertionError('network')):
            a = p.save(self.db,CLIENT,['generate_lead'],self.evidence())
            b = p.save(self.db,CLIENT,['generate_lead'],self.evidence())
            self.assertEqual(a['id'],b['id'])
            self.assertEqual(len(p.list_plans(self.db,CLIENT)),1)
            spec = p.event_spec(self.db,CLIENT,a['id'],'generate_lead')
            self.assertEqual(spec['workspace_id'],'3')
            self.assertEqual(spec['signal_event'],'lead_form_success')
            for other in ({**CLIENT,'id':'other'},{**CLIENT,'ga4_property':'98'},{**CLIENT,'domain':'other.com'}):
                with self.assertRaises(e.Problem):
                    p.get(self.db,other,a['id'])

    def test_stream_requires_complete_and_unique_matching_domain(self):
        row = {'stream':'properties/99/dataStreams/7','type':'WEB_DATA_STREAM',
               'default_uri':'https://www.example.com/','measurement_id':'G-ABCD1234'}
        with patch.object(p.m,'data_streams',return_value={'rows':[row],'truncated':False}):
            self.assertEqual(p.web_stream(CLIENT)['state'],'MATCHED')
        with patch.object(p.m,'data_streams',return_value={'rows':[row,row],'truncated':False}):
            self.assertEqual(p.web_stream(CLIENT)['state'],'AMBIGUOUS')
        with patch.object(p.m,'data_streams',return_value={'rows':[row],'truncated':True}), self.assertRaises(e.Problem):
            p.web_stream(CLIENT)

    def test_gsc_only_own_property_and_manual_link(self):
        with patch.object(p.m,'get',side_effect=[{'siteEntry':[{'siteUrl':'sc-domain:example.com','permissionLevel':'siteOwner'},
                                    {'siteUrl':'sc-domain:private.example','permissionLevel':'siteOwner'}]},
                                  {'sitemap':[{'path':'https://example.com/sitemap.xml'}]}]):
            out = p.gsc_discovery(CLIENT)
        self.assertEqual(out['state'],'MATCHED')
        self.assertTrue(out['can_link_as_owner'])
        self.assertEqual(out['native_link'],'UNKNOWN_MANUAL_CHECK')
        self.assertEqual(len(out['properties']),1)
        self.assertEqual(len(out['sitemaps']['data']),1)

    def test_static_page_does_not_export_contact_or_form_values(self):
        raw = b'<form><input value="private@example.com"></form><a href="tel:123456789">call</a><script>dataLayer=[]; var x="GTM-ABCD123";</script>'
        with patch.object(p,'public_fetch',return_value=(200,{},raw)):
            out = p.web_page(CLIENT,'https://example.com/')
        self.assertEqual(out['forms'],1)
        self.assertEqual(out['phone_links'],1)
        self.assertEqual(out['runtime'],'NOT_TESTED')
        self.assertNotIn('private@example.com',str(out))
        self.assertNotIn('123456789',str(out))

    def test_web_redirect_outside_client_rejected(self):
        with patch.object(p,'public_fetch',return_value=(302,{'location':'https://other.example/'},b'')) as fetch:
            with self.assertRaises(e.Problem):
                p.web_page(CLIENT,'https://example.com/')
            self.assertEqual(fetch.call_count,1)
