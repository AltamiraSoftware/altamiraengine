"""Rich Search asset actions: synthetic data, no actual Google requests."""
import os,unittest
from datetime import date,timedelta
from unittest.mock import patch
from altamira.ads import ad_actions as aa, asset_extensions as ext
from altamira.core import engine as e
from altamira.ai import assistant
from tests.ads.test_ad_actions import inventory,build,URL,APPROVED,ASSET,CAM,GROUP,BASE,CID,C2

def offers():
    return [{'header':f'Servicio {i}','description':'Atención profesional','amount_eur':25+i,'landing':URL} for i in range(3)]
def promo():
    return {'asset_type':'PROMOTION','language_code':'es','promotion_target':'Servicio real','landing':URL,'discount_percent':15,'start_date':date.today().isoformat(),'end_date':(date.today()+timedelta(days=14)).isoformat()}

class AssetExtensionTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID,'BORJA_ADS_BUSINESS_PHONE':'912345678'})
        env.start();self.addCleanup(env.stop)
    def test_catalog_schema_types_and_location_read_only(self):
        for kind in ('CALL','PRICE','PROMOTION','IMAGE'):
            self.assertIn(kind,aa.ASSET_TYPES)
            self.assertIn(kind,aa.QUERY['asset_catalog'])
        self.assertIn('AD_IMAGE',aa.QUERY['group_assets'])
        for k,q in ext.LOCATION_QUERY.items():
            self.assertIn(k,assistant.DETAIL_KINDS);self.assertTrue(q.startswith('SELECT '));self.assertIn('LIMIT 500',q)
            self.assertNotIn(k,aa.TYPES)
        self.assertEqual(set(assistant.ACTION_SCHEMA['properties']['actions']['items']['properties']['asset_type']['enum']),set(aa.ASSET_TYPES))
    def test_call_uses_only_operator_config_and_disables_conversion(self):
        out=build('create_asset_link',CAM,asset_type='CALL')
        self.assertEqual(out['operations'][0]['assetOperation']['create']['callAsset'],{'countryCode':'ES','phoneNumber':'912345678','callConversionReportingState':'DISABLED'})
        self.assertEqual(out['operations'][1]['campaignAssetOperation']['create']['status'],'PAUSED')
        with self.assertRaises(e.Problem):build('create_asset_link',CAM,asset_type='CALL',phone_number='999999999')
        with patch.dict(os.environ,{'BORJA_ADS_BUSINESS_PHONE':''}):
            with self.assertRaises(e.Problem):build('create_asset_link',CAM,asset_type='CALL')
    def test_prices_and_destinations(self):
        args={'asset_type':'PRICE','language_code':'es','price_type':'SERVICES','offerings':offers()}
        out=build('create_asset_link',GROUP,**args)
        p=out['operations'][0]['assetOperation']['create']['priceAsset']
        self.assertEqual(len(p['priceOfferings']),3)
        self.assertEqual(p['priceOfferings'][0]['price'],{'amountMicros':'25000000','currencyCode':'EUR'})
        self.assertEqual(p['priceOfferings'][0]['finalUrl'],URL)
        for items in (offers()[:2],offers()+[offers()[0]], [{**x,'landing':'https://evil.example/'} for x in offers()], [{**x,'amount_eur':0} for x in offers()],[{**x,'amount_eur':25.555} for x in offers()]):
            with self.assertRaises(e.Problem):build('create_asset_link',GROUP,**{**args,'offerings':items})
    def test_promotion_discount_micros_and_validity(self):
        args=promo()
        p=build('create_asset_link',CAM,**args)['operations'][0]['assetOperation']['create']['promotionAsset']
        self.assertEqual(p['percentOff'],'150000')
        self.assertEqual(p['redemptionEndDate'],args['end_date'])
        for changed in ({'discount_percent':150},{'discount_eur':10},{'end_date':'2020-01-01'},{'landing':'https://evil.example/'}):
            with self.assertRaises(e.Problem):build('create_asset_link',CAM,**{**args,**changed})
        del args['discount_percent'];args['discount_eur']=12.5
        p=build('create_asset_link',CAM,**args)['operations'][0]['assetOperation']['create']['promotionAsset']
        self.assertEqual(p['moneyAmountOff'],{'amountMicros':'12500000','currencyCode':'EUR'})
    def test_image_existing_and_field_mapping(self):
        inv=inventory()
        inv['asset_catalog'][0]['asset']={'resourceName':ASSET,'type':'IMAGE','source':'ADVERTISER','policySummary':APPROVED,'imageAsset':{'fileSize':'12345','mimeType':'IMAGE_JPEG','fullSize':{'widthPixels':'1200','heightPixels':'1200','url':'https://example.invalid/adimage'}}}
        inv['campaign_assets']=[]
        out=build('link_asset',CAM,inv=inv,asset_type='IMAGE',asset_resource=ASSET)
        op=out['operations'][0]['campaignAssetOperation']['create'];self.assertEqual(op['fieldType'],'AD_IMAGE');self.assertEqual(op['status'],'PAUSED')
        rn=CAM.replace('/campaigns/','/campaignAssets/')+'~90~AD_IMAGE'
        inv['campaign_assets']=[{'campaign':{'id':'10'},'campaignAsset':{'resourceName':rn,'asset':ASSET,'status':'PAUSED','fieldType':'AD_IMAGE','source':'ADVERTISER'}}]
        response={'mutateOperationResponses':[{'campaignAssetResult':{'resourceName':rn}}]}
        self.assertTrue(aa.verify(C2,{'target':CAM,'type':'link_asset','asset_type':'IMAGE','asset_resource':ASSET},inv,response,out['diff'][0]))
        inv['asset_catalog'][0]['asset']['imageAsset']['fullSize']['widthPixels']='20'
        with self.assertRaises(e.Problem):build('link_asset',GROUP,inv=inv,asset_type='IMAGE',asset_resource=ASSET)
        with self.assertRaises(e.Problem):build('create_asset_link',CAM,asset_type='IMAGE')
    def test_creation_post_state_exact_and_mismatch(self):
        for args in ({'asset_type':'CALL'},{'asset_type':'PRICE','language_code':'es','price_type':'SERVICES','offerings':offers()},promo()):
            with self.subTest(kind=args['asset_type']):
                inv=inventory();out=build('create_asset_link',CAM,inv=inv,**args)
                rn=BASE+'/assets/91';kind=args['asset_type'];link=CAM.replace('/campaigns/','/campaignAssets/')+'~91~'+kind
                payload=out['operations'][0]['assetOperation']['create']
                inv['asset_catalog'].append({'asset':{**payload,'resourceName':rn,'type':kind}})
                inv['campaign_assets'].append({'campaign':{'id':'10'},'campaignAsset':{'resourceName':link,'asset':rn,'status':'PAUSED','fieldType':kind,'source':'ADVERTISER'}})
                response={'mutateOperationResponses':[{'assetResult':{'resourceName':rn}},{'campaignAssetResult':{'resourceName':link}}]}
                a={'type':'create_asset_link','target':CAM,**args}
                self.assertTrue(aa.verify(C2,a,inv,response,out['diff'][0]))
                inv['campaign_assets'][-1]['campaignAsset']['status']='ENABLED'
                self.assertFalse(aa.verify(C2,a,inv,response,out['diff'][0]))
