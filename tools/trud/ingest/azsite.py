"""The two pages of АЗ that lead to a file: the list of the monthly bulletins (year, then months) and the page of one
month with the links to its files."""
import re
from urllib.parse import urljoin

from .pipeline import ShapeError

NAMES = ['Януари', 'Февруари', 'Март', 'Април', 'Май', 'Юни', 'Юли', 'Август', 'Септември', 'Октомври', 'Ноември', 'Декември']


def months(html):
    """{(year, month): address of its page}."""
    page = html.decode('utf-8', 'replace')
    out, year = {}, None
    for m in re.finditer(r'<a href="javascript:;">\s*(\d{4})\s*</a>|'
                         r'<a href="(https://www\.az\.government\.bg/bg/stats/view/2/\d+/)">\s*([^<]+?)\s*</a>', page):
        if m[1]:
            year = int(m[1])
        elif year and m[3] in NAMES:
            key = (year, NAMES.index(m[3]) + 1)
            if out.get(key, m[2]) != m[2]:
                raise ShapeError(f'две страници за {key}')
            out[key] = m[2]
    if len(out) < 100:
        raise ShapeError(f'в списъка с бюлетините има само {len(out)} месеца')
    return out


def appendix(html, base):
    """(address, extension) of Приложение №1 on the page of one month."""
    found = set(re.findall(r'href="(/web/files/StatsFile/[^"]*/prilojenie-ei1\.(xlsx|xls|pdf))"', html.decode('utf-8', 'replace')))
    if len(found) != 1:
        raise ShapeError(f'на страницата на месеца няма точно едно Приложение №1 ({len(found)})')
    path, ext = found.pop()
    return urljoin(base, path), ext
