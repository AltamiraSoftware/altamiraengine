"""Synthetic launch case shared by the evidence -> proposal regressions.

500 imported research rows, one document shared with AI, a saved diagnosis and
one paused Search campaign next to a Video campaign. Ads and the model are
explicit fixtures: no credentials, client data or external request is involved.
"""
import gc
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from altamira.web import app
from altamira.evidence import client_documents as docs
from altamira.core import engine as e
from altamira.ads import optimization as o
from tests.evidence.test_context_integration import SCHEMA

CUSTOMER = '1111111111'
BASE = 'customers/' + CUSTOMER
SEARCH, VIDEO = '90000000101', '90000000202'      # eleven digits, like real Ads IDs
SEARCH_NAME, VIDEO_NAME = 'Infantojuvenil_Prueba', 'Video_Marca_Prueba'
GROUP = BASE + '/adGroups/301'
PROMPT = 'planifica el lanzamiento de Daniela'
DOCUMENT_FACT = 'La primera sesión presencial dura 55 minutos'


def client(**extra):
    return {'id': 'daniela', 'name': 'Daniela Prueba', 'sector': 'Psicología', 'domain': 'example.com',
            'location': 'Madrid', 'services': ['Psicología infantil', 'Psicología adolescentes'],
            'monthly_cap': 200, 'geo_ids': ['1005493'], **extra}


def research_csv(rows=500):
    """An import made before the channel column existed: it lives inside extra."""
    out = ['keyword,volume,cpc,kd,intent,landing,cluster,decision,priority,source,date,extra']
    for i in range(rows):
        channel = ('SEO + Ads', 'SEO', 'Ads')[i % 3]
        extra = json.dumps({'canal_recomendado': channel, 'nota interna': 'NO-EXPONER-' + str(i)}, ensure_ascii=False)
        out.append(','.join(['psicologo infantil prueba ' + str(i), str(10 + i), '1.20', '7', 'commercial', '/infantil',
                             'infantil' if i % 2 else 'adolescentes', 'candidate_review', 'P1' if i % 10 == 0 else 'P2',
                             'Semrush', '2026-12-07', '"' + extra.replace('"', '""') + '"']))
    return '\n'.join(out) + '\n'


