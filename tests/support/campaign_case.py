"""Pilot case shared by the campaign task regressions."""
import unittest

from altamira.ai import tasks
from altamira.web import app
from tests.support import launch_fixture as F

SAVE = F.REQUEST + ', y guarda un borrador'


class Case(unittest.TestCase):
    def setUp(self):
        self.f = F.Launch()
        self.addCleanup(self.f.close)

    def design(self, request=F.REQUEST, outline=None, ads=None):
        return self.f.chat(request, F.compose(outline or F.outline()), F.compose(ads or F.ads()))

    def task(self, states=tuple(tasks.NEXT)):
        return tasks.latest(app.db, self.f.c, states=states)

    def plan(self, ident):
        return app.get_plan(self.f.c, ident)['plan']

    def pending(self):
        return [d for d in self.f.drafts() if d['status'] in ('DRAFT', 'VALIDATED')]
