"""Synthetic Google responses for measurement QA. No real account or network."""
import copy

CID = '1111111111'
ACCOUNT = '6000000001'
CONTAINER = '7000000001'
PROPERTY = '123456789'
TEST_WORKSPACE = '9'

CLIENT = {'id': 'daniela', 'name': 'Fixture Daniela', 'domain': 'example.com',
          'ga4_property': PROPERTY, 'gtm_account': ACCOUNT, 'gtm_container': CONTAINER,
          'gtm_test_workspace': TEST_WORKSPACE, 'gtm_test_destination': 'G-ABC123',
          'services': ['Servicio'], 'monthly_cap': 100}

PUBLISHED = {
    'containerVersionId': '5', 'name': 'Versión publicada', 'path': 'accounts/%s/containers/%s/versions/5' % (ACCOUNT, CONTAINER),
    'fingerprint': 'fp-live',
    'tag': [
        {'tagId': '10', 'name': 'GA4 - Config', 'type': 'googtag', 'firingTriggerId': ['1'],
         'parameter': [{'type': 'TEMPLATE', 'key': 'measurementIdOverride', 'value': 'G-ABC123'}]},
        {'tagId': '11', 'name': 'GA4 - page_view', 'type': 'gaawe', 'firingTriggerId': ['1'],
         'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'page_view'}]},
    ],
    'trigger': [
        {'triggerId': '1', 'name': 'Todas las páginas', 'type': 'pageview'},
        {'triggerId': '2', 'name': 'lead_form_success', 'type': 'customEvent',
         'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'lead_form_success'}]},
    ],
    'variable': [
        {'variableId': '20', 'name': 'DLV - form_key', 'type': 'v',
         'parameter': [{'type': 'TEMPLATE', 'key': 'name', 'value': 'PRIVATE-DL-KEY'}]},
        {'variableId': '21', 'name': 'GA4 - Measurement ID', 'type': 'c',
         'parameter': [{'type': 'TEMPLATE', 'key': 'value', 'value': 'G-ABC123'}]},
    ],
}

WORKSPACES = {'workspace': [{'workspaceId': TEST_WORKSPACE, 'name': 'Prueba medición'}]}

EMPTY_WORKSPACE = {'workspaceId': TEST_WORKSPACE, 'name': 'Prueba medición', 'tag': [], 'trigger': [], 'variable': []}

GA4_OBSERVED = {
    'dimensionHeaders': [{'name': 'eventName'}],
    'metricHeaders': [{'name': 'eventCount'}, {'name': 'keyEvents'}],
    'rowCount': 3,
    'rows': [
        {'dimensionValues': [{'value': 'page_view'}], 'metricValues': [{'value': '120'}, {'value': '0'}]},
        {'dimensionValues': [{'value': 'lead_form_success'}], 'metricValues': [{'value': '7'}, {'value': '0'}]},
        {'dimensionValues': [{'value': 'false'}], 'metricValues': [{'value': '3'}, {'value': '0'}]},
    ],
}

GA4_KEY_EVENTS = {'keyEvents': [{'name': 'properties/%s/keyEvents/1' % PROPERTY, 'eventName': 'form_submit',
                                 'countingMethod': 'ONCE_PER_EVENT', 'custom': False}]}

# Admin API v1beta properties.dataStreams: the authoritative Measurement ID source.
GA4_DATA_STREAMS = {'dataStreams': [
    {'name': 'properties/%s/dataStreams/1001' % PROPERTY, 'displayName': 'Web',
     'type': 'WEB_DATA_STREAM',
     'webStreamData': {'measurementId': 'G-ABC123', 'defaultUri': 'https://www.example.com'}},
]}

ADS_ACTIONS = [
    {'conversionAction': {'resourceName': 'customers/%s/conversionActions/99' % CID, 'name': 'form_submit',
                          'status': 'ENABLED', 'primaryForGoal': True, 'category': 'SUBMIT_LEAD_FORM', 'origin': 'WEBSITE'}},
    {'conversionAction': {'resourceName': 'customers/%s/conversionActions/98' % CID, 'name': 'page_view',
                          'status': 'ENABLED', 'primaryForGoal': False, 'category': 'PAGE_VIEW', 'origin': 'WEBSITE'}},
]


def published(event_name='lead_form_success'):
    """Published version; optionally already containing a GA4 event tag for event_name."""
    out = copy.deepcopy(PUBLISHED)
    if event_name:
        out['tag'].append({'tagId': '12', 'name': 'GA4 - ' + event_name, 'type': 'gaawe', 'firingTriggerId': ['2'],
                           'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': event_name}]})
    return out


