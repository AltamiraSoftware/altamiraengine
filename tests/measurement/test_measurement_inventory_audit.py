"""Negative regressions for measurement inventory evidence limits."""
import copy
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_inventory as mi
from tests.support import measurement_fixtures as fx


class InventoryAudit(unittest.TestCase):
    def test_existing_form_event_and_published_multi_event_trigger(self):
        trigger = {'triggerId':'12', 'type':'customEvent',
                   'event_names':['free_call_form_success','lead_form_success']}
        tag = {'tagId':'13','type':'gaawe','event_name':'form_submit',
               'measurement_id':'G-AAAA','firingTriggerId':['12']}
        published = {'state':'published','tags':[tag],'triggers':[trigger]}
        gtm = {'published':published,'workspaces':{'rows':[{**published,'state':'workspace'}]}}
        ga4 = {'property':'99','stream':{'measurement_id':'G-AAAA'}}
        action = {'resourceName':'customers/1234567890/conversionActions/1',
                  'status':'ENABLED','primaryForGoal':True,'type':'GOOGLE_ANALYTICS_4_CUSTOM',
                  'category':'SUBMIT_LEAD_FORM','ga4_property_id':'99','ga4_event_name':'form_submit'}
        ads = {'customer':'1234567890','rows':[action]}
        event, _ = mi._diagnostic_event(ga4, ads, None)
        self.assertEqual(event, 'form_submit')
        self.assertEqual(mi._diagnostic_event(ga4, ads, 'generate_lead')[0], 'generate_lead')
        self.assertEqual(mi._diagnostic_event(ga4, {**ads, 'truncated':True}, None)[0], 'generate_lead')
        for requested, expected in ((event, 'comprobado'), ('generate_lead', 'pendiente')):
            steps = {s['key']:s for s in mi.diagnostic_chain(gtm,ga4,ads,destination_event=requested)['steps']}
            self.assertEqual(steps['trigger']['state'], 'comprobado')
            self.assertEqual(steps['tag']['state'], expected)
        self.assertEqual(mi.diagnostic_chain(gtm,ga4,ads,destination_event=event)['steps'][3]['state'], 'comprobado')
        self.assertEqual(mi._tag_meta({'type':'googtag','parameter':[{'key':'tagId','value':'G-AAAA'}]}, [])['measurement_id'], 'G-AAAA')

    def test_homonymous_non_ga4_ads_action_cannot_prove_event(self):
        ga4={'property':'99','stream':{'measurement_id':'G-AAAA'},
             'observed':{'status':'rows','rows':[{'event':'generate_lead','eventCount':1}]},
             'key_events':{'rows':[]}}
        ads={'status':'rows','rows':[{'resourceName':'customers/1234567890/conversionActions/1',
             'name':'generate_lead','status':'ENABLED','primaryForGoal':True,'origin':'WEBSITE',
             'type':'WEBPAGE','ga4_property_id':'99','ga4_event_name':'generate_lead'}]}
        steps={x['key']:x for x in mi.diagnostic_chain({},ga4,ads)['steps']}
        self.assertNotEqual(steps['ads_action']['state'],'comprobado')

    def test_ads_identity_requires_own_customer_property_and_event(self):
        ga4={'property':'99','observed':{'status':'rows','rows':[{'event':'generate_lead','eventCount':1}]},
             'key_events':{'rows':[]}}
        action={'resourceName':'customers/1234567890/conversionActions/1','ownerCustomer':'customers/1234567890',
                'name':'anything','status':'ENABLED','primaryForGoal':True,'type':'GOOGLE_ANALYTICS_4_CUSTOM',
                'ga4_property_id':'99','ga4_event_name':'generate_lead'}
        def state(a):
            ads={'status':'rows','customer':'1234567890','rows':[a]}
            return next(x['state'] for x in mi.diagnostic_chain({},ga4,ads)['steps'] if x['key']=='ads_action')
        self.assertEqual(state(action),'comprobado')
        for change in ({'resourceName':'customers/9999999999/conversionActions/1'},
                       {'ownerCustomer':'customers/9999999999'},
                       {'ga4_property_id':'88'}, {'ga4_event_name':'form_submit'}, {'type':'WEBPAGE'}):
            self.assertNotEqual(state({**action,**change}),'comprobado')

    def test_two_base_destinations_are_ambiguous_regardless_of_order(self):
        tag={'tagId':'9','type':'gaawe','name':'lead','event_name':'generate_lead',
             'firingTriggerId':['1'],'paused':False}
        trigger={'triggerId':'1','type':'customEvent','event_name':'lead_form_success'}
        bases=[{'tagId':str(i),'type':'googtag','name':'base'+str(i),'measurement_id':v}
               for i,v in enumerate(('G-AAAA','G-BBBB'),1)]
        for order in (bases,list(reversed(bases))):
            snapshot={'tags':[tag,*order],'triggers':[trigger]}
            self.assertNotEqual(mi.effective_check(snapshot,signal_event='lead_form_success',
                event_name='generate_lead',expected_destination='G-AAAA')['state'],'comprobado')
            chain=mi.diagnostic_chain({'published':{'state':'published',**snapshot}},
                {'property':'99','stream':{'measurement_id':'G-AAAA'},'observed':{'status':'no_rows'},'key_events':{}},
                {'status':'no_rows'})
            self.assertNotEqual(next(x for x in chain['steps'] if x['key']=='destination')['state'],'comprobado')

    def test_unresolved_destinations_never_accredit_event_wiring(self):
        tag = {'tagId':'9', 'type':'gaawe', 'event_name':'generate_lead', 'firingTriggerId':['1']}
        trigger = {'triggerId':'1', 'type':'customEvent', 'event_name':'lead_form_success'}
        known = {'tagId':'2', 'type':'googtag', 'measurement_id':'G-AAAA'}
        unknown = {'tagId':'3', 'type':'googtag', 'parameter':[{'key':'tagId', 'value':'{{Destino}}'}]}
        for bases in ([], [unknown], [known, unknown], [unknown, known]):
            with self.subTest(bases=bases):
                result = mi.effective_check({'tags':[tag, *bases], 'triggers':[trigger]},
                    signal_event='lead_form_success', event_name='generate_lead', expected_destination='G-AAAA')
                self.assertEqual((result['state'], result['destination']), ('pendiente', None))

    def test_ga4_more_than_display_limit_does_not_assert_absence(self):
        raw={'dimensionHeaders':[{'name':'eventName'}],
             'metricHeaders':[{'name':'eventCount'},{'name':'keyEvents'}],
             'rows':[{'dimensionValues':[{'value':'event_'+str(i)}],
                      'metricValues':[{'value':str(100-i)},{'value':'0'}]} for i in range(60)],
             'rowCount':61}
        raw['rows'].append({'dimensionValues':[{'value':'generate_lead'}],
                            'metricValues':[{'value':'1'},{'value':'0'}]})
        with patch.object(e,'request',return_value=raw),patch.object(e,'token',return_value='fake'):
            observed=mi.ga4_observed(fx.CLIENT,30)
        self.assertTrue(observed['possibly_truncated'])
        chain=mi.diagnostic_chain({}, {'property':'99','observed':observed,'key_events':{}}, {'status':'no_rows'})
        self.assertNotEqual(next(x for x in chain['steps'] if x['key']=='observed')['state'],'conflicto')

    def test_gtm_cursor_at_page_cap_is_not_complete(self):
        calls=[0]
        def page(url):
            calls[0]+=1
            return {'tag':[{'tagId':str(calls[0]),'name':'tag'}], 'nextPageToken':'next'+str(calls[0])}
        with patch.object(m,'get',side_effect=page),self.assertRaises(e.Problem):
            mi._list(fx.CLIENT,'accounts/1/containers/2/workspaces/3/tags')
        self.assertEqual(calls[0],20)
