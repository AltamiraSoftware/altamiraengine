"""Optional encrypted SQLite snapshot; restore exclusively to a new file.

Requires the 'cryptography' package. AES-256-GCM + scrypt, with a fresh salt and
nonce for every snapshot. Password entered interactively, never stored.
"""
import argparse
import getpass
import os
import sqlite3
from pathlib import Path
from contextlib import closing

MAGIC=b'ALTAMIRA-SQLITE-1\x00'
MAX_BYTES=256*1024*1024

def crypto():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError as ex:raise RuntimeError('Instala cryptography para usar copias cifradas.') from ex
    return AESGCM,Scrypt

def key(password,salt):
    if len(password)<12:raise ValueError('Usa una frase de contraseña de 12 caracteres o más.')
    _,Scrypt=crypto()
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode('utf-8'))

def create(source,destination,password):
    AESGCM,_=crypto()
    source=Path(source).resolve();dest=Path(destination)
    if not source.is_file():raise ValueError('Base de datos no encontrada.')
    if source.stat().st_size>MAX_BYTES:raise ValueError('Base demasiado grande para copia en memoria.')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as db,closing(sqlite3.connect(':memory:')) as snapshot:
        db.backup(snapshot)
        size=snapshot.execute('PRAGMA page_count').fetchone()[0]*snapshot.execute('PRAGMA page_size').fetchone()[0]
        if size>MAX_BYTES:raise ValueError('Snapshot demasiado grande.')
        # A WAL source may leave WAL format bytes in an in-memory backup.
        # Such a serialized snapshot cannot be opened via deserialize()
        # without an on-disk WAL. Rebuild entirely in memory in that case.
        plain=snapshot.serialize()
        if plain[18:20]==b'\x02\x02':
            snapshot.execute('PRAGMA temp_store=MEMORY')
            snapshot.execute('VACUUM')
            plain=snapshot.serialize()
            if plain[18:20]!=b'\x01\x01':raise ValueError('No se pudo generar una copia SQLite portable.')
        if len(plain)>MAX_BYTES:raise ValueError('Snapshot demasiado grande.')
    salt=os.urandom(16);nonce=os.urandom(12);header=MAGIC+salt+nonce
    encrypted=header+AESGCM(key(password,salt)).encrypt(nonce,plain,header)
    # Exclusive creation; cannot overwrite the live DB or an existing backup.
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(encrypted);f.flush();os.fsync(f.fileno())

def _decrypt(source,password):
    AESGCM,_=crypto()
    path=Path(source)
    if path.stat().st_size>MAX_BYTES+1024:raise ValueError('Copia demasiado grande.')
    raw=path.read_bytes();n=len(MAGIC)
    if not raw.startswith(MAGIC) or len(raw)<n+44:raise ValueError('Formato de copia inválido.')
    header=raw[:n+28];salt=raw[n:n+16];nonce=raw[n+16:n+28]
    # Authentication failure deliberately aborts before opening SQLite.
    plain=AESGCM(key(password,salt)).decrypt(nonce,raw[n+28:],header)
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(plain)
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Integridad SQLite incorrecta.')
    return plain

def verify(source,password):
    _decrypt(source,password)
    return True

def restore(source,destination,password):
    plain=_decrypt(source,password)
    # Revived grants and scheduled jobs must never execute from a recovered DB.
    # Preserve the encrypted backup verbatim; quarantine only the new copy.
    from altamira.core import runtime_control as control
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(plain)
        with db:
            control.ensure_on(db)
            db.execute('UPDATE runtime_control SET frozen=1,epoch=epoch+1,updated=? WHERE singleton=1',(control.stamp(),))
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'auto_grants' in tables:db.execute("UPDATE auto_grants SET status='REVOKED' WHERE status='ACTIVE'")
            from altamira.ads import policy
            policy.revoke_all(db)
            if 'review_schedules' in tables:db.execute('UPDATE review_schedules SET enabled=0,apply_authorized=0,updated=?',(control.stamp(),))
            if 'audit' in tables:db.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',('__global__','backup.restore','Instancia recuperada; escritura congelada, delegaciones revocadas y revisiones desactivadas.',control.stamp()))
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Integridad SQLite restaurada incorrecta.')
        plain=db.serialize()
        if len(plain)>MAX_BYTES:raise ValueError('Snapshot restaurado demasiado grande.')
    fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as f:f.write(plain);f.flush();os.fsync(f.fileno())
    except BaseException:
        os.unlink(destination);raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['create','verify','restore']);parser.add_argument('file',type=Path)
    parser.add_argument('--db',type=Path,default=Path(__file__).resolve().parents[2]/'data/marketing.sqlite3')
    parser.add_argument('--destination',type=Path)
    args=parser.parse_args()
    if args.action=='restore' and not args.destination:parser.error('restore requiere --destination nuevo.')
    password=getpass.getpass('Frase de contraseña de la copia: ')
    try:
        if args.action=='create':
            if password!=getpass.getpass('Repite la frase: '):raise ValueError('Las frases no coinciden.')
            create(args.db,args.file,password)
            print('Copia cifrada creada. Verifícala antes de confiar en ella.')
        elif args.action=='restore':
            restore(args.file,args.destination,password)
            print('Restauración verificada a un archivo nuevo; escrituras congeladas, delegaciones revocadas y revisiones desactivadas. No se ha sustituido la base activa.')
        else:
            if not verify(args.file,password):raise ValueError('Integridad SQLite incorrecta.')
            print('Autenticación e integridad SQLite correctas.')
    except Exception as ex:
        # Never print secret values or plaintext. InvalidTag does not expose details.
        parser.exit(1,'No se completó: '+(str(ex) if isinstance(ex,(ValueError,RuntimeError,OSError)) else 'verificación fallida')+'\n')

if __name__=='__main__':main()
