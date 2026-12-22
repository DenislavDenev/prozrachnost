"""What may leave a free-text cell of a declaration.

A declaration is written by hand. Any free-text cell may hold the name of a relative, a seller, a lender or an
address, so none of them is ever stored as written. A cell becomes one of: a word of a closed list, a number, a year,
a share, the name of a legal entity, or a flag that something else stood there."""
import re
from decimal import Decimal, InvalidOperation

OTHER = 'друго'


def squash(text):
    return ' '.join((text or '').split())


def _vocabulary(text, words):
    """The first category whose pattern occurs, or "друго". Empty stays None."""
    value = squash(text).casefold()
    if not value or value in ('-', 'х', 'x', '0', 'не', 'няма'):
        return None
    for label, pattern in words:
        if re.search(pattern, value):
            return label
    return OTHER


PROPERTY = [('апартамент', r'апартамент|\bап\.'), ('къща', r'къщ'), ('вила', r'вил[аи]'), ('гараж', r'гараж'),
            ('паркомясто', r'парко ?място|паркинг'), ('земеделска земя', r'нив|лозе|овощ|ливад|пасищ|мера|земед'),
            ('гора', r'гор[аи]'), ('дворно място', r'двор'), ('парцел', r'парцел|упи|урегулиран|поземлен'),
            ('склад', r'склад'), ('офис', r'офис'), ('магазин', r'магазин|търговски обект'), ('ателие', r'атели'),
            ('мазе или таван', r'маз[ае]|таван|избен'), ('сграда', r'сграда|постройка|етаж')]
VEHICLE = [('лек автомобил', r'лек|автомобил|кола|джип|мпс'), ('мотоциклет', r'мотор|мотоцикл|скутер|мотопед'),
           ('товарен автомобил', r'товар|камион|ван'), ('ремарке или каравана', r'ремарк|караван|кемпер'),
           ('земеделска техника', r'трактор|комбайн|инвентар|прикач'), ('плавателен съд', r'лодк|яхт|джет|катер|кораб'),
           ('въздухоплавателно средство', r'самолет|хеликоптер|дрон|планер'), ('АТВ', r'атв|четириколес|бъги')]
BASIS = [('покупко-продажба', r'покуп|продаж|купув|купен|закуп'), ('дарение', r'дар[еяи]'),
         ('наследство', r'наслед|завещ'), ('замяна', r'замян|замен'), ('делба', r'делб'),
         ('строителство', r'стро[ея]|суперфици|обезщетение за строеж'), ('реституция', r'реституц|възстанов|земеделска реформа'),
         ('лизинг', r'лизинг'), ('кредит или заем', r'кредит|заем|ипотек'), ('приватизация', r'приватиз'),
         ('съдебно решение или давност', r'съдеб|решение|давност|констатив'), ('брак', r'сиo|съпружеска|брак'),
         ('договор', r'договор')]
ORIGIN = [('заплата и трудови доходи', r'заплат|трудов|възнагражд|осигурител|хонорар'), ('пенсия', r'пенси'),
          ('спестявания', r'спестяв|лични средства|собствени средства'), ('кредит или заем', r'кредит|заем|ипотек'),
          ('лизинг', r'лизинг'), ('дарение', r'дар[еяи]'), ('наследство', r'наслед'), ('продажба на имущество', r'продаж'),
          ('дивидент или дружество', r'дивид|девид|дружество|бизнес|фирм'), ('наем или рента', r'наем|рент'),
          ('земеделие', r'земедел|субсид'), ('обезщетение', r'обезщет|застрах')]
DEBT = [('ипотечен кредит', r'ипотеч|жилищ'), ('потребителски кредит', r'потребител'), ('кредитна карта', r'карта'),
        ('овърдрафт', r'овърдрафт|overdraft'), ('лизинг', r'лизинг|лиззинг'), ('кредит', r'кредит'), ('заем', r'заем'),
        ('данъци и такси', r'данък|такс|глоб')]
RECEIVABLE = [('заем', r'заем|кредит'), ('продажна цена', r'продаж|сделк'), ('наем', r'наем|рент'),
              ('дивидент', r'дивид'), ('менителница или чек', r'менител|запис на заповед|чек'), ('депозит', r'депозит|влог')]
