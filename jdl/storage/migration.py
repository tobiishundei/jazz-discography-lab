"""Explicit v1 to v2 migration with verified backup and transactional DDL."""
import argparse
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from .database import _connect, _validate, SCHEMA_PATH, StorageError

V1 = SCHEMA_PATH.with_name('schema_v1.sql')
TABLES = ('source_documents','source_snapshots','common_json_documents')

def fingerprint(db):
    result=[]
    for table in TABLES:
        h=hashlib.sha256(); count=0
        for row in db.execute(f'SELECT * FROM {table} ORDER BY 1'):
            for value in row:
                data=repr(value).encode('utf-8'); h.update(len(data).to_bytes(8,'big')); h.update(data)
            count+=1
        result.append((table,count,h.hexdigest()))
    return result

def migrate(path, backup):
    path=Path(path).resolve(); backup=Path(backup).absolute()
    if path==backup.resolve(): raise StorageError('Backup must differ from source')
    with closing(_connect(path,'rw')) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            _validate(db,version=1,schema_path=V1)
            if db.execute('PRAGMA journal_mode').fetchone()[0]!='delete': raise StorageError('Unexpected journal mode')
            before=fingerprint(db)
            with backup.open('xb'): pass
            with closing(_connect(path,'ro')) as reader, closing(sqlite3.connect(backup)) as dest:
                reader.backup(dest)
                _validate(dest,version=1,schema_path=V1)
                if fingerprint(dest)!=before: raise StorageError('Backup mismatch')
            sql=SCHEMA_PATH.read_text().split('CREATE TABLE source_management (',1)[1].split('PRAGMA application_id',1)[0]
            for statement in ('CREATE TABLE source_management ('+sql).split(';'):
                if statement.strip(): db.execute(statement)
            db.execute('PRAGMA user_version=2')
            _validate(db)
            if fingerprint(db)!=before: raise StorageError('Research data changed')
            db.commit()
            return before
        except BaseException:
            db.rollback(); raise

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',required=True); p.add_argument('--backup',required=True); a=p.parse_args()
    for row in migrate(a.db,a.backup): print(*row)
    print('Migration PASS')

if __name__=='__main__': main()
