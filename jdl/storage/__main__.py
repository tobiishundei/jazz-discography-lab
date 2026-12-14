"""Command-line interface for explicit local database management."""
import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from . import (initialize_database, import_documents, get_database_status,
               list_sources, list_snapshots, list_documents, activate_document,
               StorageError, ManagementError)


def human_output(command, result, code):
    if command == 'import' and 'results' in result:
        for row in result['results']:
            status = row['status']
            label = ('PASS' if status.startswith('imported_') else
                     'SKIP' if status == 'skipped_duplicate' else
                     'REJECT' if status.startswith('rejected_') else 'FAIL')
            print(f"{label}: {status} {row['path']!r}")
            for key, value in row.items():
                if key not in ('status', 'path') and value is not None:
                    print(f'  {key}: {value!r}')
        for path in result['not_processed']:
            print(f'NOT PROCESSED: {path!r}')
        if result['internal_error']:
            print(f"FAIL: {result['internal_error']}")
        print('Summary: ' + ', '.join(f'{k}={v}' for k, v in result['summary'].items()))
    elif isinstance(result, list):
        print(f'{command}: {len(result)} record(s)')
        for row in result:
            print(' | '.join(f'{k}={v!r}' for k, v in row.items()))
    else:
        label = 'REJECT' if code == 1 else 'FAIL' if code else 'PASS'
        if not code and (result.get('created') is False or result.get('changed') is False):
            label = 'SKIP'
        print(f'{label}: {command}')
        for key, value in result.items():
            print(f'  {key}: {value!r}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True)
    parser.add_argument('--json', action='store_true')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'status', 'sources'):
        commands.add_parser(name)
    commands.add_parser('import').add_argument('paths', nargs='+')
    for name in ('snapshots', 'documents', 'activate'):
        sub = commands.add_parser(name)
        sub.add_argument('--source-id', required=True)
        if name == 'activate':
            sub.add_argument('--document-id', required=True, type=int)
    args = parser.parse_args(argv)
    code = 0
    try:
        if args.command == 'init':
            result = dict(created=initialize_database(args.db))
        elif args.command == 'import':
            batch = import_documents(args.db, args.paths)
            code = batch.exit_code
            result = asdict(batch)
            result['summary'] = dict(requested=len(args.paths), imported=sum(r.status.startswith('imported_') for r in batch.results), skipped=sum(r.status == 'skipped_duplicate' for r in batch.results), rejected=sum(r.status.startswith('rejected_') for r in batch.results), failed=sum(r.status == 'failed_storage' for r in batch.results), not_processed=len(batch.not_processed))
        elif args.command == 'status':
            result = get_database_status(args.db)
        elif args.command == 'sources':
            result = list_sources(args.db)
        elif args.command == 'snapshots':
            result = list_snapshots(args.db, args.source_id)
        elif args.command == 'documents':
            result = list_documents(args.db, args.source_id)
        else:
            result = activate_document(args.db, args.source_id, args.document_id)
    except ManagementError as exc:
        code, result = 1, dict(error=str(exc))
    except (StorageError, sqlite3.Error) as exc:
        code, result = 3, dict(error=str(exc))
    except Exception as exc:
        code, result = 4, dict(error=type(exc).__name__)
    if args.json:
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    else:
        human_output(args.command, result, code)
    if code:
        print(f'Operation ended with status {code}', file=sys.stderr)
    return code


if __name__ == '__main__':
    sys.exit(main())
