"""Parser of the machine readable export that ЦИК publishes for one election (results.cik.bg/<election>/.../export.zip).

Nothing about the columns is assumed: the readme_<date>.txt of every election says what each column of
sections, protocols and votes is, and the parser reads it. A label it does not know, a row of another width or a
code that is not listed stops the election (ShapeError). Only text files of the export are read; the flash memory
folders (suemg/) are not touched.

Two layouts are known:
  * one row per section in votes.txt, each party as (number; all; paper; machine[...]);
  * several rows per section (one per protocol form), each party as (number; votes); the rows of the forms headed
    "Данни от машинно гласуване" are the machine votes, the others the paper votes.
"""
import io
import re
import zipfile

from .pipeline import ShapeError

WANTED = ('sections', 'protocols', 'votes', 'cik_parties', 'local_parties', 'cik_candidates', 'local_candidates',
          'preferences', 'readme')
ABROAD = '32'
MACHINE_WORDS = ('машинн', 'контролн')


def read_zip(raw, folder=''):
    """{kind: bytes} of the text files of one election in the export. `folder` is the folder inside the zip
    ('' for the only folder or the root): ЦИК names them in cp866 without the UTF-8 flag."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw) if isinstance(raw, bytes) else raw, metadata_encoding='cp866')
    except zipfile.BadZipFile as e:
        raise ShapeError(f'не е ZIP архив: {e}') from e
    found = {}
    for info in z.infolist():
        path, _, name = info.filename.rpartition('/')
        if not name.lower().endswith('.txt') or path.lower().startswith('suemg'):
            continue
        parts = path.split('/') if path else []
        if folder:
            if folder not in parts:
                continue
        elif any('ЗТУ' in p for p in parts) or len(parts) > 1:
            continue
        kind = re.sub(r'(_\d{2}\.\d{2}\.\d{4})?\.txt$', '', name.lower())
        if kind not in WANTED:
            continue
        if kind in found:
            raise ShapeError(f'два файла {kind} в архива (папка {folder or "коренът"}): {name}')
        found[kind] = z.read(info)
    missing = {'sections', 'protocols', 'votes', 'readme'} - set(found)
    if missing:
        raise ShapeError(f'в архива липсват {", ".join(sorted(missing))} (папка {folder or "коренът"})')
    return found


def text(data, what):
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError as e:
        raise ShapeError(f'{what}: кодировката не е UTF-8') from e


def lines(data, what):
    return [line for line in text(data, what).replace('\r\n', '\n').split('\n') if line.strip()]


# ---------------------------------------------------------------- readme

def part(readme, name):
    """The text of "Структура на текстовия файл <name>.txt" up to the next such heading."""
    m = re.search(rf'[Сс]труктура на текстовия файл {name}(?:\.txt)?[ \t]*\n(.*?)(?=\n[^\n]*[Сс]труктура на текстовия файл|\Z)',
                  readme, re.S)
    if not m:
        raise ShapeError(f'readme: няма описание на {name}.txt')
    return m.group(1)


def numbered(block):
    return [(int(m.group(1)), ' '.join(m.group(2).split()))
            for m in re.finditer(r'^[ \t]*(\d+)\)[ \t]*(.*)$', block, re.M)]


SECTION_COLUMNS = (('Пълен код', 'section'), ('Идентификатор на административна', 'rik'),
                   ('Име на административна', 'area'), ('ЕКАТТЕ', 'ekatte'), ('аселено', 'place'), ('Адрес', 'address'),
                   ('дължина', 'lon'), ('ширина', 'lat'), ('мобилна', 'mobile'), ('корабна', 'ship'),
                   ('машини', 'machines'), ('Определение от КС', 'ks'))


def section_columns(readme):
    out = []
    for _, label in numbered(part(readme, 'sections')):
        name = next((n for word, n in SECTION_COLUMNS if word in label), None)
        if not name or name in out:
            raise ShapeError(f'readme: непозната колона в sections: {label!r}')
        out.append(name)
    if not {'section', 'rik', 'ekatte', 'place'} <= set(out):
        raise ShapeError(f'readme: sections без очакваните колони: {out}')
    return out


def classify(label):
    """What a numbered point of a protocol form is: 'voters_list', 'added', 'voted', 'invalid', 'none', 'valid',
    or None for the points that are not kept. An unknown point stops the parse."""
    low = re.sub(r'^\S+\s+', '', label).lower() if re.match(r'^([А-Я]\.|\d)', label) else label.lower()
    if low.endswith('общо (о)'):   # the sum of the paper and the machine column next to it
        return None
    if 'не подкрепям' in low:
        return 'none'
    if 'действител' in low and 'недействител' not in low:
        return 'valid' if 'кандидатск' in low else None
    if 'недействител' in low and 'гласове' in low and 'по чл' not in low:
        return 'invalid'
    if 'гласувалите избиратели' in low:
        return 'voted'
    if 'вписани в допълнителната' in low and 'включително и вписаните' not in low:
        return 'added'
    if 'избирателите в' in low and 'при предаването' in low:
        return None if 'включително и вписаните' in low else 'voters_list'
    ignored = ('получени', 'неизползван', 'унищожен', 'недействителните бюлетини', 'недействителните хартиени',
               'намерени', 'намерените', 'потвърдените гласове', 'гласували', 'контролните разписки', 'недействителни бюлетини')
    if any(word in low for word in ignored) or low.startswith(('номер', 'флаг', 'избирателен списък')):
        return None
    raise ShapeError(f'readme: непозната точка на протокол: {label!r}')


def protocol_forms(readme):
    """{form: (is_machine_data, {column (from 0): (category, 'paper'|'machine'|None)})}"""
    block = part(readme, 'protocols')
    out = {}
    pieces = re.split(r'^[ \t]*Формуляр №[ \t]*(\d+)[^\n]*\n', block, flags=re.M)
    for form, body in zip(pieces[1::2], pieces[2::2]):
        # a form that states no voters is not a protocol of the commission: it is the data of a voting machine
        points = [(p, label, classify(label)) for p, label in numbered(body) if p > 4]
        machine_data = not any(c in ('voters_list', 'voted') for _, _, c in points)
        seen, columns = {}, {}
        for position, label, category in points:
            if category is None:
                continue
            side = None
            if category in ('none', 'valid', 'invalid'):
                low = label.lower()
                if machine_data or any(w in low for w in MACHINE_WORDS):
                    side = 'machine'
                elif 'хартиен' in low:
                    side = 'paper'
                else:   # the form lists the paper figure first, then the machine one
                    side = 'machine' if seen.get(category) else 'paper'
                seen[category] = True
            columns[position - 1] = (category, side)
        if not columns:
            raise ShapeError(f'readme: формуляр {form} без нито една позната точка')
        out[form] = (machine_data, columns)
    if not out:
        raise ShapeError('readme: няма описани формуляри на протоколи')
    return out


def votes_layout(readme):
    """(columns before the parties, has the form as first column, size of one party group)."""
    block = part(readme, 'votes')
    prefix = numbered(block)
    m = re.search(r'последователност(.*)', block, re.S)
    if not prefix or not m:
        raise ShapeError('readme: непознато описание на votes.txt')
    group = [g for g in m.group(1).strip().strip('.').split(';') if g.strip()]
    if '№' not in group[0] or len(group) < 2 or (len(group) > 2 and not ('хартиен' in group[2] and 'машина' in group[3])):
        raise ShapeError(f'readme: непозната група в votes.txt: {group}')
    return len(prefix), 'формуляр' in prefix[0][1], len(group), ['решение' in g for g in group]


# ---------------------------------------------------------------- files

def number(value, what):
    if value == '':
        return None
    if not value.isdigit():
        raise ShapeError(f'{what}: не е цяло число: {value!r}')
    return int(value)


def parse_sections(data, columns):
    out = {}
    at = columns.index('address') if 'address' in columns else None
    for n, line in enumerate(lines(data, 'sections'), 1):
        f = line.split(';')
        extra = len(f) - len(columns)
        if extra > 0 and at is not None:   # a ';' inside the address
            f = f[:at] + [';'.join(f[at:at + extra + 1])] + f[at + extra + 1:]
        if len(f) != len(columns):
            raise ShapeError(f'sections ред {n}: {len(f)} полета вместо {len(columns)}')
        row = dict(zip(columns, (v.strip() for v in f)))
        sid = row.pop('section')
        if not re.fullmatch(r'\d{9}', sid) or sid in out:
            raise ShapeError(f'sections ред {n}: невалиден или повторен номер {sid!r}')
        abroad = sid.startswith(ABROAD)
        ekatte = row['ekatte']
        if abroad:
            ekatte = None
        elif re.fullmatch(r'\d{1,5}', ekatte):
            ekatte = ekatte.zfill(5)
        else:
            raise ShapeError(f'sections ред {n}: невалидно ЕКАТТЕ {ekatte!r}')
        flags = {}
        for flag in ('mobile', 'ship'):
            v = row.get(flag, '0')
            if v not in ('0', '1', ''):
                raise ShapeError(f'sections ред {n}: флаг {flag} = {v!r}')
            flags[flag] = v == '1'
        out[sid] = {'rik': row['rik'], 'area': row.get('area') or None, 'ekatte': ekatte, 'place': row['place'],
                    'address': (row.get('address') or '').rstrip(';') or None, 'abroad': abroad,
                    'machines': number(row.get('machines', ''), f'sections ред {n}'), **flags}
    if not out:
        raise ShapeError('sections: празен файл')
    return out


def parse_protocols(data, forms):
    """{section: protocol}. One protocol of the commission per section; rows of machine data add up."""
    own, machine = {}, {}
    for n, line in enumerate(lines(data, 'protocols'), 1):
        f = line.split(';')
        form, sid = f[0], f[1]
        if form not in forms:
            raise ShapeError(f'protocols ред {n}: непознат формуляр {form!r}')
        machine_data, columns = forms[form]
        if max(columns) >= len(f):
            raise ShapeError(f'protocols ред {n}: {len(f)} полета, формуляр {form} описва повече')
        values = {}
        for i, key in columns.items():
            v = number(f[i].strip(), f'protocols ред {n}')
            if v is not None:
                values[key] = values.get(key, 0) + v
        if machine_data:
            slot = machine.setdefault(sid, {})
            for key, v in values.items():
                slot[key] = slot.get(key, 0) + v
        elif sid in own:
            raise ShapeError(f'protocols ред {n}: втори протокол за секция {sid}')
        else:
            own[sid] = (form, values)
    if set(machine) - set(own):
        raise ShapeError(f'protocols: машинни данни без протокол за {sorted(set(machine) - set(own))[:3]}')
    out = {}
    for sid, (form, values) in own.items():
        if sid in machine:   # the machine's own count, not the commission's recount of its receipts
            values = {k: v for k, v in values.items() if k[1] != 'machine'} | machine[sid]
        out[sid] = {'form': form,
                    'voters_list': values.get(('voters_list', None)),
                    'added': values.get(('added', None)),
                    'voted': values.get(('voted', None)),
                    'invalid_paper': values.get(('invalid', 'paper')),
                    'invalid_machine': values.get(('invalid', 'machine')),
                    'none_paper': values.get(('none', 'paper')),
                    'none_machine': values.get(('none', 'machine')),
                    'valid_paper': values.get(('valid', 'paper')),
                    'valid_machine': values.get(('valid', 'machine'))}
    return out


def parse_votes(data, layout, forms):
    """{section: {party number: [all, paper, machine]}}"""
    prefix, has_form, size, added = layout
    out = {}
    seen, rows = set(), 0
    for n, line in enumerate(lines(data, 'votes'), 1):
        f = line.split(';')
        if f[-1] == '' and (len(f) - prefix) % size == 1:   # a ';' after the last group
            f = f[:-1]
        head, rest = f[:prefix], f[prefix:]
        form, sid = (head[0], head[1]) if has_form else (None, head[0])
        if len(f) < prefix or len(rest) % size:
            raise ShapeError(f'votes ред {n}: {len(f)} полета не се делят на групи по {size}')
        if size > 2 and sid in out:
            raise ShapeError(f'votes ред {n}: втори ред за секция {sid}')
        machine_row = form is not None and form in forms and forms[form][0]
        if size == 2 and form not in forms:
            raise ShapeError(f'votes ред {n}: непознат формуляр {form!r}')
        rows += 1
        section = out.setdefault(sid, {})
        in_row = set()
        for i in range(0, len(rest), size):
            party = rest[i]
            values = [number(v, f'votes ред {n}') or 0 for v in rest[i + 1:i + size]]
            if not party.isdigit() or party in in_row:
                raise ShapeError(f'votes ред {n}: партия {party!r} невалидна или повторена')
            in_row.add(party)
            if size == 2:
                total = values[0]
                paper, machine = (0, total) if machine_row else (total, 0)
            else:
                total, paper, machine = values[0], values[1], values[2]
                extra = sum(v for v, is_added in zip(values[3:], added[4:]) if is_added)
                if total != paper + machine + extra:
                    seen.add(sid)
            old = section.setdefault(party, [0, 0, 0])
            old[0] += total
            old[1] += paper
            old[2] += machine
    # ЦИК publishes protocols as the commissions wrote them: a few rows do not add up. Many of them mean the columns
    # were read wrong, and that stops.
    if len(seen) > max(1, rows // 200):
        raise ShapeError(f'votes: общо различно от хартия плюс машина в {len(seen)} секции, напр. {sorted(seen)[:3]}')
    return out, seen


def parse_parties(found):
    """{(rik, number): name}. rik '' is the national list; a row per РИК, where the export gives one, wins."""
    out = {}
    for n, line in enumerate(lines(found['cik_parties'], 'cik_parties') if 'cik_parties' in found else [], 1):
        f = line.split(';')
        if len(f) != 2 or not f[0].isdigit():
            raise ShapeError(f'cik_parties ред {n}: {line!r}')
        out['', f[0]] = ' '.join(f[1].split())
    for n, line in enumerate(lines(found['local_parties'], 'local_parties') if 'local_parties' in found else [], 1):
        f = line.split(';')
        if len(f) != 4 or not f[2].isdigit():
            raise ShapeError(f'local_parties ред {n}: {line!r}')
        out[f[0], f[2]] = ' '.join(f[3].split())
    if not out:
        raise ShapeError('архивът няма списък на партиите')
    return out


def parse_candidates(found):
    """{(rik, party number, candidate number): name}: candidates are public persons in that role."""
    out = {}
    if found.get('local_candidates'):
        for n, line in enumerate(lines(found['local_candidates'], 'local_candidates'), 1):
            f = [v.strip() for v in line.split(';')]
            if f and f[-1] == '':
                f = f[:-1]
            if len(f) != 6 or not f[2].isdigit() or not f[4].isdigit():
                raise ShapeError(f'local_candidates ред {n}: неочаквана форма')
            out[f[0], f[2], f[4]] = ' '.join(f[5].split())
    elif found.get('cik_candidates'):
        for n, line in enumerate(lines(found['cik_candidates'], 'cik_candidates'), 1):
            f = [v.strip() for v in line.split(';')]
            if f and f[-1] == '':
                f = f[:-1]
            if len(f) != 4 or not f[0].isdigit() or not f[2].isdigit():
                raise ShapeError(f'cik_candidates ред {n}: неочаквана форма')
            out['', f[0], f[2]] = ' '.join(f[3].split())
    return out


def parse_preferences(data, sections, has_form):
    """{(rik, party number, candidate number): votes}. The rows without a preference ("Без") are not kept."""
    out = {}
    start = 1 if has_form else 0
    # one row per candidate and section: millions of rows, read one at a time
    for n, line in enumerate(io.TextIOWrapper(io.BytesIO(data), encoding='utf-8-sig', newline=None), 1):
        line = line.rstrip('\n')
        if not line.strip():
            continue
        f = line.split(';')
        if len(f) - start not in (4, 6):
            raise ShapeError(f'preferences ред {n}: {len(f)} полета')
        sid, party, candidate, votes = f[start:start + 4]
        if candidate == 'Без':
            continue
        section = sections.get(sid)
        if section is None or not party.isdigit() or not candidate.isdigit():
            raise ShapeError(f'preferences ред {n}: непозната секция или номер')
        key = section['rik'], party, candidate
        out[key] = out.get(key, 0) + (number(votes, f'preferences ред {n}') or 0)
    return out


def parse(found):
    """Everything of one election from the files of read_zip(). Every section of the list has exactly one protocol
    and one set of votes; anything else stops."""
    readme = text(found['readme'], 'readme').replace('\r\n', '\n')
    forms = protocol_forms(readme)
    layout = votes_layout(readme)
    sections = parse_sections(found['sections'], section_columns(readme))
    protocols = parse_protocols(found['protocols'], forms)
    votes, mismatched = parse_votes(found['votes'], layout, forms)
    for name, keys in (('protocols', protocols), ('votes', votes)):
        missing, unknown = set(sections) - set(keys), set(keys) - set(sections)
        if missing or unknown:
            raise ShapeError(f'{name}: {len(missing)} секции без ред и {len(unknown)} непознати, напр. '
                             f'{sorted(missing | unknown)[:3]}')
    parties = parse_parties(found)
    for sid, row in votes.items():
        for party in row:
            if (sections[sid]['rik'], party) not in parties and ('', party) not in parties:
                raise ShapeError(f'votes: секция {sid}, партия № {party} не е в списъка на партиите')
    preferences = {}
    if found.get('preferences'):
        preferences = parse_preferences(found['preferences'], sections, layout[1])
    return {'sections': sections, 'protocols': protocols, 'votes': votes, 'parties': parties,
            'candidates': parse_candidates(found), 'preferences': preferences, 'mismatched': mismatched}


def party_name(data, rik, number_):
    """The national list names a party the same way everywhere; the lists of the РИК are read for the numbers it
    does not have (independent candidates)."""
    local = data['parties'].get((rik, number_))
    national = data['parties'].get(('', number_))
    if local and (not national or local.startswith(('ИК ', 'Инициативен комитет'))):
        return local
    return national or local


def totals(data):
    """The national figures of one election, as the result page of ЦИК states them. A figure with no value in any
    protocol is None, not zero."""
    def add(*keys):
        got = [p[k] for p in data['protocols'].values() for k in keys if p[k] is not None]
        return sum(got) if got else None
    parties = {}
    for sid, row in data['votes'].items():
        rik = data['sections'][sid]['rik']
        for no, (total, _, _) in row.items():
            name = party_name(data, rik, no)
            parties[name] = parties.get(name, 0) + total
    return {'sections': len(data['sections']), 'voters_list': add('voters_list'), 'voted': add('voted'),
            'invalid': add('invalid_paper', 'invalid_machine'), 'none': add('none_paper', 'none_machine'),
            'valid': sum(parties.values()), 'parties': parties}
