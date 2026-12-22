"""The words of the pages: names of months, pollutants, measures, networks and sources. The numbers live in the database."""
from ingest.config import DATASET_URL, FIRES_URL, GAMMA_URL

MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември']
POLLUTANTS = {'PM10': 'ФПЧ10', 'PM2.5': 'ФПЧ2,5', 'SO2': 'SO₂ (серен диоксид)', 'NO2': 'NO₂ (азотен диоксид)',
              'CO': 'CO (въглероден оксид)', 'O3': 'O₃ (озон)', 'C6H6': 'бензен'}
AVERAGING = {'1h': 'средночасова', '24h': 'средноденонощна', '8h': '8-часова'}
# the columns of the quarterly tables of ИАОС
METRICS = {'hours': 'Средночасови данни, брой', 'days': 'Дни с данни, брой', 'means_8h': '8-часови стойности, брой',
           'over': 'Превишения на нормата', 'over_upper_assessment': 'Над горния оценъчен праг',
           'over_info': 'Над прага за информиране', 'over_alert': 'Над алармения праг',
           'over_tolerance': 'Над нормата с допустимото отклонение', 'days_over': 'Дни с превишение', 'max': 'Най-висока стойност',
           'mean': 'Средна за тримесечието'}
METRIC_ORDER = list(METRICS)
NETWORKS = {'national': 'Страната', 'kozloduy': '30 km зона на АЕЦ Козлодуй', 'sofia': 'София'}
# the sections of the breakdowns of ИАГ, with their measure
SECTIONS = {'vegetation': ('Растителност', 'декара'), 'kind': ('Вид на пожара', 'декара'),
            'ownership': ('Собственост', 'декара'), 'cause': ('Причини', 'пожара')}
STATES = {'ok': 'наред', 'held': 'задържан до второ четене', 'invalid': 'невалиден отговор'}
SOURCES = {'quakes': ('Земетресения, НИГГГ-БАН', 'https://ndc.niggg.bas.bg/'),
           'fires': ('Горски пожари, ИАГ', FIRES_URL), 'gamma': ('Гама фон, АЯР', GAMMA_URL),
           'air-bulletin': ('Дневен бюлетин за въздуха, ИАОС', DATASET_URL),
           'air-quarter': ('Тримесечни таблици за въздуха, ИАОС', DATASET_URL)}
# the places НИГГГ writes in English; any other stays as written
REGIONS = {'Bulgaria': 'България', 'Greece': 'Гърция', 'Aegean Sea': 'Егейско море', 'western Turkey': 'Западна Турция',
           'near the coast of western Turkey': 'край брега на Западна Турция', 'Republic of North Macedonia': 'Северна Македония',
           'Greece-Bulgaria border region': 'границата между Гърция и България', 'Romania': 'Румъния',
           'Dodecanese Islands, Greece': 'Додеканези, Гърция'}


def region(name):
    return REGIONS.get(name, name)


# the hints behind "?": a definition, an example that is only an illustration, and where it comes from
HELP = {
    'mag': dict(title='Магнитуд', text='Колко силно е самото земетресение в огнището. Скалата е логаритмична: всяка следваща цяла стъпка е около 32 пъти повече освободена енергия.',
                example='Пример: трус с магнитуд 4 освобождава около 32 пъти повече енергия от трус с магнитуд 3.', source='https://ndc.niggg.bas.bg/'),
    'depth': dict(title='Дълбочина', text='На колко километра под повърхността е огнището. Плиткият трус се усеща по-силно на повърхността от дълбокия със същия магнитуд.',
                  example='Пример: 5 km е плитко, 100 km е дълбоко.', source='https://ndc.niggg.bas.bg/'),
    'usvh': dict(title='µSv/h', text='Микросиверта на час: мярка за дозата гама-лъчение във въздуха. Стойността на АЯР е средна за последните 24 часа.',
                 example='Според АЯР естественият фон в България е от 0,06 до 0,40 µSv/h.', source=GAMMA_URL),
    'exceedance': dict(title='Превишение, в пъти', text='Колко пъти измерената стойност надхвърля прага на нормата. Бюлетинът посочва само станциите с превишение.',
                       example='Пример: праг 50 µg/m³ и 1,4 пъти означава около 70 µg/m³.', source=DATASET_URL),
    'pm10': dict(title='ФПЧ10', text='Фини прахови частици с диаметър до 10 микрометра. Нормата за денонощие е 50 µg/m³.',
                 example='Зимата праховите частици обикновено са повече заради отоплението.', source=DATASET_URL),
    'norm': dict(title='Праг и норма', text='Средночасова и средноденонощна норма се отнасят за стойността, осреднена за един час или за едно денонощие. 8-часовата е за средната от осем поредни часа.',
                 example='Серният диоксид има две норми: за час и за денонощие.', source=DATASET_URL),
    'crown': dict(title='Върхов пожар', text='Пожар, който гори в короните на дърветата. Разпространява се бързо и е по-трудно за гасене от низовия, който гори по земята.',
                  example='Площта от върхови пожари е включена в общата опожарена площ.', source=FIRES_URL),
}