SECURITY = [('акции', r'акц'), ('облигации', r'облигац'), ('дялове', r'дял'), ('държавни ценни книжа', r'дцк|държавн'),
            ('компенсаторни инструменти', r'компенсатор|бонов')]
COVER = [('данъчно облекчение', r'данъч'), ('ипотека', r'ипотек'), ('залог', r'залог'), ('поръчителство', r'поръчител'),
         ('застраховка', r'застрах'), ('гаранция', r'гаранц')]
EXPENSE = [('обучение', r'обуч|такса за уч|курс|семинар'), ('пътуване', r'пътуван|самолет|билет|екскурз|почивк|командир'),
           ('лечение', r'лечен|медиц|здрав'), ('друг разход', r'плащан|разход')]
INCOME = [('пенсия', r'пенси'), ('дивидент', r'дивид|девид'), ('рента', r'рент|аренд'), ('наем', r'наем'),
          ('лихва', r'лихв'), ('обезщетение', r'обезщет'), ('субсидия', r'субсид'), ('социално плащане', r'майчин|помощ'),
          ('хонорар или възнаграждение', r'хонорар|възнагражд|заплат|граждански договор'),
          ('продажба', r'продаж'), ('дарение', r'дар[еяи]'), ('наследство', r'наслед')]
# The income lines the form itself prints: they are kept as written.
FORM_INCOME = ('Годишна данъчна основа', 'Доходи от непреработена растителна и животинска продукция',
               'Доходи от дивиденти по чл.38', 'Облагаем доход', 'Други доходи')
# The group headers the form itself prints in front of a block of rows.
GROUPS = ('I. Облагаем доход', 'II. Други доходи', 'Обучение', 'Пътуване извън страната', 'Други плащания',
          'Разходи за обучение')
ROLE = [('управител', r'управител'), ('прокурист', r'прокурист'), ('член на съвет', r'член|съвет|директор|председател'),
        ('съдружник или акционер', r'съдруж|акционер|едноличен собственик')]

MAKES = [('Audi', r'audi|ауди'), ('BMW', r'bmw|бмв'), ('Mercedes-Benz', r'mercedes|мерц|мерс[еи]дес'),
         ('Volkswagen', r'volkswagen|\bvw\b|фолксваген|фолцваген|голф|пасат'), ('Toyota', r'toyota|тойота'),
         ('Skoda', r'skoda|шкода'), ('Opel', r'opel|опел'), ('Ford', r'ford|форд'), ('Renault', r'renault|рено'),
         ('Peugeot', r'peugeot|пежо'), ('Citroen', r'citro|ситроен'), ('Nissan', r'nissan|нисан'),
         ('Mitsubishi', r'mitsubishi|мицубиши'), ('Mazda', r'mazda|мазда'), ('Honda', r'honda|хонда'),
         ('Hyundai', r'hyundai|хюндай|хундай'), ('Kia', r'\bkia\b|киа'), ('Dacia', r'dacia|дачия'), ('Fiat', r'fiat|фиат'),
         ('Volvo', r'volvo|волво'), ('Suzuki', r'suzuki|сузуки'), ('Subaru', r'subaru|субару'), ('Lexus', r'lexus|лексус'),
         ('Land Rover', r'land rover|range rover|ланд ?ровър|рейндж'), ('Porsche', r'porsche|порше'), ('Jeep', r'\bjeep\b|чероки'),
         ('Chevrolet', r'chevrolet|шевролет'), ('Seat', r'\bseat\b|сеат'), ('Lada', r'\blada\b|лада|ваз\b'),
         ('Москвич', r'москвич'), ('Yamaha', r'yamaha|ямаха'), ('Piaggio', r'piaggio|пиаджо'), ('Kawasaki', r'kawasaki|кавазаки')]


def make_of(text):
    """The make of a vehicle from a closed list; anything else written in the cell stays unsaid."""
    found = _vocabulary(text, MAKES)
    return 'друга марка' if found == OTHER else found


def category(text, words):
    return _vocabulary(text, words)


def group_label(text):
    value = squash(text)
    for prefix in GROUPS:
        if value.startswith(prefix):
            return value
    return None


