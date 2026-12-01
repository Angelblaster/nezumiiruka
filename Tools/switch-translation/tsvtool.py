#!/usr/bin/env python3
# Copyright 2026 Dolphin Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""Maintenance tool for the Nezumiiruka (Switch) UI translation tables.

The translation table is a UTF-8 TSV file (Languages/switch/<lang>.tsv):

    context<TAB>source<TAB>translation<TAB>note

* Lines starting with '#' and empty lines are ignored.
* Escapes in source/translation: \\n (newline), \\t (tab), \\\\ (backslash).
* context is informational only (the file the string was first seen in).
  Lookups match on the exact source text.
* A source containing fmt replacement fields ({} / {0} / {:.1f} ...) is also a
  pattern: once the app has formatted the string, the text between the literal
  parts is captured, translated on its own if possible, and substituted into the
  translation. In the translation, {} takes the next capture and {0}..{9} take a
  capture by position. {{ and }} are literal braces.
* An empty translation means "not translated yet" and is ignored at runtime.

Subcommands:
  extract  List the string literals of the Switch frontend that are neither in
           the table nor in the ignore list (new/changed UI text after an
           upstream update).
  check    Validate the table: placeholders, escapes, duplicates, coverage.
"""

import argparse
import os
import re
import sys

SOURCE_DIRS = ['Source/Core/DolphinSwitch']
FIELD = re.compile(r'\{\{|\}\}|\{[^{}]*\}')


def unescape(s):
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s):
            n = s[i + 1]
            if n == 'n':
                out.append('\n')
            elif n == 't':
                out.append('\t')
            elif n == '\\':
                out.append('\\')
            else:
                out.append('\\' + n)
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def escape(s):
    return s.replace('\\', '\\\\').replace('\t', '\\t').replace('\n', '\\n')


def read_table(path):
    entries = []
    with open(path, encoding='utf-8') as f:
        for lineno, line in enumerate(f, 1):
            line = line.rstrip('\n')
            if line.endswith('\r'):
                line = line[:-1]
            if not line or line.startswith('#'):
                continue
            cols = line.split('\t')
            if len(cols) < 3:
                entries.append({'line': lineno, 'error': 'expected at least 3 tab-separated columns'})
                continue
            entries.append({'line': lineno, 'context': cols[0], 'source': unescape(cols[1]),
                            'translation': unescape(cols[2]), 'note': cols[3] if len(cols) > 3 else '',
                            'raw_source': cols[1], 'raw_translation': cols[2]})
    return entries


def read_ignore(path):
    ignored = set()
    if path and os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.rstrip('\n')
                if line and not line.startswith('#'):
                    ignored.add(unescape(line))
    return ignored


# --- C++ string literal scanner -------------------------------------------------------------

def scan_literals(text):
    """Yields (line, merged_literal, first_line_text) for every run of adjacent string literals,
    the way the compiler concatenates them. Comments, char literals and preprocessor
    #include/#pragma lines are skipped; raw strings are read verbatim."""
    i, n, line = 0, len(text), 1
    lines = text.split('\n')
    pending = None  # [start_line, [parts]]
    results = []

    def flush():
        nonlocal pending
        if pending:
            results.append((pending[0], ''.join(pending[1]), lines[pending[0] - 1].strip()))
            pending = None

    at_line_start = True
    while i < n:
        c = text[i]
        if c == '\n':
            line += 1
            i += 1
            at_line_start = True
            continue
        if c in ' \t\r':
            i += 1
            continue
        if at_line_start and c == '#':
            j = text.find('\n', i)
            j = n if j < 0 else j
            directive = text[i:j]
            if re.match(r'#\s*(include|pragma|error|warning)', directive):
                i = j
                continue
            # other directives (#define ...) are scanned as code
        at_line_start = False
        if text.startswith('//', i):
            j = text.find('\n', i)
            i = n if j < 0 else j
            continue
        if text.startswith('/*', i):
            j = text.find('*/', i + 2)
            j = n if j < 0 else j + 2
            line += text.count('\n', i, j)
            i = j
            continue
        m = re.match(r'(u8|u|U|L)?R"([^()\\ ]{0,16})\(', text[i:i + 40])
        if m:
            delim = ')' + m.group(2) + '"'
            start = i + m.end()
            j = text.find(delim, start)
            j = n if j < 0 else j
            if pending is None:
                pending = [line, []]
            pending[1].append(text[start:j])
            line += text.count('\n', i, j)
            i = j + len(delim)
            continue
        m = re.match(r'(u8|u|U|L)?"', text[i:i + 3])
        if m:
            j = i + m.end()
            buf = []
            while j < n and text[j] != '"':
                if text[j] == '\\' and j + 1 < n:
                    buf.append(text[j:j + 2])
                    j += 2
                    continue
                if text[j] == '\n':
                    break
                buf.append(text[j])
                j += 1
            if pending is None:
                pending = [line, []]
            pending[1].append(decode_c_escapes(''.join(buf)))
            i = j + 1
            continue
        if c == "'":
            j = i + 1
            while j < n and text[j] != "'":
                j += 2 if text[j] == '\\' else 1
            i = j + 1
            flush()
            continue
        # any other token ends a run of adjacent literals
        flush()
        i += 1
    flush()
    return results


