"""Additional Search asset contracts (v26). Values are explicit, not inferred."""
from datetime import date
from decimal import Decimal
import re
from altamira.core import engine as e

TYPES={'IMAGE':'imageAsset','CALL':'callAsset','PRICE':'priceAsset','PROMOTION':'promotionAsset'}
FIELDS={'price_type','price_qualifier','language_code','offerings','promotion_target','discount_percent','discount_eur','start_date','end_date'}
PRICE_TYPES={'BRANDS','EVENTS','LOCATIONS','NEIGHBORHOODS','PRODUCT_CATEGORIES','PRODUCT_TIERS','SERVICE_CATEGORIES','SERVICE_TIERS','SERVICES'}
QUALIFIERS={'UNSPECIFIED','FROM','UP_TO','AVERAGE'}
UNITS={'UNSPECIFIED','PER_HOUR','PER_DAY','PER_WEEK','PER_MONTH','PER_NIGHT','PER_YEAR'}
EXTRA_FIELDS={
 'image_asset':('file_size','mime_type','full_size.width_pixels','full_size.height_pixels','full_size.url'),
 'call_asset':('country_code','phone_number','call_conversion_action','call_conversion_reporting_state','ad_schedule_targets'),
 'price_asset':('type','language_code','price_qualifier','price_offerings'),
 'promotion_asset':('promotion_target','language_code','percent_off','money_amount_off.amount_micros','money_amount_off.currency_code','discount_modifier','occasion','promotion_code','orders_over_amount.amount_micros','orders_over_amount.currency_code','redemption_start_date','redemption_end_date','start_date','end_date','terms_and_conditions_text','terms_and_conditions_uri','ad_schedule_targets','promotion_barcode_info.barcode_content','promotion_barcode_info.type','promotion_qr_code_info.qr_code_content','external_redeem_info.code_source','external_redeem_info.code_type'),
}
ASSET_FIELDS=', '.join('asset.'+kind+'.'+field for kind,fields in EXTRA_FIELDS.items() for field in fields)
# Only select location sets and their associations. Do not query Business Profile credentials.
LOCATION_TYPES="(LOCATION_SYNC, BUSINESS_PROFILE_DYNAMIC_LOCATION_GROUP, CHAIN_DYNAMIC_LOCATION_GROUP, STATIC_LOCATION_GROUP)"
LOCATION_FILTER="asset_set.type IN "+LOCATION_TYPES
LOCATION_QUERY={
 'location_assets':'SELECT asset.resource_name, asset.id, asset.type, asset.location_asset.place_id, asset.location_asset.location_ownership_type FROM asset WHERE asset.type = LOCATION LIMIT 500',
 'location_asset_sets':f'SELECT asset_set.resource_name, asset_set.name, asset_set.type, asset_set.status FROM asset_set WHERE {LOCATION_FILTER} LIMIT 500',
 'location_customer_sets':f'SELECT asset_set.type, customer_asset_set.resource_name, customer_asset_set.asset_set, customer_asset_set.status FROM customer_asset_set WHERE {LOCATION_FILTER} LIMIT 500',
 'location_campaign_sets':f'SELECT campaign.id, asset_set.type, campaign_asset_set.resource_name, campaign_asset_set.campaign, campaign_asset_set.asset_set, campaign_asset_set.status FROM campaign_asset_set WHERE {LOCATION_FILTER} LIMIT 500',
 'location_group_sets':f'SELECT campaign.id, ad_group.id, asset_set.type, ad_group_asset_set.resource_name, ad_group_asset_set.ad_group, ad_group_asset_set.asset_set, ad_group_asset_set.status FROM ad_group_asset_set WHERE {LOCATION_FILTER} LIMIT 500',
 'location_set_members':f'SELECT asset_set.type, asset_set_asset.resource_name, asset_set_asset.asset_set, asset_set_asset.asset, asset_set_asset.status FROM asset_set_asset WHERE {LOCATION_FILTER} AND asset.type = LOCATION LIMIT 500',
}
LOCATION_SCOPED={'location_campaign_sets','location_group_sets','location_asset_performance'}
def enum(value,allowed,label):
    if not isinstance(value,str) or value not in allowed:raise e.Problem(label+' no válido.')
    return value
