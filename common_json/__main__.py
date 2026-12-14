"""Local command line interface for the common JSON baseline."""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from .errors import CommonJSONError
from .source_config import SourceConfig
from .serialization import canonical
from .validation import validate
from .reconstruct import reconstruct


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CommonJSONError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def read_document(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)


def write_new(path, value):
    data = canonical(value).encode('utf-8')
    with path.open('xb') as stream:
        stream.write(data)


def build_source_config(args):
    """Validate explicit source metadata without fetching any remote resource."""
    keys = (args.document_key, args.subject_key)
    names = (args.name.strip(), args.subject_name.strip())
    if not all(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', key)
               and len(key) <= 100 for key in keys):
        raise CommonJSONError('Invalid document or subject key')
    if not all(name and len(name) <= 300 for name in names):
        raise CommonJSONError('Invalid document or subject name')
    url = args.source_url
    parsed = urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or '\\' in url
            or any(ord(c) < 33 for c in url)):
        raise CommonJSONError('Invalid source URL')
    return SourceConfig(keys[0], keys[0], names[0], keys[1], names[1],
                        args.subject_type, args.html, url)


def generate(source, *, standard_only=False):
    from .generation import generate_document
    if not source.html_path.is_file():
        raise CommonJSONError(f'Input HTML is not a regular file: {source.html_path}')
    raw = source.html_path.read_bytes()
    document = generate_document(raw, source, standard_only=standard_only)
    if source.html_path.read_bytes() != raw:
        raise CommonJSONError('Source changed during generation')
    return document


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    generator = commands.add_parser('generate', help='Generate from local HTML and explicit source metadata')
    generator.add_argument('--html', required=True, type=Path)
    generator.add_argument('--document-key', required=True)
    generator.add_argument('--name', required=True)
    generator.add_argument('--subject-key', required=True)
    generator.add_argument('--subject-name', required=True)
    generator.add_argument('--subject-type', required=True, choices=('artist', 'label'))
    generator.add_argument('--source-url', required=True, help='Source provenance URL; no download is performed')
    generator.add_argument('--standard-only', action='store_true', help='Use only standard dictionaries')
    generator.add_argument('output', type=Path)
    commands.add_parser('validate', help='Validate a common JSON file').add_argument('input', type=Path)
    restore = commands.add_parser('reconstruct', help='Restore all datasets into one JSON object')
    restore.add_argument('input', type=Path)
    restore.add_argument('output', type=Path)
    args = parser.parse_args(argv)
    try:
        if hasattr(args, 'output') and args.output.exists():
            raise CommonJSONError(f'Output already exists: {args.output}')
        if args.command == 'generate':
            document = generate(build_source_config(args), standard_only=args.standard_only)
            validate(document)
            write_new(args.output, document)
        elif args.command == 'validate':
            print(canonical(validate(read_document(args.input))), end='')
        else:
            document = read_document(args.input)
            validate(document)
            write_new(args.output, reconstruct(document))
        if hasattr(args, 'output'):
            print(f'Written: {args.output}')
        return 0
    except (OSError, ValueError, ImportError, KeyError, TypeError, IndexError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
