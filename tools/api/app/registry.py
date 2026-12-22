"""The resources of the API: one SQL file per view in db/views, with its dataset, key and title in the first lines.

A resource is added by adding a file. The file name is the name of the view (api_v1.<name>) and of the address
(/v1/data/<name>). The key is unique in the view and is the order of the pages."""
import re
from dataclasses import dataclass
from pathlib import Path

VIEWS = Path(__file__).resolve().parent.parent / 'db' / 'views'
# names that the query of a resource keeps for itself
RESERVED = ('after', 'limit', 'format', 'fields')


@dataclass(frozen=True)
class Resource:
    name: str
    dataset: str
    title: str
    key: tuple
    sql: str


def parse(path):
    text = path.read_text(encoding='utf-8')
    head = dict(re.findall(r'^-- (dataset|title|key): (.+)$', text, re.M))
    if set(head) != {'dataset', 'title', 'key'} or not re.fullmatch(r'[a-z][a-z0-9_]*', path.stem):
        raise ValueError(f'{path.name}: the first lines name the dataset, the title and the key')
    return Resource(path.stem, head['dataset'].strip(), head['title'].strip(),
                    tuple(k.strip() for k in head['key'].split(',')), text)


def load():
    return {r.name: r for r in map(parse, sorted(VIEWS.glob('*.sql')))}