def amount(v,label):
    n=e.money(v,label)
    if n!=n.quantize(Decimal('.01')):raise e.Problem(label+' admite hasta dos decimales.')
    return format(n,'.2f')
def money(v):return {'amountMicros':str(int(Decimal(v)*1000000)),'currencyCode':'EUR'}
def phone(c):
    # Operator-controlled configuration, not model supplied or public-page scraping.
    p=e.env(c['id'].upper()+'_ADS_BUSINESS_PHONE')
    if not re.fullmatch(r'[6789][0-9]{8}',p):raise e.Problem('Configura el teléfono comercial español autorizado del cliente (9 cifras) en '+c['id'].upper()+'_ADS_BUSINESS_PHONE.')
    return p
def language(v):
    if not isinstance(v,str) or not re.fullmatch(r'[a-z]{2}(?:-[A-Z]{2})?',v):raise e.Problem('Idioma BCP 47 explícito, p. ej. es o es-ES.')
    return v
def dates(start,end):
    try:
        if not all(isinstance(v,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',v) for v in (start,end)):raise ValueError()
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        if b<a or b<date.today():raise ValueError()
    except ValueError:raise e.Problem('Promoción: fechas ISO explícitas, ordenadas y no caducadas.') from None
    return start,end
def normalize(c,a,r,landing):
    kind=r['asset_type']
    if kind=='IMAGE':raise e.Problem('Las imágenes se reutilizan por ID de asset existente; no se aceptan rutas, bytes ni URLs remotas.')
    if kind=='CALL':
        phone(c)
        return set()
    r['language_code']=language(a.get('language_code'))
    expected={'language_code'}
    if kind=='PRICE':
        r['price_type']=enum(a.get('price_type'),PRICE_TYPES,'Tipo de precio')
        r['price_qualifier']=enum(a.get('price_qualifier','UNSPECIFIED'),QUALIFIERS,'Calificador')
        items=a.get('offerings')
        if not isinstance(items,list) or not 3<=len(items)<=8:raise e.Problem('Precios: se requieren 3–8 ofertas reales.')
        out=[]
        for item in items:
            if not isinstance(item,dict) or set(item)-{'header','description','amount_eur','landing','unit'} or not {'header','description','amount_eur','landing'}<=set(item):raise e.Problem('Oferta: cabecera, descripción, importe EUR, landing y unidad opcional.')
            out.append({'header':e.txt(item['header'],25,'Cabecera'), 'description':e.txt(item['description'],25,'Descripción'), 'amount_eur':amount(item['amount_eur'],'Precio'), 'landing':landing(c,item['landing']), 'unit':enum(item.get('unit','UNSPECIFIED'),UNITS,'Unidad')})
        if len({x['header'].casefold() for x in out})!=len(out):raise e.Problem('Cabeceras de precio duplicadas.')
        r['offerings']=out
        return expected|{'price_type','offerings'}|({'price_qualifier'} if 'price_qualifier' in a else set())
    r['promotion_target']=e.txt(a.get('promotion_target'),20,'Oferta promocional')
    r['landing']=landing(c,a.get('landing'))
    r['start_date'],r['end_date']=dates(a.get('start_date'),a.get('end_date'))
    discounts=set(a)&{'discount_percent','discount_eur'}
    if len(discounts)!=1:raise e.Problem('Indica exactamente un descuento porcentual o fijo EUR.')
    key=next(iter(discounts));r[key]=amount(a[key],'Descuento')
    if key=='discount_percent' and Decimal(r[key])>=100:raise e.Problem('Descuento porcentual debe ser inferior al 100%.')
    return expected|{'promotion_target','landing','start_date','end_date'}|discounts
def content(c,a):
    t=a['asset_type']
    if t=='CALL':return {'type':t,'callAsset':{'countryCode':'ES','phoneNumber':phone(c),'callConversionReportingState':'DISABLED'}}
    if t=='PRICE':
        return {'type':t,'priceAsset':{'type':a['price_type'],'languageCode':a['language_code'],'priceQualifier':a['price_qualifier'],'priceOfferings':[{'header':x['header'],'description':x['description'],'price':money(x['amount_eur']),'finalUrl':x['landing'],'unit':x['unit']} for x in a['offerings']]}}
    start,end=dates(a['start_date'],a['end_date'])
    return {'type':t,'finalUrls':[a['landing']],'promotionAsset':{'promotionTarget':a['promotion_target'],'languageCode':a['language_code'],'startDate':start,'endDate':end,'redemptionStartDate':start,'redemptionEndDate':end,**({'percentOff':str(int(Decimal(a['discount_percent'])*10000))} if 'discount_percent' in a else {'moneyAmountOff':money(a['discount_eur'])})}}
def canonical(asset):
    """Preserve selected fields and normalize absent proto enum defaults and int64."""
    from copy import deepcopy
    t=asset['type'];key=TYPES[t];obj=deepcopy(asset.get(key,{}))
    if t=='PRICE':
        obj.setdefault('priceQualifier','UNSPECIFIED')
        for x in obj.get('priceOfferings',[]):
            x.setdefault('unit','UNSPECIFIED')
            if 'amountMicros' in x.get('price',{}):x['price']['amountMicros']=str(x['price']['amountMicros'])
    if t=='PROMOTION':
        for k in ('discountModifier','occasion'):
            if obj.get(k)=='UNSPECIFIED':obj.pop(k)
        if 'percentOff' in obj:obj['percentOff']=str(obj['percentOff'])
        for k in ('moneyAmountOff','ordersOverAmount'):
            if 'amountMicros' in obj.get(k,{}):obj[k]['amountMicros']=str(obj[k]['amountMicros'])
    return {'type':t,key:obj,**({'finalUrls':asset.get('finalUrls',[])} if t=='PROMOTION' else {}),**({'finalMobileUrls':asset['finalMobileUrls']} if asset.get('finalMobileUrls') else {})}
def urls(c,asset):
    t=asset.get('type')
    if t=='CALL':
        call=asset.get('callAsset',{})
        if call.get('countryCode')!='ES' or re.sub(r'[ ()-]','',str(call.get('phoneNumber',''))) != phone(c):raise e.Problem('Teléfono de llamada no coincide con el teléfono comercial autorizado.')
        if call.get('callConversionReportingState')!='DISABLED' or call.get('callConversionAction'):raise e.Problem('Recurso de llamada con seguimiento de conversiones no autorizado.')
    if t=='IMAGE':
        im=asset.get('imageAsset',{});size=im.get('fullSize',{})
        try:
            w,h=int(size['widthPixels']),int(size['heightPixels'])
            if im['mimeType'] not in ('IMAGE_JPEG','IMAGE_PNG') or not 0<int(im['fileSize'])<=5120*1024 or not ((w==h and w>=300) or (w>=600 and h>=314 and abs(w/h-1.91)<.025)):raise ValueError()
        except (ValueError,TypeError,KeyError,ZeroDivisionError):raise e.Problem('Imagen existente sin especificaciones Search verificables.') from None
    if t=='PRICE':
        items=asset.get('priceAsset',{}).get('priceOfferings',[])
        if not 3<=len(items)<=8 or any(not x.get('finalUrl') or x.get('price',{}).get('currencyCode')!='EUR' for x in items):raise e.Problem('Ofertas existentes incompletas o moneda distinta de EUR.')
        return [v for x in items for v in (x['finalUrl'],x.get('finalMobileUrl')) if v]
    if t=='PROMOTION':
        p=asset.get('promotionAsset',{})
        if any(p.get(k) for k in ('promotionBarcodeInfo','promotionQrCodeInfo','externalRedeemInfo')):raise e.Problem('Promoción con canje externo o código de barras/QR fuera del contrato de esta fase.')
        dates(p.get('startDate'),p.get('endDate'))
        dates(p.get('redemptionStartDate'),p.get('redemptionEndDate'))
        if not asset.get('finalUrls'):raise e.Problem('Promoción sin destino.')
        if p.get('moneyAmountOff') and p['moneyAmountOff'].get('currencyCode')!='EUR':raise e.Problem('Promoción no expresada en EUR.')
        return [p['termsAndConditionsUri']] if p.get('termsAndConditionsUri') else []
    return []
