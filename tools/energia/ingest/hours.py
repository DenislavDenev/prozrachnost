"""The hours of one day in Bulgaria: 24, but 23 and 25 on the two days the clock moves. Hour n of a source is the n-th
hour after local midnight, so the position in its list is enough and nothing is guessed."""
import datetime as dt
from zoneinfo import ZoneInfo

SOFIA = ZoneInfo('Europe/Sofia')
HOUR = dt.timedelta(hours=1)


def of_day(day):
    """The start of every hour of `day`, in UTC."""
    start, end = (dt.datetime.combine(d, dt.time(), SOFIA).astimezone(dt.timezone.utc)
                  for d in (day, day + dt.timedelta(days=1)))
    return [start + i * HOUR for i in range(int((end - start) / HOUR))]
