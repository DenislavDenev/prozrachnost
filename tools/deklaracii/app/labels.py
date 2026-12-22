"""The words of the pages."""

SECTIONS = {
    'property': 'Имоти', 'property_transfer': 'Прехвърлени имоти', 'vehicle': 'Превозни средства и техника',
    'vehicle_transfer': 'Прехвърлени превозни средства', 'cash': 'Налични пари', 'account': 'Банкови сметки',
    'receivable': 'Вземания', 'debt': 'Задължения', 'investment': 'Фондове, инвестиции и криптовалути',
    'security': 'Ценни книжа', 'share': 'Дялове в дружества', 'share_transfer': 'Прехвърлени дялове', 'income': 'Доходи',
    'collateral': 'Обезпечения и разходи', 'expense': 'Разходи, платени от други', 'company': 'Участие в дружества',
    'manager': 'Управление и контрол на дружества', 'sole_trader': 'Едноличен търговец', 'contract': 'Договори с лица',
    'related': 'Свързани лица',
}

# (field, column title), in the order they are shown; a column with no value in a table is left out
COLUMNS = [
    ('kind', 'Вид'), ('make', 'Марка'), ('company_name', 'Дружество'), ('role', 'Участие'), ('municipality', 'Община'),
    ('area', 'Площ'), ('built_m2', 'Застроена, кв.м'), ('year_acquired', 'Година'), ('belongs_to', 'На кого'),
    ('share', 'Дял или идеална част'), ('amount', 'Сума'), ('equivalent', 'Равностойност'), ('family_amount', 'Доход на съпруг/партньор'),
    ('holdings', 'Брой'), ('basis', 'Основание'), ('origin', 'Произход на средствата'), ('interest_pct', 'Лихва, %'),
    ('party', 'Насрещна страна'), ('in_bg', 'В страната'), ('abroad', 'В чужбина'), ('by_declarant', 'От декларатора'),
    ('for_declarant', 'За декларатора'), ('by_family', 'От семейството'), ('for_family', 'За семейството'),
    ('third_parties', 'Трето лице'),
]
NUMERIC = {'area', 'built_m2', 'year_acquired', 'amount', 'equivalent', 'family_amount', 'holdings', 'interest_pct'}

BELONGS = {'declarant': 'декларатора', 'family': 'член на семейството'}
PARTY = {'bank': 'банка', 'company': 'юридическо лице', 'other': 'лице, което не се назовава',
         'unnamed': 'без правна форма, не се показва'}
FORMS = {'PublicPerson': 'Имущество и доходи', 'PublicPersonDekl2': 'Интереси (към встъпване)',
         'PublicPersonDekl3': 'Интереси'}
TYPES = {'annual': 'годишна', 'entry': 'при встъпване в длъжност', 'vacate': 'при освобождаване от длъжност'}

SOURCES = {'list': ('Годишните списъци (list.xml)', 'https://register.cacbg.bg/'),
           'decl': ('Декларациите (XML)', 'https://register.cacbg.bg/')}
STATES = {'ok': 'наред', 'held': 'задържан до второ четене', 'invalid': 'невалиден отговор'}
# the lists of declarations with a mismatch: links only, we do not read them yet
MISMATCH = [('2024', 'https://register.cacbg.bg/2024f1/index.html'), ('2023', 'https://register.cacbg.bg/2023f1/index.html'),
            ('2022', 'https://register.cacbg.bg/2022f1/index.html')]