class Ads:
    """Answers only the fixed GAQL templates, honouring the campaign filter."""
    def __init__(self):
        self.queries = []
        self.fail = {}
        self.groups = [self._group('301', 'Infantil'), self._group('302', 'Adolescentes')]
        self.keywords = [self._keyword('301', '401', 'psicologo infantil'), self._keyword('301', '402', 'terapia infantil madrid'),
                         self._keyword('302', '403', 'psicologo adolescentes')]
        # 39 rows: the only one that blocks a positive is beyond the first 25.
        self.negatives = [self._negative(str(500 + i), 'empleo prueba ' + str(i)) for i in range(39)]
        self.negatives[33] = self._negative('533', 'terapia infantil')
        self.daily = {SEARCH: (120, 9, 11_000_000, 1), VIDEO: (90000, 700, 480_000_000, 55)}

    @staticmethod
    def _group(ident, name):
        return {'campaign': {'id': SEARCH, 'name': SEARCH_NAME}, 'adGroup': {'id': ident, 'resourceName': BASE + '/adGroups/' + ident, 'name': name, 'status': 'ENABLED', 'type': 'SEARCH_STANDARD', 'cpcBidMicros': '900000'}}

    @staticmethod
    def _keyword(group, ident, text):
        return {'campaign': {'id': SEARCH}, 'adGroup': {'id': group}, 'adGroupCriterion': {'resourceName': BASE + '/adGroupCriteria/' + group + '~' + ident, 'status': 'ENABLED', 'negative': False, 'keyword': {'text': text, 'matchType': 'PHRASE'}, 'effectiveCpcBidMicros': '900000'}}

    @staticmethod
    def _negative(ident, text):
        return {'campaign': {'id': SEARCH}, 'campaignCriterion': {'resourceName': BASE + '/campaignCriteria/' + SEARCH + '~' + ident, 'keyword': {'text': text, 'matchType': 'PHRASE'}}}

    def campaigns(self):
        def item(ident, name, channel, status, daily):
            return {'campaign': {'id': ident, 'resourceName': BASE + '/campaigns/' + ident, 'name': name, 'status': status, 'advertisingChannelType': channel, 'biddingStrategyType': 'MANUAL_CPC', 'networkSettings': {'targetGoogleSearch': True}, 'geoTargetTypeSetting': {'positiveGeoTargetType': 'PRESENCE'}},
                    'campaignBudget': {'resourceName': BASE + '/campaignBudgets/7' + ident[-3:], 'amountMicros': daily, 'explicitlyShared': False}}
        return [item(SEARCH, SEARCH_NAME, 'SEARCH', 'PAUSED', '4000000'), item(VIDEO, VIDEO_NAME, 'VIDEO', 'ENABLED', '2000000')]

    def metrics(self, ident):
        im, cl, cost, conv = self.daily[ident]
        return {'impressions': str(im), 'clicks': str(cl), 'costMicros': str(cost), 'conversions': conv, 'allConversions': conv}

    def query(self, c, gaql, cap=500):
        self.queries.append(gaql)
        source = re.search(r'\sFROM (\w+)', gaql)[1]
        if source in self.fail:
            raise e.Problem(self.fail[source])
        scoped = re.search(r'campaign\.id = (\d+)', gaql) or re.search(r"/campaigns/(\d+)'", gaql)
        only = scoped[1] if scoped else None
        dates = re.findall(r"'(\d{4}-\d\d-\d\d)'", gaql)
        ids = [only] if only else [SEARCH, VIDEO]
        if source == 'campaign' and 'segments.date,' in gaql:
            return [{'campaign': {'id': i}, 'segments': {'date': dates[1]}, 'metrics': self.metrics(i)} for i in ids]
        if source == 'campaign' and 'segments.conversion_action' in gaql:
            return [{'campaign': {'id': i}, 'segments': {'conversionAction': BASE + '/conversionActions/900'}, 'metrics': {'conversions': self.daily[i][3], 'allConversions': self.daily[i][3]}} for i in ids]
        if source == 'campaign':
            rows = [r for r in self.campaigns() if not only or r['campaign']['id'] == only]
            return [{**r, 'metrics': self.metrics(r['campaign']['id'])} for r in rows] if 'metrics.' in gaql else rows
        if source == 'customer_conversion_goal':
            return [{'customerConversionGoal': {'category': 'SUBMIT_LEAD_FORM', 'origin': 'WEBSITE', 'biddable': True}}]
        if source == 'conversion_goal_campaign_config':
            return [{'conversionGoalCampaignConfig': {'campaign': BASE + '/campaigns/' + i, 'goalConfigLevel': 'CUSTOMER'}} for i in ids]
        if source == 'conversion_action':
            return [{'conversionAction': {'id': '900', 'resourceName': BASE + '/conversionActions/900', 'name': 'Solicitud de prueba', 'status': 'ENABLED', 'category': 'SUBMIT_LEAD_FORM', 'origin': 'WEBSITE', 'primaryForGoal': True}}]
        if source == 'customer':
            return [{'customer': {'id': CUSTOMER, 'currencyCode': 'EUR', 'timeZone': 'Europe/Madrid'}, 'metrics': {'impressions': '90120', 'clicks': '709', 'costMicros': '491000000', 'conversions': 56}}]
        rows = {'ad_group': self.groups, 'ad_group_criterion': self.keywords,
                'campaign_criterion': self.negatives if 'KEYWORD' in gaql else [{'campaign': {'id': SEARCH}, 'campaignCriterion': {'type': 'LOCATION', 'location': {'geoTargetConstant': 'geoTargetConstants/1005493'}}}],
                'ad_group_ad': [{'campaign': {'id': SEARCH}, 'adGroup': {'id': '301', 'name': 'Infantil'}, 'adGroupAd': {'resourceName': BASE + '/adGroupAds/301~601', 'status': 'ENABLED', 'adStrength': 'AVERAGE', 'policySummary': {'approvalStatus': 'APPROVED'}, 'ad': {'id': '601', 'finalUrls': ['https://example.com/infantil'], 'responsiveSearchAd': {'headlines': [{'text': 'Servicio infantil'}], 'descriptions': [{'text': 'Información del servicio.'}]}}}}] if 'metrics.' not in gaql else []}.get(source, [])
        return [r for r in rows if not only or r['campaign']['id'] == only]


def reply(text=None, calls=None, **message):
    return {'choices': [{'message': {'content': text, 'tool_calls': calls or [], **message}, 'finish_reason': 'tool_calls' if calls else 'stop'}]}


def call(name, args, ident='call-1'):
    return {'id': ident, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args, ensure_ascii=False)}}


def blocked(text='Contacto paciente@example.invalid sobre la campaña ' + SEARCH + '.'):
    """Reasoning the privacy filter would rewrite, so it can never be replayed."""
    return {'reasoning_details': [{'type': 'reasoning.text', 'text': text, 'format': 'fixture', 'index': 0}]}


def keyword_plan(target=GROUP, text='psicologo infantil chamartin'):
    return {'plan': {'title': 'Ampliar Infantil', 'objective': 'Cubrir demanda local del estudio', 'evaluation': 'Revisar a los 14 días',
                     'actions': [{'type': 'add_keyword', 'target': target, 'text': text, 'match': 'PHRASE', 'reason': 'Clúster infantil del estudio'}]}}


REQUEST = 'Estudia mis servicios y archivos adjuntos. Diseña una campaña Search pausada con anuncios y landing'


def outline(**extra):
    """Structure a model would return: two services, tidy enough to be accepted."""
    return {'name': 'Search Infantil Madrid', 'monthly_budget': 150, 'max_cpc': 1.2, 'landing': 'https://example.com/', 'conversion_goal': 'Solicitud de primera sesión',
            'negatives': ['empleo', 'curso'], 'assumptions': ['La disponibilidad presencial no consta'],
            'groups': [{'name': 'Infantil', 'landing': 'https://example.com/infantil', 'reason': 'Servicio principal del estudio', 'landing_advice': 'Destacar la primera sesión',
                        'keywords': [{'text': 'psicologo infantil madrid', 'match': 'PHRASE'}, {'text': 'psicologo infantil', 'match': 'EXACT'}]},
                       {'name': 'Adolescentes', 'landing': 'https://example.com/adolescentes', 'reason': 'Segundo servicio',
                        'keywords': [{'text': 'psicologo adolescentes madrid', 'match': 'PHRASE'}]}], **extra}


