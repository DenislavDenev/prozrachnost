"""The 28 oblasts as core.oblast names them, and the other spellings the three sources use."""
from .pipeline import ShapeError

OBLASTS = ('Благоевград', 'Бургас', 'Варна', 'Велико Търново', 'Видин', 'Враца', 'Габрово', 'Добрич', 'Кърджали',
           'Кюстендил', 'Ловеч', 'Монтана', 'Пазарджик', 'Перник', 'Плевен', 'Пловдив', 'Разград', 'Русе', 'Силистра',
           'Сливен', 'Смолян', 'София (столица)', 'София област', 'Стара Загора', 'Търговище', 'Хасково', 'Шумен', 'Ямбол')
ALIASES = {'гр.София': 'София (столица)', 'Софийска': 'София област',           # АЗ
           'София-град': 'София (столица)', 'София-област': 'София област',     # НОИ
           'София(столица)': 'София (столица)', 'София': 'София област'}        # НСИ


def oblast(name):
    name = ' '.join(str(name).split())
    name = ALIASES.get(name, name)
    if name not in OBLASTS:
        raise ShapeError(f'непозната област: {name}')
    return name


def all_present(found):
    if sorted(found) != sorted(OBLASTS):
        missing = sorted(set(OBLASTS) - set(found))
        raise ShapeError(f'областите не са 28 различни (липсват: {", ".join(missing) or "няма"}; редове: {len(found)})')
