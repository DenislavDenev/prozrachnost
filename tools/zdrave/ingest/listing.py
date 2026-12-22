"""The links of the files on the pages of НЗОК. A link is taken from the page as it is, never built."""
import html
import re
from urllib.parse import unquote

from .config import SITE
from .pipeline import ShapeError

LINK = re.compile(r'href="(/upload/(\d+)/([^"]+))"')
# the pages of a year also carry other documents and other payments; these are named and left out
OTHER = re.compile(r'чл\. ?5|т\.? ?7а|\bнур\b|госр|утвърдени гс', re.I)


def links(page):
    """[(upload number, address, file name)] ordered by the upload number: a later upload has a higher one."""
    found = {(int(n), SITE + href, unquote(name)) for href, n, name in LINK.findall(html.unescape(page.decode('utf-8')))}
    return sorted(found)


def bmp_category(name):
    """care, devices, drugs; None for a file that is not a payment to hospitals. An unknown name is a ShapeError."""
    n = name.lower().replace('_', ' ')
    if not n.endswith('.pdf') or OTHER.search(n):
        return None
    if 'медицински изделия' in n or re.search(r'\bми\b', n):
        return 'devices'
    if 'лек' in n or re.search(r'\bлп\b', n):
        return 'drugs'
    if 'болнична медицинска помощ' in n or re.search(r'\bбмп\b', n):
        return 'care'
    raise ShapeError(f'непознат файл на страницата: {name}')


def bmp(page):
    out = [(n, url, name) for n, url, name in links(page) if bmp_category(name)]
    if not out:
        raise ShapeError('на страницата няма нито един файл с плащания по лечебни заведения')
    return out


def sebra(page):
    out = [(n, url, name) for n, url, name in links(page) if name.lower().endswith(('.xlsx', '.xls'))]
    if not out:
        raise ShapeError('на страницата няма нито един файл за СЕБРА')
    return out


def pls(page):
    out = [(n, url, name) for n, url, name in links(page)
           if 'pls' in name.lower() and name.lower().endswith('.xlsx') and 'prilojenie_pri' not in name.lower()]
    if not out:
        raise ShapeError('на страницата няма нито един файл с изменения на лекарствения списък')
    return out
