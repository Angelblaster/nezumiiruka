#!/usr/bin/env python3
# Copyright 2026 Dolphin Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""Checks a built nezumiiruka.nro.

* The libnx TLS ABI marker (LNY2) must be present: NROs built with libnx older than 4.10.0
  corrupt memory on firmware 21.0.0 and newer.
* Every --expect romfs_path=local_file must be in the RomFS with identical contents.
"""

import argparse
import struct
import sys


def parse_romfs(blob):
    """Returns {path: bytes} for a RomFS image (level 3 format used by NRO assets)."""
    header = struct.unpack_from('<10Q', blob, 0)
    (header_size, dir_hash_off, dir_hash_size, dir_meta_off, dir_meta_size, file_hash_off,
     file_hash_size, file_meta_off, file_meta_size, data_off) = header
    dir_meta = blob[dir_meta_off:dir_meta_off + dir_meta_size]
    file_meta = blob[file_meta_off:file_meta_off + file_meta_size]
    files = {}

    def read_name(meta, offset, length):
        return meta[offset:offset + length].decode('utf-8')

    def walk_files(file_offset, path):
        while file_offset != 0xFFFFFFFF:
            (_parent, sibling, data_offset, data_size, _hash, name_size) = struct.unpack_from(
                '<IIQQII', file_meta, file_offset)
            name = read_name(file_meta, file_offset + 0x20, name_size)
            start = data_off + data_offset
            files[path + name] = blob[start:start + data_size]
            file_offset = sibling

    def walk_dir(dir_offset, path):
        (_parent, sibling, child, first_file, _hash, name_size) = struct.unpack_from(
            '<IIIIII', dir_meta, dir_offset)
        name = read_name(dir_meta, dir_offset + 0x18, name_size)
        current = path + name + '/' if dir_offset != 0 else ''
        walk_files(first_file, current)
        while child != 0xFFFFFFFF:
            walk_dir(child, current)
            child = struct.unpack_from('<I', dir_meta, child + 4)[0]

    walk_dir(0, '')
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('nro')
    ap.add_argument('--expect', action='append', default=[], help='romfs_path=local_file')
    args = ap.parse_args()

    with open(args.nro, 'rb') as f:
        data = f.read()
    if data[0x10:0x14] != b'NRO0':
        sys.exit('error: not an NRO file')

    errors = []
    nro_size = struct.unpack_from('<I', data, 0x18)[0]
    text_off, text_size = struct.unpack_from('<II', data, 0x20)
    mod0 = struct.unpack_from('<I', data, 4)[0]
    if data[mod0:mod0 + 4] != b'MOD0':
        errors.append('MOD0 header not found')
    lny2 = data.find(b'LNY2', mod0, text_off + text_size)
    if lny2 < 0:
        errors.append('LNY2 marker missing: built with libnx < 4.10.0, '
                      'which corrupts memory on firmware 21.0.0+')
    else:
        level = struct.unpack_from('<I', data, lny2 + 4)[0]
        print(f'libnx TLS ABI marker LNY2 found (fix level {level})')

    files = {}
    if data[nro_size:nro_size + 4] == b'ASET':
        romfs_off, romfs_size = struct.unpack_from('<QQ', data, nro_size + 0x28)
        if romfs_size:
            files = parse_romfs(data[nro_size + romfs_off:nro_size + romfs_off + romfs_size])
    print(f'RomFS: {len(files)} files')

    for item in args.expect:
        romfs_path, _, local = item.partition('=')
        if romfs_path not in files:
            errors.append(f'missing from RomFS: {romfs_path}')
            continue
        with open(local, 'rb') as f:
            expected = f.read()
        if files[romfs_path] != expected:
            errors.append(f'RomFS copy of {romfs_path} differs from {local}')
        else:
            print(f'ok: {romfs_path} ({len(expected)} bytes)')

    for error in errors:
        print('error:', error)
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