def ads(*groups, headlines=('Psicología infantil', 'Pide tu primera sesión', 'Consulta en Madrid')):
    return {'groups': [{'group': g, 'headlines': list(headlines), 'descriptions': ['Sesiones presenciales con cita previa.', 'Escríbenos y te orientamos.']} for g in groups or (1, 2)]}


def compose(args, **message):
    return reply(calls=[call('compose_campaign' if 'monthly_budget' in args else 'compose_ads', args)], **message)


def cut(text='Diseño incompleto'):
    out = reply(text)
    out['choices'][0]['finish_reason'] = 'length'
    return out


def down(_=None):
    raise e.Problem('Proveedor sin servicio (503).')


class Launch:
    def __init__(self, *, clients=None, research=500, document=True, diagnosis=True, env=None):
        self.stack = ExitStack()
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        root = self.tmp / 'root'
        (root / 'research').mkdir(parents=True)
        (root / 'config').mkdir()
        shutil.copy(e.ROOT / 'config/playbook.md', root / 'config/playbook.md')
        self.ads, self.script, self.sent, self.landings = Ads(), [], [], {}
        self.clients = clients or [client(), {**client(), 'id': 'borja', 'name': 'Otra cuenta'}]
        for ctx in (patch.object(app, 'DB', self.tmp / 'fixture.sqlite3'), patch.object(e, 'ROOT', root),
                    patch.object(e, 'clients', side_effect=lambda: self.clients),
                    patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'false', 'OPENROUTER_API_KEY': 'fixture', 'OPENROUTER_MODEL': 'fixture', 'AI_PROVIDER': '',
                                            'DANIELA_ADS_CUSTOMER_ID': CUSTOMER, 'BORJA_ADS_CUSTOMER_ID': '2222222222', **(env or {})}),
                    patch.object(e, 'query', side_effect=self.ads.query), patch.object(e, 'request', side_effect=self._request),
                    patch.object(o, 'check_landing', side_effect=lambda c, url: {'url': url, 'final_url': url, 'status': self.landings.get(url, 200)})):
            self.stack.enter_context(ctx)
        self.execute = self.stack.enter_context(patch.object(o, 'execute', side_effect=AssertionError('No real mutation')))
        with closing(app.db()) as d, d:
            d.executescript(SCHEMA)
        self.c = self.clients[0]
        if research:
            (root / 'research' / 'daniela.csv').write_text(research_csv(research), encoding='utf-8')
        self.document = docs.add(app.db, self.c, {'title': 'Conclusiones del estudio', 'category': 'strategy', 'shared': True, 'reviewed': True,
                                                  'content': '# Estudio\n' + DOCUMENT_FACT + '. Priorizar psicología infantil en Search; el canal de vídeo queda fuera.\n' + 'Detalle de prueba. ' * 40}) if document else None
        self.diagnosis = app.save_work(self.c, 'diagnosis', {'period': ['2026-11-01', '2026-11-30'], 'previous_period': ['2026-10-02', '2026-10-31'],
                                                             'current': {'clicks': 9, 'cost': 11}, 'previous': None, 'flags': [], 'errors': {}, 'candidates': [], 'lag_days': 3,
                                                             'generated_at': '2026-12-01T00:00:00+00:00', 'data': {}}, 'COMPLETE') if diagnosis else None

    def _request(self, url, data=None, headers=None, *args, **kwargs):
        if 'openrouter' not in url:
            raise e.Problem('Fuente externa no configurada en la prueba.')
        self.sent.append(json.loads(json.dumps(data)))
        step = self.script.pop(0) if self.script else reply('Plan sintético.')
        return step(data) if callable(step) else step

    def chat(self, text, *script, **kwargs):
        self.script[:] = script
        self.sent.clear()
        self.ads.queries.clear()
        result = app.run_chat(self.c, text, **kwargs)
        from altamira.ai import turn_store
        result['stored'] = turn_store.get(app.db, self.c, result['turn_id'])
        return result

    def drafts(self):
        from altamira.ads.proposal_service import ProposalService
        return ProposalService(app.db, self.c).list({'limit': 25})['items']

    def context(self, index=0):
        return '\n'.join(str(m.get('content') or '') for m in self.sent[index]['messages'])

    def close(self):
        self.execute.assert_not_called()
        gc.collect()  # Windows cannot delete a database that is still open.
        self.stack.close()


def trace_view(result):
    """Compact, reproducible trace used to compare revisions."""
    return {'completion': result['completion'], 'tools': [t['tool'] + ':' + t['status'] for t in result['stored']['tools']],
            'drafts': result['changes'] + result['plans'], 'answer': result['answer'][:700]}
