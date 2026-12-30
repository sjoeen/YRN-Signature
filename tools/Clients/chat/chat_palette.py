"""ChatGPT Linux appearance fields. Pure transforms, no profile I/O."""
from copy import deepcopy
from io import StringIO
import re
import tomllib

# The desktop launcher is branded ChatGPT and retains Codex desktop config keys.
GROUP = 'appearanceDarkChromeTheme'
TARGET = {'surface':'#171521','ink':'#f5efff','accent':'#d4bfff','accentSource':'custom'}
SECTION = re.compile(r'^\s*\[desktop\.appearanceDarkChromeTheme\]\s*(?:#.*)?$')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
ENTRY = re.compile(r'^(?P<left>[ \t]*(?P<key>surface|ink|accent|accentSource)[ \t]*=[ \t]*)(?P<quote>["\'])(?P<value>#[a-fA-F0-9]{6}|chatgpt|custom)(?P=quote)(?P<right>[ \t]*(?:#[^\r\n]*)?(?:\r?\n)?)$')


def _validated(values):
    if (not isinstance(values,dict) or set(values)!=set(TARGET)
            or values.get('accentSource') not in ('chatgpt','custom')
            or any(not isinstance(values[k],str) or not COLOR.fullmatch(values[k])
                   for k in ('ink','accent','surface'))):
        raise ValueError('Unknown appearance color or source.')
    return values


def _parse(source):
    try:
        config=tomllib.loads(source.decode('utf-8'))
        desktop=config['desktop']
        group=desktop[GROUP]
        fields={key:group[key] for key in TARGET}
    except (ValueError,KeyError,TypeError):
        raise ValueError('Expected the existing ChatGPT dark appearance section.') from None
    if desktop.get('appearanceTheme')!='dark':
        raise ValueError('Appearance mode changed. Keep the current choice.')
    return config,_validated(fields)


def transform(source, previous=None):
    """Return changed TOML bytes and a four-field restoration record.

    Use transform(current_bytes, previous=record) to undo. Only changes a
    recognized non-inline dark appearance table. Preserves all unrelated bytes.
    """
    current,fields=_parse(source)
    if previous is not None and fields!=TARGET:
        raise ValueError('ChatGPT appearance changed since installation. Keep the current colors.')
    desired=TARGET if previous is None else _validated(previous)
    expected=deepcopy(current)
    expected['desktop'][GROUP].update(desired)
    result=StringIO()
    found=set()
    active=False
    for line in source.decode('utf-8').splitlines(keepends=True):
        if line.lstrip().startswith('['):
            active=bool(SECTION.fullmatch(line))
        if active and (match:=ENTRY.fullmatch(line)):
            key=match['key']
            if key in found or match['value']!=fields[key]:
                raise ValueError('Ambiguous appearance settings.')
            found.add(key)
            line=match['left']+match['quote']+desired[key]+match['quote']+match['right']
        result.write(line)
    changed=result.getvalue().encode('utf-8')
    if found!=set(TARGET) or _parse(changed)[0]!=expected:
        raise ValueError('Appearance layout changed. Nothing applied.')
    return changed,fields