def income_label(text):
    value = squash(text)
    if not value:
        return None
    if value.startswith(FORM_INCOME):
        return value
    found = _vocabulary(value, INCOME)
    return found if found and found != OTHER else 'друг доход'


_LEGAL_FORM = re.compile(
    r'(?<![\w])(ЕООД|ООД|ЕАД|АДСИЦ|АД|КДА|КД|СД|ЕТ|ДЗЗД|ДП|ЮЛНЦ|кооперация|фондация|сдружение|банка|холдинг|'
    r'застрахователно|Ltd|LLC|GmbH|Inc|Limited|S\.A\.|SRL|S\.R\.L\.|OOD|EOOD|EAD|AD|Bank)(?![\w])|'
    r'БАНК|Банк|банк|Булбанк', re.IGNORECASE)
_NOT_A_NAME = re.compile(r'\d{10}|@|(?<!\w)(ул|бул|жк|ж\.к|ап|вх|ет)\.\s')
# a date or a word about people makes it a sentence, not a name: such a sentence may name anyone
_SENTENCE = re.compile(r'\d{1,2}\.\d{1,2}[\s.]+\d{4}|(?<!\w)(съм|съпруг\w*|член на|управител\w*|собственик\w*|чрез|'
                       r'притежав\w*|дъщеря|син|майка|баща|брат|сестра|г-н|г-жа|на името)(?!\w)', re.IGNORECASE)


def company(text):
    """The text as the name of a legal entity, or None: without a legal form it may be a person."""
    value = squash(text)
    if not value or len(value) > 120 or _NOT_A_NAME.search(value) or _SENTENCE.search(value) or not _LEGAL_FORM.search(value):
        return None
    return value


def eik_valid(eik):
    """The check digit of a ЕИК of 9 or 13 digits."""
    d = [int(x) for x in eik]

    def digit(part, first, second):
        r = sum(a * b for a, b in zip(part, first)) % 11
        if r == 10:
            r = sum(a * b for a, b in zip(part, second)) % 11 % 10
        return r

    if len(d) not in (9, 13) or digit(d[:8], range(1, 9), range(3, 11)) != d[8]:
        return False
    return len(d) == 9 or digit(d[8:12], (2, 7, 3, 5), (4, 9, 5, 7)) == d[12]


def eik_in(text):
    """A ЕИК the declarant wrote in the cell. Never looked up by the name of the company."""
    for found in re.findall(r'(?<!\d)(\d{13}|\d{9})(?!\d)', text or ''):
        if eik_valid(found):
            return found
    return None


def number(text):
    """(value, unreadable). Spaces between thousands are allowed; anything else is not guessed."""
    value = squash(text).replace(' ', '')
    if not value or value == '-':
        return None, False
    value = re.sub(r'(лв\.?|лева|евро|eur|bgn|€|\.?кв\.?м\.?)$', '', value, flags=re.IGNORECASE)
    if not re.fullmatch(r'\d{1,13}([.,]\d{1,4})?', value):
        return None, True
    try:
        return Decimal(value.replace(',', '.')), False
    except InvalidOperation:
        return None, True


def share(text):
    value = squash(text)
    return value if value and len(value) <= 30 and re.fullmatch(r'[\d.,/ %]+|ид\.ч\.|СИО', value) else None


def year(text):
    value = squash(text).rstrip('г. ')
    return int(value) if re.fullmatch(r'(19|20)\d\d', value) else None


CURRENCIES = {'лв': 'BGN', 'лв.': 'BGN', 'лева': 'BGN', 'bgn': 'BGN', 'евро': 'EUR', 'eur': 'EUR', '€': 'EUR',
              'щ.д.': 'USD', 'долари': 'USD', 'usd': 'USD', 'chf': 'CHF', 'gbp': 'GBP'}


def currency(text):
    value = squash(text)
    if not value:
        return None
    if re.fullmatch(r'[A-Za-z]{3}', value):
        return value.upper()
    return CURRENCIES.get(value.casefold())


def yes(text):
    value = squash(text).casefold()
    if not value:
        return None
    if value.startswith(('да', 'yes')) or value in ('x', 'х', '+'):
        return True
    return False if value.startswith(('не', 'no')) or value in ('0', '-') else None
