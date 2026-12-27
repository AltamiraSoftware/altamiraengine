"""Additive, local provenance for chat turns; never an authorization store."""
import json
import uuid
from contextlib import closing
from datetime import datetime, timezone
from altamira.core import engine as e
from altamira.evidence.context_service import sanitize


def now():
    return datetime.now(timezone.utc).isoformat()


def customer(c):
    return e.env(c['id'].upper()+'_ADS_CUSTOMER_ID').replace('-', '')


def ensure(db):
    with closing(db()) as d, d:
        d.executescript('''
        CREATE TABLE IF NOT EXISTS context_schema(version INTEGER PRIMARY KEY, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_turns(
            id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
            user_message INTEGER, assistant_message INTEGER, status TEXT NOT NULL,
            created TEXT NOT NULL, completed TEXT, references_json TEXT NOT NULL DEFAULT '[]');
        CREATE TABLE IF NOT EXISTS chat_tool_runs(
            id INTEGER PRIMARY KEY, turn_id TEXT NOT NULL, client TEXT NOT NULL,
            tool TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL,
            evidence TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS context_turn_client ON chat_turns(client,customer,created);
        CREATE INDEX IF NOT EXISTS context_tool_turn ON chat_tool_runs(client,turn_id,id);
        ''')
        d.execute('INSERT OR IGNORE INTO context_schema VALUES(1,?)', (now(),))


def start(db, c, message_id):
    ensure(db)
    ident=uuid.uuid4().hex
    with closing(db()) as d, d:
        d.execute('INSERT INTO chat_turns(id,client,customer,user_message,status,created) VALUES(?,?,?,?,?,?)',
                  (ident,c['id'],customer(c),message_id,'RUNNING',now()))
    return ident


def event(db, c, turn_id, tool, status, evidence):
    # Arguments, provider reasoning and raw personal data are deliberately not logged.
    raw=json.dumps(sanitize(evidence),ensure_ascii=False)
    if len(raw)>24000:
        raw=json.dumps({'note':'Evidencia extensa; recuperar detalle mediante referencia.',
                        'truncated':True},ensure_ascii=False)
    with closing(db()) as d, d:
        if not d.execute('SELECT 1 FROM chat_turns WHERE id=? AND client=? AND customer=?',
                         (turn_id,c['id'],customer(c))).fetchone():
            raise e.Problem('Turno no encontrado en esta cuenta.')
        d.execute('INSERT INTO chat_tool_runs(turn_id,client,tool,status,created,evidence) VALUES(?,?,?,?,?,?)',
                  (turn_id,c['id'],tool,status,now(),raw))


def finish(db, c, turn_id, status, references, assistant_message=None):
    with closing(db()) as d, d:
        d.execute('UPDATE chat_turns SET status=?,references_json=?,assistant_message=?,completed=? WHERE id=? AND client=? AND customer=?',
                  (status,json.dumps(sanitize(references),ensure_ascii=False),assistant_message,now(),turn_id,c['id'],customer(c)))


def history(db, c):
    ensure(db)
    with closing(db()) as d:
        rows=d.execute('''SELECT m.id,m.role,m.content,t.id AS turn_id,t.references_json
            FROM chat_messages m JOIN chat_turns t
            ON (m.id=t.user_message OR m.id=t.assistant_message) AND m.client=t.client
            WHERE m.client=? AND t.customer=?
            ORDER BY m.id DESC LIMIT 30''',(c['id'],customer(c))).fetchall()
    return [dict(id=r['id'],role=r['role'],content=r['content'],turn_id=r['turn_id'],
                 references=json.loads(r['references_json'] or '[]') if r['role']=='assistant' else [])
            for r in reversed(rows)]


def get(db, c, turn_id):
    ensure(db)
    with closing(db()) as d:
        r=d.execute('SELECT * FROM chat_turns WHERE id=? AND client=? AND customer=?',
                    (turn_id,c['id'],customer(c))).fetchone()
        if not r:raise e.Problem('Turno no encontrado en esta cuenta.')
        events=[dict(x) for x in d.execute('SELECT tool,status,created,evidence FROM chat_tool_runs WHERE turn_id=? AND client=? ORDER BY id',
                                         (turn_id,c['id']))]
    result=dict(r)
    result['references']=json.loads(result.pop('references_json'))
    result['tools']=[dict(x,evidence=json.loads(x['evidence'])) for x in events]
    return result
