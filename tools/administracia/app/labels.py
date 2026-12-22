"""The words of the pages. The numbers live in the database."""
from ingest.iisda import CATEGORIES

MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември']
STATUSES = {'received': 'Прието на платформата', 'awaiting': 'Очаква регистрация', 'processing': 'В процес на обработка',
            'approved': 'Одобрено', 'partial': 'Частично одобрено', 'refused': 'Неодобрено', 'no_info': 'Информацията не съществува',
            'no_decision': 'Непроизнесено в срок', 'forwarded': 'Препратено по компетентност', 'reopened': 'Възобновено',
            'not_considered': 'Оставено без разглеждане'}
KINDS = {'person': 'физическо лице', 'legal': 'юридическо лице'}
OUTCOMES = {'on_time': 'в срок', 'late': 'след срока', 'overdue': 'просрочено', 'open': 'в срока за отговор'}
REASONS = {'secret': 'класифицирана или друга защитена тайна', 'third_party': 'интересите на трето лице',
           'given_before': 'предоставена през последните 6 месеца', 'other': 'друго основание'}
STATES = {'ok': 'наред', 'held': 'задържан до второ четене', 'invalid': 'невалиден отговор'}
SOURCES = {'foi-rss': ('ЗДОИ: емисия с новите заявления', 'https://pitay.government.bg/applications.rss'),
           'foi-detail': ('ЗДОИ: страниците на заявленията', 'https://pitay.government.bg/application'),
           'foi-list': ('ЗДОИ: списък на всички заявления', 'https://pitay.government.bg/application'),
           'foi-stats': ('ЗДОИ: статистика и броячи на платформата', 'https://pitay.government.bg/statistic'),
           'iisda': ('Административен регистър (ИИСДА)', 'https://iisda.government.bg/ras/adm_structures'),
           'ombudsman': ('Омбудсман: регистър на жалбите', 'https://www.ombudsman.bg/?go=page&pageId=46')}

PITAY = 'https://pitay.government.bg/'
IISDA = 'https://iisda.government.bg/ras/adm_structures'
OMBUDSMAN = 'https://www.ombudsman.bg/?go=page&pageId=46'

HELP = {
    'overdue': dict(title='Просрочено', text='Няма решение, а срокът на платформата е минал, или платформата сама означава заявлението като непроизнесено в срок. Срокът е от източника и може да е удължен законно. Просрочие не е отказ.',
                    example='Пример: заявление със срок 10 май без решение към 20 май е просрочено.', source=PITAY),
    'ontime': dict(title='В срок', text='Дял на заявленията с крайно решение не по-късно от срока, от тези, за които платформата дава и срок, и дата на решение.',
                   example='Пример: 8 от 10 такива заявления в срок са 80%.', source=PITAY),
    'staff': dict(title='Щатна численост', text='Длъжностите по щатното разписание на структурата, както ги обявява регистърът, включително незаетите.',
                  example='Пример: щат 40 и 4 незаети значи 36 заети бройки.', source=IISDA),
    'vacant': dict(title='Незаети места', text='Щатни бройки без назначен служител към деня на четене.',
                   example='Пример: 4 незаети от 40 са 10%.', source=IISDA),
}