ENHANCED = {'name': 'properties/%s/dataStreams/1001/enhancedMeasurementSettings',
            'streamEnabled': True, 'scrollsEnabled': True, 'outboundClicksEnabled': True,
            'siteSearchEnabled': False, 'videoEngagementEnabled': True, 'fileDownloadsEnabled': True,
            'pageChangesEnabled': True, 'formInteractionsEnabled': True}

DATA_RETENTION = {'name': 'properties/%s/dataRetentionSettings' % PROPERTY,
                  'eventDataRetention': 'FOURTEEN_MONTHS', 'userDataRetention': 'FOURTEEN_MONTHS',
                  'resetUserDataOnNewActivity': False}

GOOGLE_SIGNALS = {'name': 'properties/%s/googleSignalsSettings' % PROPERTY,
                  'state': 'GOOGLE_SIGNALS_DISABLED', 'consent': 'CONSENT_NOT_REQUIRED'}

CUSTOM_DIMENSIONS = {'customDimensions': [
    {'name': 'properties/%s/customDimensions/1' % PROPERTY, 'displayName': 'Tipo de servicio',
     'parameterName': 'tipo_servicio', 'scope': 'EVENT'},
]}

GOOGLE_ADS_LINKS = {'googleAdsLinks': [
    {'name': 'properties/%s/googleAdsLinks/1' % PROPERTY, 'customerId': CID,
     'adsPersonalizationEnabled': False, 'canManageClients': False},
]}


VERSION_HEADERS = {'containerVersionHeader': [
    {'containerVersionId': '5', 'name': 'Versión publicada', 'numTags': '2', 'numTriggers': '2', 'numVariables': '2'},
    {'containerVersionId': '6', 'name': 'v6', 'numTags': '2', 'numTriggers': '2', 'numVariables': '2'},
]}


def gtm_get(url, *, published_version=None, workspaces=None, workspace=None, streams=None,
            enhanced=None, retention=None, signals=None, dimensions=None, ads_links=None,
            version_headers=None):
    """Dispatch a GET on the GTM/GA4-Admin base URLs to a synthetic response."""
    if 'analyticsadmin.googleapis.com' in url and 'keyEvents' in url:
        return copy.deepcopy(GA4_KEY_EVENTS)
    if 'analyticsadmin.googleapis.com' in url and 'dataStreams' in url and 'enhancedMeasurementSettings' in url:
        return copy.deepcopy(enhanced if enhanced is not None else ENHANCED)
    if 'analyticsadmin.googleapis.com' in url and 'dataStreams' in url:
        return copy.deepcopy(streams if streams is not None else GA4_DATA_STREAMS)
    if 'analyticsadmin.googleapis.com' in url and 'dataRetentionSettings' in url:
        return copy.deepcopy(retention if retention is not None else DATA_RETENTION)
    if 'analyticsadmin.googleapis.com' in url and 'googleSignalsSettings' in url:
        return copy.deepcopy(signals if signals is not None else GOOGLE_SIGNALS)
    if 'analyticsadmin.googleapis.com' in url and 'customDimensions' in url:
        return copy.deepcopy(dimensions if dimensions is not None else CUSTOM_DIMENSIONS)
    if 'analyticsadmin.googleapis.com' in url and 'googleAdsLinks' in url:
        return copy.deepcopy(ads_links if ads_links is not None else GOOGLE_ADS_LINKS)
    if url.endswith('/versions:live'):
        return copy.deepcopy(published_version if published_version is not None else PUBLISHED)
    if '/version_headers' in url:
        return copy.deepcopy(version_headers if version_headers is not None else VERSION_HEADERS)
    if url.endswith('/workspaces'):
        return copy.deepcopy(workspaces if workspaces is not None else WORKSPACES)
    if '/workspaces/' in url:
        ws = workspace if workspace is not None else EMPTY_WORKSPACE
        for key, suffix in (('tag', '/tags'), ('trigger', '/triggers'), ('variable', '/variables')):
            if url.split('?')[0].endswith(suffix):
                return {key: copy.deepcopy(ws.get(key, []))}
        return copy.deepcopy(ws)
    raise AssertionError('Unexpected GET ' + url)


def ga4_request(url, data=None, headers=None, **kwargs):
    if 'runReport' in url:
        return copy.deepcopy(GA4_OBSERVED)
    if url.endswith(':searchStream') and isinstance(data, dict) and 'auto_tagging_enabled' in str(data.get('query', '')):
        return [{'results': [{'customer': {'id': CID, 'autoTaggingEnabled': True}}]}]
    raise AssertionError('Unexpected request ' + url)
