"""Importación de estudios: el límite de texto debe admitir exports reales.

Prueba negativa del comportamiento anterior: un CSV de ~1,2 MB con menos de
3.000 filas (el tope analítico) se rechazaba con «400 KB de texto máximo».
"""
from contextlib import closing
import http.client
import json
import os
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from altamira.web import app
from altamira.core import engine as e
from tests.evidence.test_context_integration import SCHEMA


def study_csv(rows, filler='x' * 200):
    lines = ['Keyword,Search Volume,CPC,Keyword Difficulty,Intent,URL']
    for i in range(rows):
        lines.append('keyword de prueba %d,320,1.20,34,Informational,'
                     'https://example.com/servicio/%d/%s' % (i, i, filler))
    return '\n'.join(lines)


class Harness(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.tmp = tempfile.TemporaryDirectory()
        self.stack.enter_context(self.tmp)
        self.data = Path(self.tmp.name) / 'data'
        self.data.mkdir()
        self.stack.enter_context(patch.object(app, 'DB', Path(self.tmp.name) / 'fixture.sqlite3'))
        self.stack.enter_context(patch.object(app, 'ROOT', self.data))
        with closing(app.db()) as d,d:
            d.executescript(SCHEMA)
        self.clients = [{'id': 'daniela', 'name': 'Fixture daniela', 'sector': 'Coaching',
                         'domain': 'example.com', 'location': 'Madrid',
                         'services': ['Servicio de prueba'], 'monthly_cap': 100, 'geo_ids': []}]
        self.stack.enter_context(patch.object(e, 'clients', return_value=self.clients))
        self.stack.enter_context(patch.dict(os.environ, {
            'ALLOW_ADS_WRITE': 'false', 'DANIELA_ADS_CUSTOMER_ID': '1111111111'}))
        self.stack.enter_context(patch.object(e, 'request',
                                             side_effect=AssertionError('Sin peticiones externas')))
        self.server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.port = self.server.server_address[1]
        self.stack.enter_context(patch.object(app, 'HOSTS', {'127.0.0.1:%d' % self.port}))
        self.stack.enter_context(patch.object(app, 'ORIGINS', {'http://127.0.0.1:%d' % self.port}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.stack.close()

    def req(self, path, body):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        headers = {'Origin': next(iter(app.ORIGINS)), 'X-Local-Token': app.SESSION}
        connection.request('POST', path, json.dumps({'client': 'daniela', **body}), headers)
        result = connection.getresponse()
        payload = json.loads(result.read())
        connection.close()
        return result.status, payload


class ResearchImportLimit(Harness):
    def test_a_large_study_under_the_row_cap_is_accepted(self):
        raw = study_csv(3000)
        self.assertGreater(len(raw), 400000)          # supera el límite antiguo
        self.assertLess(len(raw), e.RESEARCH_MAX_CHARS)
        status, data = self.req('/api/research/import', {'csv': raw, 'filename': 'semrush.csv'})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['rows'], 3000)
        self.assertTrue((self.data / 'research' / 'daniela.csv').exists())

    def test_preview_of_a_large_study_works_without_writing(self):
        raw = study_csv(2000)
        self.assertGreater(len(raw), 400000)
        status, data = self.req('/api/research/import', {'csv': raw, 'preview': True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['rows'], 2000)
        self.assertFalse((self.data / 'research').exists())

    def test_text_over_the_new_limit_is_rejected_with_the_real_size(self):
        raw = 'Keyword\n' + 'x' * (e.RESEARCH_MAX_CHARS + 1)
        status, data = self.req('/api/research/import', {'csv': raw})
        self.assertEqual(status, 400)
        self.assertIn(str(e.RESEARCH_MAX_CHARS // (1024 * 1024)) + ' MB', data['error'])

    def test_the_row_cap_still_bounds_the_analysis(self):
        status, data = self.req('/api/research/import', {'csv': study_csv(3001)})
        self.assertEqual(status, 400)
        self.assertIn('3.000 filas', data['error'])

    def test_the_default_body_cap_still_protects_other_routes(self):
        # Solo /api/research/import y /api/documents/extract amplían el tope.
        status, data = self.req('/api/detail', {'kind': 'k' * 600000})
        self.assertEqual(status, 400)
        self.assertIn('Petición demasiado grande', data['error'])

    def test_empty_study_is_still_rejected(self):
        status, data = self.req('/api/research/import', {'csv': '   '})
        self.assertEqual(status, 400)
        self.assertIn('Estudio vacío', data['error'])


if __name__ == '__main__':
    unittest.main()
