"""Count actual engine reads with synthetic responses; no Google credentials."""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence import integrated_audit as integrated
from altamira.ads import keyword_guard as kg
from tests.ads.test_optimization import CID, BASE, C, CAM, GROUP, KW, INV, plan, certified
from tests.ads.test_search_actions import AD, C2, fixture, act


class ReadEfficiency(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID,'ALLOW_ADS_WRITE':'true'})
        env.start()
        self.addCleanup(env.stop)

    def test_pause_fresh_validate_execute_verify_three_inventory_reads(self):
        p=act('pause_campaign',CAM)
        before=copy.deepcopy(INV)
        after=copy.deepcopy(INV)
        after['campaign_config'][0]['campaign']['status']='PAUSED'
        with patch.object(o,'read',side_effect=[before['campaign_config'],before['campaign_config'],after['campaign_config']]) as reads, \
             patch.object(e,'ads',return_value={}) as ads, \
             patch.object(e,'report',return_value=[{'customer':{'id':CID,'currencyCode':'EUR'}}]) as account:
            v=o.validate(C,p)
            res=o.execute(C,p,v['fingerprint'])
            self.assertTrue(o.verify(C,p,res)['all_verified'])
        self.assertEqual([x.args[1] for x in reads.call_args_list],['campaign_config']*3)
        self.assertEqual([x.args[2]['validateOnly'] for x in ads.call_args_list],[True,True,False])
        account.assert_called_once()

    def test_pause_ignores_unrelated_inventory_but_not_truncated_campaigns(self):
        p=act('pause_campaign',CAM)
        with patch.object(o,'read',return_value=INV['campaign_config']) as read,patch.object(e,'ads',return_value={}):
            self.assertEqual(o.validate(C,p)['fingerprint'],o.build(C,p,INV)['fingerprint'])
        read.assert_called_once_with(C,'campaign_config')
        with patch.object(o,'read',return_value=INV['campaign_config']*500),patch.object(e,'ads') as ads:
            with self.assertRaisesRegex(e.Problem,'truncado'):o.validate(C,p)
            ads.assert_not_called()

    def test_stale_snapshot_is_never_reused_for_mutation(self):
        p=act('pause_campaign',CAM)
        changed=copy.deepcopy(INV)
        changed['campaign_config'][0]['campaign']['name']='changed remotely'
        with patch.object(o,'read',side_effect=[INV['campaign_config'],changed['campaign_config']]),patch.object(e,'ads',return_value={}) as ads:
            v=o.validate(C,p)
            with self.assertRaisesRegex(e.Problem,'ha cambiado'):o.execute(C,p,v['fingerprint'])
        self.assertEqual([x.args[2]['validateOnly'] for x in ads.call_args_list],[True,True])

    def test_action_dependencies_preserve_operations_and_fingerprints(self):
        cases=[
            ('pause_campaign',CAM,{},'active'),
            ('disable_partners',CAM,{},'active'),
            ('reduce_budget',CAM,{'daily_eur':9},'active'),
            ('increase_budget',CAM,{'daily_eur':11},'active'),
            ('change_bidding',CAM,{'strategy':'MAXIMIZE_CONVERSIONS'},'active'),
            ('pause_keyword',KW,{},'active'),
            ('pause_ad',AD,{},'siblings'),
            ('add_rsa',GROUP,{'landing':'https://example.com/','headlines':['Uno','Dos','Tres'],'descriptions':['Uno','Dos']},'paused'),
            ('add_keyword',GROUP,{'text':'consulta fisio','match':'EXACT'},'paused'),
            ('add_negative',CAM,{'text':'gratis','match':'EXACT'},'paused'),
            ('create_ad_group',CAM,{'name':'Otro','cpc_eur':.5},'paused'),
            ('pause_ad_group',GROUP,{},'active'),
            ('enable_campaign',CAM,{},'ready'),
            ('enable_ad_group',GROUP,{},'ready'),
            ('enable_keyword',KW,{},'paused'),
            ('enable_ad',AD,{},'paused'),
            ('set_group_cpc',GROUP,{'cpc_eur':.8},'paused'),
            ('set_keyword_cpc',KW,{'cpc_eur':.8},'paused'),
            ('set_manual_cpc',CAM,{},'smart'),
            ('add_group_negative',GROUP,{'text':'gratis','match':'EXACT'},'paused')
        ]
        self.assertEqual(set(o.INVENTORY_DEPENDENCIES),{t for t,*_ in cases}|o.aa.TYPES|o.ca.TYPES)
        c=certified({**C2,'monthly_cap':1000})
        for typ,target,kwargs,state in cases:
            with self.subTest(typ=typ):
                inv=fixture()
                if state=='active':
                    inv['campaign_config'][0]['campaign']['status']='ENABLED'
                    inv['groups'][0]['adGroup']['status']='ENABLED'
                    inv['keyword_config'][0]['adGroupCriterion']['status']='ENABLED'
                if state=='ready':
                    inv['ads'][0]['adGroupAd']['status']='ENABLED'
                    inv['keyword_config'][0]['adGroupCriterion']['status']='ENABLED'
                    if typ=='enable_campaign':inv['groups'][0]['adGroup']['status']='ENABLED'
                if state=='siblings':
                    inv['ads'][0]['adGroupAd']['status']='ENABLED'
                    sibling=copy.deepcopy(inv['ads'][0]);sibling['adGroupAd']['resourceName']=BASE+'/adGroupAds/11~22';inv['ads'].append(sibling)
                if state=='smart':inv['campaign_config'][0]['campaign']['biddingStrategyType']='MAXIMIZE_CONVERSIONS'
                p=act(typ,target,**kwargs)
                if typ in o.sa.KEYWORD_TYPES:inv['shared_negatives']={'entries':[]}
                full=o.build(c,p,inv)
                with patch.object(o,'read',side_effect=lambda c,k:inv[k]) as read,patch.object(kg,'read_shared',return_value={'entries':[]}),patch.object(o,'check_landing',return_value={'status':200}),patch.object(e,'ads',return_value={}),patch.object(o.cv,'gate') as gate:
                    selective=o.validate(c,p)
                self.assertEqual(gate.called,typ=='enable_campaign')
                self.assertEqual(selective,full)
                self.assertEqual({x.args[1] for x in read.call_args_list},{'campaign_config',*o.INVENTORY_DEPENDENCIES[typ]})

    def test_measurement_reuses_only_configuration_not_lagged_metrics(self):
        data={'conversions':[],'goals':[],'goal_config':[],'account_goals':[],'conversion_breakdown':[{'old':True}]}
        with patch.object(o,'read',return_value=[]) as read,patch.object(o,'ga4',return_value={}),patch.object(o.measurement_api,'key_events',return_value={}):
            result=o.measurement_audit(C,30,ads_config={'data':data,'generated_at':'t'})
        read.assert_called_once_with(C,'conversion_breakdown',30)
        self.assertEqual(result['data']['conversion_breakdown'],[])
        self.assertEqual(set(result['reused_config']),set(data)-{'conversion_breakdown'})
        view=integrated.measurement_summary(result)
        self.assertEqual(view['reused_config_generated_at'],'t')
        self.assertEqual(view['ads_period'],list(o.date_window(30)))

    def test_preflight_fetches_full_account_campaigns_only(self):
        with patch.object(o,'read',return_value=INV['campaign_config']) as read:
            self.assertEqual(o.inventory(C,act('enable_campaign',CAM),preflight=True)['campaign_config'],INV['campaign_config'])
        read.assert_called_once_with(C,'campaign_config')
        with self.assertRaises(e.Problem):o.inventory(C,act('pause_campaign',CAM),preflight=True)
