# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Read Compose-style dotenv syntax as literal data, without interpolation.

Syntax reference: https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/
"""

from pathlib import Path
import re


def loads(text):
    values = {}
    cursor = 0

    def invalid(position):
        # Values may be credentials; diagnostics contain only the line number.
        return ValueError(f'Invalid dotenv syntax at line {text.count(chr(10), 0, position) + 1}')

    while cursor < len(text):
        if text[cursor] in ' \t\r\n':
            cursor += 1
            continue
        if text[cursor] == '#':
            end = text.find('\n', cursor)
            cursor = len(text) if end < 0 else end + 1
            continue
        start = cursor
        if text.startswith('export ', cursor):
            cursor += len('export ')
        match = re.match(r'([A-Za-z_][A-Za-z0-9_]*)[ \t]*[=:]', text[cursor:])
        if not match:
            raise invalid(start)
        key = match.group(1)
        cursor += match.end()
        raw_start = cursor
        while cursor < len(text) and text[cursor] in ' \t':
            cursor += 1
        if cursor < len(text) and text[cursor] in "'\"":
            quote = text[cursor]
            cursor += 1
            chars = []
            while cursor < len(text) and text[cursor] != quote:
                char = text[cursor]
                cursor += 1
                if char == '\\' and cursor < len(text):
                    following = text[cursor]
                    escapes = {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\'}
                    if following == quote or (quote == '"' and following in escapes):
                        chars.append(escapes.get(following, following))
                        cursor += 1
                        continue
                chars.append(char)
            if cursor == len(text):
                raise invalid(start)
            cursor += 1
            while cursor < len(text) and text[cursor] in ' \t\r':
                cursor += 1
            if cursor < len(text) and text[cursor] not in '#\n':
                raise invalid(start)
            value = ''.join(chars)
            if cursor < len(text) and text[cursor] == '#':
                end = text.find('\n', cursor)
                cursor = len(text) if end < 0 else end
        else:
            end = text.find('\n', raw_start)
            cursor = len(text) if end < 0 else end
            raw = text[raw_start:cursor].rstrip('\r')
            comment = re.search(r'[ \t]+#', raw)
            value = raw[:comment.start()].strip() if comment else raw.strip()
        if '\x00' in value:
            raise invalid(start)
        values[key] = value
    return values


def load(path):
    path = Path(path)
    if path.stat().st_size > 2_000_000:
        raise ValueError('Dotenv file is too large')
    return loads(path.read_text(encoding='utf-8-sig'))