def decode_c_escapes(s):
    out = []
    i = 0
    simple = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', "'": "'", '\\': '\\', '0': '\0', 'a': '\a',
              'b': '\b', 'f': '\f', 'v': '\v', '?': '?'}
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            n = s[i + 1]
            if n in simple:
                out.append(simple[n])
                i += 2
                continue
            if n == 'x':
                m = re.match(r'[0-9a-fA-F]+', s[i + 2:])
                if m:
                    out.append(chr(int(m.group(0), 16)))
                    i += 2 + m.end()
                    continue
            if n == 'u':
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            out.append(s[i:i + 2])
            i += 2
            continue
        out.append(s[i])
        i += 1
    return ''.join(out)


NON_UI_CONTEXT = re.compile(
    r'(_LOG_FMT|PanicAlert|std::printf|fprintf|sscanf|GetOrCreateSection|GetSection|DeleteSection|'
    r'->Set\(|->Get\(|->Delete\(|Config::Info|Info<|\{System::|SetCurrentThreadName|ThemeColour|'
    r'getTheme\(\)|style\[|ReplaceAll|DoFileSearch|SetDefaultDevice|'
    r'ScheduleRebuild|Track\(|AddContainer|Bind\(|BindShake|ApplyProfiles|find_first_of|'
    r'brls::Application::createWindow|MAIN_GFX_BACKEND\)|UserAgent|User-Agent)')


def looks_like_ui(s, context):
    if not re.search(r'[A-Za-z]{2,}', s):
        return False  # numbers, units and punctuation only
    if s.startswith('brls/') or s.startswith('`') or '`' in s:
        return False
    if re.fullmatch(r'[\w./:-]*[/\\][\w./:-]*', s) or re.fullmatch(r'\.\w+', s):
        return False  # paths and extensions
    if NON_UI_CONTEXT.search(context):
        return False
    return True


def collect_literals(root):
    found = {}
    for d in SOURCE_DIRS:
        base = os.path.join(root, d)
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(('.cpp', '.h', '.c')):
                continue
            with open(os.path.join(base, fn), encoding='utf-8') as f:
                text = f.read()
            for line, lit, ctx in scan_literals(text):
                found.setdefault(lit, []).append((fn, line, ctx))
    return found


def cmd_extract(args):
    table = read_table(args.table) if os.path.exists(args.table) else []
    known = {e['source'] for e in table if 'source' in e}
    ignored = read_ignore(args.ignore)
    found = collect_literals(args.root)
    rows = []
    for lit, places in found.items():
        if lit in known or lit in ignored:
            continue
        fn, line, ctx = places[0]
        if not args.all and not any(looks_like_ui(lit, c) for _, _, c in places):
            continue
        rows.append((fn, line, lit, ctx))
    rows.sort()
    out = open(args.output, 'w', encoding='utf-8') if args.output else sys.stdout
    for fn, line, lit, ctx in rows:
        context = os.path.splitext(fn)[0]
        if args.tsv:
            out.write(f'{context}\t{escape(lit)}\t\t\n')
        else:
            out.write(f'{fn}:{line}\t{escape(lit)}\t\t# {ctx}\n')
    if out is not sys.stdout:
        out.close()
    print(f'{len(rows)} untranslated candidate string(s)', file=sys.stderr)


# --- check ------------------------------------------------------------------------------------

