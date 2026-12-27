"""Local server with the pilot draft and a simulated Google at the last step before the network."""
from contextlib import closing
import json
import urllib.request
from unittest.mock import patch

from altamira.ads import optimization as o
from altamira.core import api_runtime
from altamira.core import engine as e
from altamira.web import app
from tests.evidence import test_context_integration as base
from tests.support import policy_fixture as fx

REAL_REQUEST, REAL_APPLY = e.request, e.apply_remote


class PilotHTTP(base.ContextHTTP):
    def setUp(self):
        super().setUp()
        self.clients[0].update(geo_ids=['100'])
        self.google = fx.Google()
        for p in (patch.object(e, 'request', REAL_REQUEST), patch.object(e, 'apply_remote', REAL_APPLY), patch.object(e, 'token', return_value='fixture'),
                  patch.object(api_runtime, 'reserve', lambda *a, **k: None), patch.object(urllib.request, 'urlopen', self.google),
                  patch.object(o, 'check_landing', return_value={'status': 200}), patch.object(e, 'report', side_effect=self.report)):
            self.stack.enter_context(p)
        plan = {**e.validate_plan(self.clients[0], fx.PLAN), '_context_customer': '1111111111'}
        with closing(app.db()) as d, d:
            d.execute('INSERT INTO plans VALUES(?,?,?,?,?,NULL)', (fx.DRAFT, 'daniela', json.dumps(plan, ensure_ascii=False), 'DRAFT', app.now()))

    def report(self, c, kind, *a):
        return [{'customer': {'currencyCode': 'EUR'}}] if kind == 'account' else []


# Only the server is shared; the base suite runs once, in its own file.
for _name in [n for n in dir(PilotHTTP) if n.startswith('test')]:
    setattr(PilotHTTP, _name, None)
