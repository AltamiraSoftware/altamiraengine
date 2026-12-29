import unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.measurement import measurement_admin as admin
from altamira.measurement import measurement_changes as mc

C={'id':'demo','domain':'example.com','ga4_property':'123'}


class AdminTests(unittest.TestCase):
    def test_stream_only_empty_own_domain(self):
        with patch.object(admin.m,'data_streams',return_value={'rows':[],'truncated':False}):
            detail=admin.stream_preview(C,'example.com')
            self.assertEqual(detail['payload']['webStreamData']['defaultUri'],'https://example.com')
            with self.assertRaises(e.Problem):
                admin.stream_preview(C,'other.com')
        with patch.object(admin.m,'data_streams',return_value={'rows':[{}],'truncated':False}):
            with self.assertRaises(e.Problem):
                admin.stream_preview(C,'example.com')

    def test_stream_readback_not_response_only(self):
        detail={'property':'properties/123','payload':{}}
        with patch.object(e,'request',return_value={'name':'properties/123/dataStreams/456'}), patch.object(admin.mp,'web_stream',return_value={'state':'AMBIGUOUS','stream':None,'measurement_id':None}):
            self.assertFalse(admin.execute_stream(C,detail,{})[0])

    def test_rule_fixed_mapping_no_parameters(self):
        body=admin._rule_payload('generate_lead')
        self.assertEqual(body['eventConditions'],[{'field':'eventName','comparisonType':'EQUALS','value':'lead_form_success'}])
        self.assertFalse(body['sourceCopyParameters'])
        with self.assertRaises(e.Problem):
            admin.rule_preview(C,'click_phone')

    def test_existing_rule_blocks(self):
        with patch.object(admin.mp,'web_stream',return_value={'state':'MATCHED','stream':'properties/123/dataStreams/456'}), patch.object(admin,'list_rules',return_value=[{'destinationEvent':'generate_lead'}]):
            with self.assertRaises(e.Problem):
                admin.rule_preview(C,'generate_lead')

    def test_rule_readback_exact(self):
        name='properties/123/dataStreams/456/eventCreateRules/789'
        detail={'stream':'properties/123/dataStreams/456','payload':admin._rule_payload('generate_lead')}
        row={**detail['payload'],'name':name}
        with patch.object(e,'request',return_value={'name':name}),patch.object(admin,'list_rules',return_value=[row]):
            self.assertTrue(admin.execute_rule(C,detail,{})[0])
        with patch.object(e,'request',return_value={'name':name}),patch.object(admin,'list_rules',return_value=[{**row,'sourceCopyParameters':True}]):
            self.assertFalse(admin.execute_rule(C,detail,{})[0])

    def test_existing_approval_flag(self):
        self.assertEqual(mc.KIND_FLAGS['ga4_web_stream'],'ALLOW_MEASUREMENT_WRITE')
        self.assertEqual(mc.KIND_FLAGS['ga4_event_rule'],'ALLOW_MEASUREMENT_WRITE')
