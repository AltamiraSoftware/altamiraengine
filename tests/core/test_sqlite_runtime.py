"""Concurrency, connection lifetime and encrypted WAL snapshot regression."""
import sqlite3,tempfile,threading,unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from altamira.web import app
from altamira.ops import backup
from altamira.ai import jobs
from altamira.measurement import measurement_changes as mc

class SQLiteRuntime(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        p=patch.object(app,'DB',self.root/'fixture.sqlite3')
        p.start();self.addCleanup(p.stop)
        with closing(app.db()) as d,d:
            d.executescript('CREATE TABLE entries(value INTEGER NOT NULL);CREATE TABLE audit(id INTEGER PRIMARY KEY,client TEXT,action TEXT,detail TEXT,created TEXT);')

    def test_connections_close_even_on_exception(self):
        original=app.db
        opened=[]
        def tracked():
            d=original();opened.append(d);return d
        with patch.object(app,'db',side_effect=tracked):
            app.audit('fixture','test','value')
            jobs.ensure(app.db)
            mc.ensure(app.db)
            with self.assertRaises(sqlite3.IntegrityError):
                with closing(tracked()) as d,d:
                    d.execute('INSERT INTO entries VALUES(100)')
                    d.execute('INSERT INTO entries VALUES(NULL)')
        for conn in opened:
            with self.assertRaises(sqlite3.ProgrammingError):conn.execute('SELECT 1')
        with closing(original()) as d:self.assertEqual(d.execute('SELECT count(*) FROM entries').fetchone()[0],0)

    def test_wal_version_policy(self):
        for v in [(3,46,1),(3,51,2),(3,44,5),(3,50,6)]:self.assertFalse(app.wal_supported(v))
        for v in [(3,51,3),(3,53,0),(3,44,6),(3,50,7)]:self.assertTrue(app.wal_supported(v))
        with patch.object(app,'wal_supported',return_value=False):
            self.assertEqual(app.configure_database(),'delete')
        # A pre-existing WAL database is not opened for application workers
        # on an unpatched runtime.
        with closing(app.db()) as d:d.execute('PRAGMA journal_mode=WAL').fetchone()
        with patch.object(app,'wal_supported',return_value=False),self.assertRaises(app.e.Problem):
            app.configure_database()

    def test_parallel_readers_writers_delete_fallback(self):
        with patch.object(app,'wal_supported',return_value=False):
            self._parallel_readers_writers('delete')

    def test_parallel_readers_writers_native(self):
        self._parallel_readers_writers('wal' if app.wal_supported() else 'delete')

    def _parallel_readers_writers(self,expected):
        self.assertEqual(app.configure_database(),expected)
        with closing(app.db()) as d:
            self.assertEqual(d.execute('PRAGMA journal_mode').fetchone()[0],expected)
            self.assertEqual(d.execute('PRAGMA busy_timeout').fetchone()[0],10000)
            self.assertEqual(d.execute('PRAGMA synchronous').fetchone()[0],2)
            self.assertEqual(d.execute('PRAGMA foreign_keys').fetchone()[0],1)
        barrier=threading.Barrier(22,timeout=10)
        def work(i):
            barrier.wait()
            for j in range(10):
                with closing(app.db()) as d,d:
                    if i<2:d.execute('INSERT INTO entries VALUES(?)',(i*10+j,))
                    else:d.execute('SELECT count(*) FROM entries').fetchone()
        with ThreadPoolExecutor(max_workers=22) as pool:
            list(pool.map(work,range(22)))
        with closing(app.db()) as d:
            self.assertEqual(d.execute('SELECT count(*) FROM entries').fetchone()[0],20)
            self.assertEqual(d.execute('PRAGMA quick_check').fetchone()[0],'ok')

    def test_backup_includes_uncheckpointed_wal_and_restores(self):
        try:backup.crypto()
        except (ImportError,RuntimeError,ValueError):self.skipTest('cryptography no disponible')
        # Controlled single writer: no simultaneous write/checkpoint.
        # Exercise portable backup even on an older SQLite runtime.
        with closing(app.db()) as d:d.execute('PRAGMA journal_mode=WAL').fetchone()
        encrypted=self.root/'snapshot.enc';dest=self.root/'restored.sqlite3'
        with closing(sqlite3.connect(app.DB)) as writer:
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('INSERT INTO entries VALUES(42)')
            writer.commit()
            self.assertTrue(Path(str(app.DB)+'-wal').is_file())
            backup.create(app.DB,encrypted,'synthetic test password')
            self.assertTrue(backup.verify(encrypted,'synthetic test password'))
            backup.restore(encrypted,dest,'synthetic test password')
            self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0],'wal')
        with closing(sqlite3.connect(dest)) as restored:
            self.assertEqual(restored.execute('SELECT value FROM entries').fetchone()[0],42)
            self.assertEqual(restored.execute('PRAGMA quick_check').fetchone()[0],'ok')

if __name__=='__main__':unittest.main()