def fields(s):
    return [m.group(0) for m in FIELD.finditer(s) if m.group(0) not in ('{{', '}}')]


def cmd_check(args):
    table = read_table(args.table)
    errors, warnings = [], []
    seen = {}
    translated = 0
    for e in table:
        where = f'{args.table}:{e["line"]}'
        if 'error' in e:
            errors.append(f'{where}: {e["error"]}')
            continue
        src, tr = e['source'], e['translation']
        if src in seen:
            errors.append(f'{where}: duplicate source (first on line {seen[src]}): {e["raw_source"]}')
        seen[src] = e['line']
        if not tr:
            continue
        translated += 1
        for col in ('raw_source', 'raw_translation'):
            if re.search(r'(?<!\\)(?:\\\\)*\\[^nt\\]', e[col]):
                warnings.append(f'{where}: unknown escape in {col[4:]}: {e[col]}')
        sf, tf = fields(src), fields(tr)
        if sf:
            # every capture should be used at most once; the translation may reorder with {N}
            bad = [f for f in tf if not re.fullmatch(r'\{\d?\}', f)]
            if bad:
                errors.append(f'{where}: translation fields must be {{}} or {{N}}: {bad}')
            positional = [int(f[1:-1]) for f in tf if re.fullmatch(r'\{\d\}', f)]
            sequential = sum(1 for f in tf if f == '{}')
            if positional and sequential:
                errors.append(f'{where}: do not mix {{}} and {{N}} in one translation')
            if any(p >= len(sf) for p in positional):
                errors.append(f'{where}: {{N}} out of range (source has {len(sf)} field(s))')
            used = len(set(positional)) if positional else sequential
            if used != len(sf):
                errors.append(f'{where}: source has {len(sf)} field(s), translation uses {used}')
        elif tf:
            errors.append(f'{where}: translation has fields but the source has none: {tf}')
        if src.count('\n') != tr.count('\n') and not src.endswith('…') and args.strict_newlines:
            warnings.append(f'{where}: newline count differs')
        if tr != tr.strip() and src == src.strip():
            warnings.append(f'{where}: translation has leading/trailing spaces')
        if src.startswith(' ') != tr.startswith(' ') or src.endswith(' ') != tr.endswith(' '):
            warnings.append(f'{where}: leading/trailing space differs from the source')
    for w in warnings:
        print('warning:', w)
    for err in errors:
        print('error:', err)
    total = sum(1 for e in table if 'source' in e)
    print(f'{translated}/{total} translated, {len(errors)} error(s), {len(warnings)} warning(s)')
    if args.root:
        found = collect_literals(args.root)
        known = {e['source'] for e in table if 'source' in e}
        ignored = read_ignore(args.ignore)
        stale = sorted(s for s in known if s not in found and not FIELD.search(s))
        missing = sorted(s for s in found
                         if s not in known and s not in ignored
                         and any(looks_like_ui(s, c) for _, _, c in found[s]))
        if stale and args.verbose:
            for s in stale:
                print('info: not found in the sources (borealis/core or removed):', escape(s))
        print(f'{len(missing)} source literal(s) neither translated nor ignored '
              f'(run "extract" to list them)')
    sys.exit(1 if errors else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, '..', '..'))
    default_table = os.path.join(root, 'Languages', 'switch', 'ko.tsv')
    default_ignore = os.path.join(root, 'Languages', 'switch', 'ignore.txt')

    ex = sub.add_parser('extract', help='list untranslated UI string literals')
    ex.add_argument('--root', default=root)
    ex.add_argument('--table', default=default_table)
    ex.add_argument('--ignore', default=default_ignore)
    ex.add_argument('--all', action='store_true', help='do not filter out literals that look non-UI')
    ex.add_argument('--tsv', action='store_true', help='print rows ready to paste into the table')
    ex.add_argument('-o', '--output')
    ex.set_defaults(func=cmd_extract)

    ck = sub.add_parser('check', help='validate a translation table')
    ck.add_argument('table', nargs='?', default=default_table)
    ck.add_argument('--root', default=root)
    ck.add_argument('--ignore', default=default_ignore)
    ck.add_argument('--strict-newlines', action='store_true')
    ck.add_argument('-v', '--verbose', action='store_true')
    ck.set_defaults(func=cmd_check)

    args = ap.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
