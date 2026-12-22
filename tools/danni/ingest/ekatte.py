"""EKATTE of НСИ (the JSON archive): regions, oblasts, municipalities, settlements. Every file is checked for its
shape before any row is returned; an unknown or missing field stops the load."""
import hashlib
import io
import json
import zipfile

from pipeline import ShapeError

FOOTER = {'Дата и час на изготвяне на справката', 'Данните са актуални към'}

# file -> (key field, required fields, optional fields, the columns kept in the landing zone)
FILES = {
    'ek_reg1.json': ('region', {'region', 'nuts1', 'name', 'name_en'}, {'document'}, ('region', 'name', 'name_en')),
    'ek_reg2.json': ('region', {'region', 'nuts1', 'nuts2', 'name', 'name_en'}, {'document'}, ('region', 'name', 'name_en')),
    'ek_obl.json': ('oblast', {'oblast', 'ekatte', 'name', 'name_en', 'nuts3', 'nuts2', 'nuts1'},
                    {'region', 'document', 'full_name_bul'},
                    ('oblast', 'ekatte', 'name', 'name_en', 'nuts3', 'nuts2', 'nuts1')),
    'ek_obst.json': ('obshtina', {'obshtina', 'ekatte', 'name', 'name_en', 'nuts3'},
                     {'nuts1', 'nuts2', 'category', 'document', 'full_name_bul'},
                     ('obshtina', 'ekatte', 'name', 'name_en', 'nuts3', 'category')),
    'ek_atte.json': ('ekatte', {'ekatte', 't_v_m', 'name', 'oblast', 'obshtina', 'nuts3'},
                     {'kmetstvo', 'kind', 'category', 'altitude', 'document', 'abc', 'name_en', 'text', 'nuts1', 'nuts2',
                      'oblast_name', 'obshtina_name'},
                     ('ekatte', 't_v_m', 'name', 'name_en', 'oblast', 'obshtina', 'kmetstvo', 'kind', 'category',
                      'altitude', 'document', 'nuts3')),
}
# fewer rows than this is a truncated file, not a reform of the country
MINIMUM = {'ek_reg1.json': 2, 'ek_reg2.json': 6, 'ek_obl.json': 28, 'ek_obst.json': 260, 'ek_atte.json': 5000}
INTEGERS = {'kind', 'category', 'altitude', 'document'}


class Partial(ShapeError):
    """A file of the archive has fewer rows than the country has. НСИ at times publishes the archive with
    ek_atte.json cut to one settlement and the footer (13 of the 45 daily reads from 28.09 to 24.11.2026, the first
    on 15.10); the other files are whole."""


class ShortSettlements(Partial):
    """The archive has a valid but incomplete settlement list with an as-of date."""


def parse(raw, settlements=None):
    """{file name: {key: row}} for the five files. Raises Partial when a file is cut short at the source and
    ShapeError on anything else unexpected."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            missing = FILES.keys() - set(z.namelist())
            members = {name: z.read(name) for name in FILES.keys() - missing}
    except (ValueError, KeyError, zipfile.BadZipFile) as e:
        raise ShapeError('Невалиден архив ЕКАТТЕ') from e
    # НСИ published the archive on 17.12.2026 with ek_atte.json only; all five missing is another file, not a cut one
    if missing:
        error = Partial if members else ShapeError
        raise error(f'Архивът на ЕКАТТЕ е без {", ".join(sorted(missing))}')
    out = {}
    for name, (key, required, optional, keep) in FILES.items():
        try:
            records = json.loads(members[name])
        except (ValueError, UnicodeError) as e:
            # Two independent NSI reads on 05.12.2026 returned this exact member,
            # ending halfway through the kmetstvo field. Keep the last complete read.
            if name == 'ek_atte.json' and hashlib.sha256(members[name]).hexdigest() == (
                    '65d52564315817e15799c221a7d3696cdf75acd6061f7544aef5535d75bb4ad6'):
                raise Partial(f'{name}: файлът е отрязан в стойността на kmetstvo') from e
            raise ShapeError('Невалиден архив ЕКАТТЕ') from e
        rows = {}
        if not isinstance(records, list):
            raise ShapeError(f'{name}: не е списък')
        if name == 'ek_atte.json' and settlements is not None:
            reported = records
            try:
                records = json.loads(settlements)
            except (ValueError, UnicodeError) as e:
                raise ShapeError('Невалиден отделен файл на ЕКАТТЕ') from e
            if (not isinstance(records, list) or not records or not isinstance(records[-1], dict)
                    or set(records[-1]) != FOOTER or not reported or not isinstance(reported[-1], dict)
                    or set(reported[-1]) != FOOTER or not reported[-1]['Данните са актуални към']
                    or reported[-1]['Данните са актуални към'] != records[-1]['Данните са актуални към']):
                raise ShapeError('ЕКАТТЕ: различна или липсваща дата на актуалност')
            by_code = {row['ekatte']: row for row in records if isinstance(row, dict) and isinstance(row.get('ekatte'), str)}
            if any(by_code.get(row['ekatte']) != row for row in reported[:-1]):
                raise ShapeError('ЕКАТТЕ: несъвпадащ запис в двата източника')
        for row in records:
            if not isinstance(row, dict):
                raise ShapeError(f'{name}: ред, който не е запис')
            if set(row) == FOOTER:
                continue
            if not required <= row.keys() or row.keys() - required - optional:
                raise ShapeError(f'{name}: променена схема ({sorted(set(row) ^ required)[:5]})')
            if not all(isinstance(row[k], str) and row[k].strip() for k in required):
                raise ShapeError(f'{name}: празно или нетекстово задължително поле в {row.get(key)!r}')
            for k in INTEGERS & row.keys():
                if row[k] is not None and (isinstance(row[k], bool) or not isinstance(row[k], int)):
                    raise ShapeError(f'{name}: {k} не е цяло число в {row[key]!r}')
            if row[key] in rows:
                raise ShapeError(f'{name}: дублиран ключ {row[key]!r}')
            rows[row[key]] = {k: row.get(k) for k in keep}
        if len(rows) < MINIMUM[name]:
            error = Partial
            if (name == 'ek_atte.json' and settlements is None and rows and len(records) == len(rows) + 1
                    and set(records[-1]) == FOOTER and isinstance(records[-1]['Данните са актуални към'], str)):
                error = ShortSettlements
            raise error(f'{name}: {len(rows)} реда, очаквани поне {MINIMUM[name]} (непълен файл при източника)')
        out[name] = rows
    municipalities, oblasts = out['ek_obst.json'], out['ek_obl.json']
    for r in out['ek_atte.json'].values():
        if len(r['ekatte']) != 5 or not r['ekatte'].isdigit():
            raise ShapeError(f"ek_atte.json: невалиден ЕКАТТЕ {r['ekatte']!r}")
        if r['obshtina'] not in municipalities or r['oblast'] not in oblasts or r['obshtina'][:3] != r['oblast']:
            raise ShapeError(f"ek_atte.json: {r['ekatte']} сочи към непозната община или област")
    for r in municipalities.values():
        if r['obshtina'][:3] not in oblasts or r['ekatte'] not in out['ek_atte.json']:
            raise ShapeError(f"ek_obst.json: {r['obshtina']} е без област или без център в ek_atte.json")
    return out
