import os
import copy
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from altamira.ops import backup
from altamira.ops import config_backup as cb


class Recovery(unittest.TestCase):
    def setUp(self):
        try:backup.crypto()
        except RuntimeError:self.skipTest('cryptography no disponible')
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.baseline=[{'id':'daniela','name':'Demo','sector':'Psicología','location':'Madrid','services':['Consulta'],'domain':'example.com','monthly_cap':120,'geo_ids':[]}]
        self.current=[{**self.baseline[0],'domain':'example.net','monthly_cap':99,
                       'geo_ids':['1'],'ga4_property':'123','gtm_account':'456','gtm_container':'789',
                       'gsc_site':'sc-domain:example.net','landing_urls':['https://example.net/contacto'],
                       'approved_lead_actions':['customers/1234567890/conversionActions/1'],
                       'verified_measurement':True,'measurement_binding':'never-copy',
                       'strategy_notes':'private-notes','lead_goal':'private-goal','arbitrary_key':'secret-example'}]
        self.env={'DANIELA_ADS_CUSTOMER_ID':'123-456-7890','GOOGLE_ADS_LOGIN_CUSTOMER_ID':'987-654-3210',
                  'GOOGLE_REFRESH_TOKEN':'fake-secret-value','OPENROUTER_API_KEY':'fake-provider-key',
                  'AI_BASE_URL':'https://user:pass@example.com/','ALLOW_ADS_WRITE':'true'}
        self.password='synthetic recovery password'

    def test_config_allowlist_encryption_and_review_directory(self):
        encrypted=self.root/'config.enc';dest=self.root/'review'
        cb.create(encrypted,self.password,current=self.current,baseline=self.baseline,env=lambda key:self.env.get(key,''))
        self.assertTrue(cb.verify(encrypted,self.password,self.baseline))
        if os.name!='nt':self.assertEqual(encrypted.stat().st_mode & 0o777,0o600)  # Windows no tiene modos POSIX
        self.assertNotIn(b'example.net',encrypted.read_bytes())
        with self.assertRaises(Exception):cb.restore(encrypted,self.root/'wrong','incorrect password here',self.baseline)
        self.assertFalse((self.root/'wrong').exists())
        cb.restore(encrypted,dest,self.password,self.baseline)
        text=(dest/'clients.local.json').read_text(encoding='utf-8')+(dest/'.env.restore.example').read_text(encoding='utf-8')
        for value in ('private-notes','private-goal','secret-example','never-copy','fake-secret-value','fake-provider-key','user:pass','ALLOW_ADS_WRITE=true'):
            self.assertNotIn(value,text)
        profile=json.loads((dest/'clients.local.json').read_text(encoding='utf-8'))[0]
        self.assertEqual(profile['monthly_cap'],99)
        self.assertEqual(profile['domain'],'example.net')
        self.assertEqual(profile['approved_lead_actions'],self.current[0]['approved_lead_actions'])
        self.assertFalse(profile['verified_measurement'])
        self.assertIn('DANIELA_ADS_CUSTOMER_ID=1234567890',text)
        self.assertIn('ALLOW_ADS_WRITE=false',text)
        if os.name!='nt':self.assertEqual(dest.stat().st_mode & 0o777,0o700)
        if os.name!='nt':self.assertEqual((dest/'clients.local.json').stat().st_mode & 0o777,0o600)  # Windows no tiene modos POSIX
        with self.assertRaises(FileExistsError):cb.restore(encrypted,dest,self.password,self.baseline)
        with self.assertRaises(FileExistsError):cb.create(encrypted,self.password,current=self.current,baseline=self.baseline,env=lambda key:'')

    def test_config_invalid_foreign_url_never_written(self):
        invalid=copy.deepcopy(self.current);invalid[0]['landing_urls']=['https://other.invalid/private']
        with self.assertRaises(Exception):cb.create(self.root/'bad.enc',self.password,current=invalid,baseline=self.baseline,env=lambda key:'')
        self.assertFalse((self.root/'bad.enc').exists())

    def test_database_restore_is_quarantined_without_changing_original(self):
        source=self.root/'source.sqlite3';dest=self.root/'restored.sqlite3';enc=self.root/'db.enc'
        with closing(sqlite3.connect(source)) as db,db:
            db.executescript("""
              CREATE TABLE auto_grants(status TEXT);
              INSERT INTO auto_grants VALUES('ACTIVE'),('USED');
              CREATE TABLE review_schedules(enabled INTEGER,apply_authorized INTEGER,updated TEXT);
              INSERT INTO review_schedules VALUES(1,1,'OLD');
              CREATE TABLE runtime_control(singleton INTEGER PRIMARY KEY,frozen INTEGER,epoch INTEGER,updated TEXT);
              INSERT INTO runtime_control VALUES(1,0,9,'OLD');
            """)
        backup.create(source,enc,self.password)
        backup.restore(enc,dest,self.password)
        with closing(sqlite3.connect(dest)) as db:
            self.assertEqual(db.execute('SELECT frozen,epoch FROM runtime_control').fetchone(),(1,10))
            self.assertEqual(db.execute('SELECT status FROM auto_grants ORDER BY rowid').fetchall(),[('REVOKED',),('USED',)])
            self.assertEqual(db.execute('SELECT enabled,apply_authorized FROM review_schedules').fetchone(),(0,0))
        with closing(sqlite3.connect(source)) as db:
            self.assertEqual(db.execute('SELECT frozen,epoch FROM runtime_control').fetchone(),(0,9))
            self.assertEqual(db.execute('SELECT status FROM auto_grants ORDER BY rowid').fetchone(),('ACTIVE',))
        self.assertTrue(backup.verify(enc,self.password))
