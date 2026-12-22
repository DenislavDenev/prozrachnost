"""Writing one read: its rows into the landing zone and into the clean tables, in the transaction of pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added."""
import datetime as dt

from . import geo, quakes


def replace(conn, table, scope, keys, values, rows, load_id, now):
    """The current rows of `table` within `scope` become `rows` {key: values}: an unchanged row stays, a changed one is
    superseded and added anew, one that is gone is superseded."""
    columns = [*keys, *values]
    where = ''.join(f' AND {c} = %s' for c in scope)
    current = {tuple(r[:len(keys)]): tuple(r[len(keys):]) for r in conn.execute(
        f'SELECT {", ".join(columns)} FROM {table} WHERE superseded_at IS NULL{where}', list(scope.values()))}
    ended = [k for k, v in current.items() if rows.get(k) != v]
    for key in ended:
        conn.execute(f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'
                     + ''.join(f' AND {c} = %s' for c in keys), [now, *scope.values(), *key])
    new = [(k, v) for k, v in rows.items() if current.get(k) != v]
    if new:
        names = [*scope, *[c for c in columns if c not in scope], 'load_id', 'first_seen_at']
        with conn.cursor().copy(f'COPY {table} ({", ".join(names)}) FROM STDIN') as copy:
            for key, value in new:
                row = dict(zip(columns, (*key, *value)))
                copy.write_row([scope[c] if c in scope else row[c] for c in names[:-2]] + [load_id, now])


def copy_rows(conn, table, columns, rows):
    with conn.cursor().copy(f'COPY {table} ({", ".join(columns)}) FROM STDIN') as copy:
        for row in rows:
            copy.write_row(row)


# ---------------------------------------------------------------- earthquakes

def read_quakes(conn, load_id):
    return {str(e): {'time': t.astimezone(dt.timezone.utc).isoformat(), 'lat': la, 'lon': lo, 'depth': d, 'mag': m, 'region': g}
            for e, t, la, lo, d, m, g in conn.execute('''SELECT event_id, occurred, lat, lon, depth_km, mag, region
                FROM sreda_src.niggg_event WHERE load_id = %s''', (load_id,))}


def write_quakes(read_at):
    """The events of one read of data.xml, added to everything seen before. An event younger than the window that is no
    longer there is marked gone (older ones leave the file by rule and stay)."""
    def write(conn, load_id, rows):
        copy_rows(conn, 'sreda_src.niggg_event', ['load_id', 'event_id', 'occurred', 'lat', 'lon', 'depth_km', 'mag', 'region'],
                  ((load_id, int(k), e['time'], e['lat'], e['lon'], e['depth'], e['mag'], e['region']) for k, e in rows.items()))
        places = dict(conn.execute('SELECT eik, municipality_code FROM core.municipality'))
        since = read_at - dt.timedelta(days=quakes.WINDOW_DAYS - 1)
        current = {str(r[0]): r[1:] for r in conn.execute('''SELECT event_id, quake_id, occurred_at, lat, lon, depth_km, mag,
              region, first_seen_at, gone_at FROM sreda.quake
            WHERE superseded_at IS NULL AND (event_id = ANY(%s) OR occurred_at >= %s)''', ([int(k) for k in rows], since))}
        for key, e in rows.items():
            when = dt.datetime.fromisoformat(e['time'])
            old = current.get(key)
            first = read_at
            if old:
                quake_id, *values, first, gone = old
                if values == [when, e['lat'], e['lon'], e['depth'], e['mag'], e['region']]:
                    if gone:
                        conn.execute('UPDATE sreda.quake SET gone_at = NULL WHERE quake_id = %s', (quake_id,))
                    continue
                conn.execute('UPDATE sreda.quake SET superseded_at = %s WHERE quake_id = %s', (read_at, quake_id))
            eik = geo.municipality_of(float(e['lat']), float(e['lon']))
            x, y = geo.map_point(float(e['lat']), float(e['lon']))
            conn.execute('''INSERT INTO sreda.quake (event_id, occurred_at, lat, lon, depth_km, mag, region, municipality_code,
                  map_x, map_y, load_id, first_seen_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                         (int(key), when, e['lat'], e['lon'], e['depth'], e['mag'], e['region'], places[eik] if eik else None,
                          x, y, load_id, first))
        for key, old in current.items():
            if key not in rows and old[-1] is None:   # `current` holds no older event
                conn.execute('UPDATE sreda.quake SET gone_at = %s WHERE quake_id = %s', (read_at, old[0]))
    return write


# ---------------------------------------------------------------- fires

def read_fires(conn, load_id):
    out = {}
    for key, fires, area, crown, value in conn.execute(
            'SELECT row_key, fires, area_dka, crown_dka, value FROM sreda_src.iag_row WHERE load_id = %s', (load_id,)):
        out[key] = {'value': value} if fires is None else {'fires': int(fires), 'area': area, 'crown': crown}
    return out


def write_fires(month, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'sreda_src.iag_row', ['load_id', 'month', 'row_key', 'fires', 'area_dka', 'crown_dka', 'value'],
                  ((load_id, month, k, r.get('fires'), r.get('area'), r.get('crown'), r.get('value')) for k, r in rows.items()))
        total = rows['total']
        replace(conn, 'sreda.fire_month', {'month': month}, ['month'], ['fires', 'area_dka', 'crown_dka'],
                {(month,): (total['fires'], total['area'], total['crown'])}, load_id, now)
        replace(conn, 'sreda.fire_oblast', {'month': month}, ['oblast_code'], ['fires', 'area_dka', 'crown_dka'],
                {(k.split(':', 1)[1],): (r['fires'], r['area'], r['crown']) for k, r in rows.items() if k.startswith('oblast:')},
                load_id, now)
        replace(conn, 'sreda.fire_breakdown', {'month': month}, ['section', 'category'], ['value'],
                {tuple(k.split(':', 1)): (r['value'],) for k, r in rows.items() if k != 'total' and not k.startswith('oblast:')},
                load_id, now)
    return write


# ---------------------------------------------------------------- gamma

def read_gamma(conn, load_id):
    return {station: {'network': network, 'n': n, 'station': station, 'value': v, 'note': note,
                      'measured_at': at.isoformat()}
            for network, n, station, v, note, at in conn.execute('''SELECT network, row_no, station, value_usvh, note,
                measured_at FROM sreda_src.gamma_row WHERE load_id = %s''', (load_id,))}


def write_gamma(network, measured_at, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'sreda_src.gamma_row', ['load_id', 'network', 'row_no', 'station', 'value_usvh', 'note', 'measured_at'],
                  ((load_id, network, r['n'], r['station'], r['value'], r['note'], measured_at) for r in rows.values()))
        day = measured_at.date()
        replace(conn, 'sreda.gamma_reading', {'measured_on': day, 'network': network}, ['station'],
                ['value_usvh', 'note', 'measured_at'],
                {(r['station'],): (r['value'], r['note'], measured_at) for r in rows.values()}, load_id, now)
    return write


# ---------------------------------------------------------------- air

def bulletin_rows(exceedances, dataset_uri, resource_uri):
    """The rows of one day: a counter row (a day without exceedances is still a day) and one row per exceedance."""
    rows = {'day': {'exceedances': len(exceedances), 'dataset_uri': dataset_uri, 'resource_uri': resource_uri}}
    for station, pollutant, averaging, ratio, threshold, unit in exceedances:
        rows[f'{station}|{pollutant}|{averaging}'] = {'station': station, 'pollutant': pollutant, 'averaging': averaging,
                                                      'ratio': ratio, 'threshold': threshold, 'unit': unit}
    return rows


def read_bulletin(conn, load_id):
    head = conn.execute('SELECT dataset_uri, resource_uri FROM sreda_src.air_bulletin WHERE load_id = %s', (load_id,)).fetchone()
    found = conn.execute('''SELECT station, pollutant, averaging, ratio, threshold, unit FROM sreda_src.air_bulletin_row
        WHERE load_id = %s''', (load_id,)).fetchall()
    return bulletin_rows(found, *head)


def write_bulletin(day, now):
    def write(conn, load_id, rows):
        head = rows['day']
        found = [r for k, r in rows.items() if k != 'day']
        conn.execute('INSERT INTO sreda_src.air_bulletin (load_id, day, dataset_uri, resource_uri) VALUES (%s,%s,%s,%s)',
                     (load_id, day, head['dataset_uri'], head['resource_uri']))
        copy_rows(conn, 'sreda_src.air_bulletin_row', ['load_id', 'station', 'pollutant', 'averaging', 'ratio', 'threshold', 'unit'],
                  ((load_id, r['station'], r['pollutant'], r['averaging'], r['ratio'], r['threshold'], r['unit']) for r in found))
        replace(conn, 'sreda.air_day', {'day': day}, ['day'], ['exceedances', 'dataset_uri', 'resource_uri'],
                {(day,): (head['exceedances'], head['dataset_uri'], head['resource_uri'])}, load_id, now)
        replace(conn, 'sreda.air_exceedance', {'day': day}, ['station', 'pollutant', 'averaging'], ['ratio', 'threshold', 'unit'],
                {(r['station'], r['pollutant'], r['averaging']): (r['ratio'], r['threshold'], r['unit']) for r in found}, load_id, now)
    return write


def quarter_rows(q, dataset_uri, resource_uri):
    """The rows of one quarterly table, keyed by station and metric; an unnamed row keeps its own number."""
    scope = {'period_from': q['from'].isoformat(), 'period_to': q['to'].isoformat(), 'pollutant': q['pollutant'],
             'averaging': q['averaging'], 'unit': q['unit'], 'dataset_uri': dataset_uri, 'resource_uri': resource_uri}
    rows, unnamed = {}, 0
    for station, metric, threshold, value in q['rows']:
        if not station:
            unnamed += 1
        key = f'{station}|{metric}' if station else f'|{metric}|{unnamed}'
        rows[key] = {**scope, 'station': station, 'metric': metric, 'threshold': threshold, 'value': value}
    return rows


def read_quarter(conn, load_id):
    rows, unnamed = {}, 0
    for f, t, pollutant, averaging, unit, station, metric, threshold, value, ds, res in conn.execute(
            '''SELECT period_from, period_to, pollutant, averaging, unit, station, metric, threshold, value, dataset_uri,
                 resource_uri FROM sreda_src.air_stat_row WHERE load_id = %s ORDER BY row_no''', (load_id,)):
        if not station:
            unnamed += 1
        rows[f'{station}|{metric}' if station else f'|{metric}|{unnamed}'] = {
            'period_from': f.isoformat(), 'period_to': t.isoformat(), 'pollutant': pollutant, 'averaging': averaging,
            'unit': unit, 'dataset_uri': ds, 'resource_uri': res, 'station': station, 'metric': metric,
            'threshold': threshold, 'value': value}
    return rows


def write_quarter(now):
    def write(conn, load_id, rows):
        columns = ['period_from', 'period_to', 'pollutant', 'averaging', 'unit', 'station', 'metric', 'threshold', 'value',
                   'dataset_uri', 'resource_uri']
        copy_rows(conn, 'sreda_src.air_stat_row', ['load_id', 'row_no', *columns],
                  ((load_id, n, *(r[c] for c in columns)) for n, r in enumerate(rows.values(), 1)))
        first = next(iter(rows.values()))
        scope = {'period_from': dt.date.fromisoformat(first['period_from']), 'period_to': dt.date.fromisoformat(first['period_to']),
                 'pollutant': first['pollutant'], 'averaging': first['averaging']}
        replace(conn, 'sreda.air_stat', scope, ['station', 'metric'],
                ['unit', 'threshold', 'value', 'dataset_uri', 'resource_uri'],
                {(r['station'], r['metric']): (r['unit'], r['threshold'], r['value'], r['dataset_uri'], r['resource_uri'])
                 for r in rows.values() if r['station']}, load_id, now)
    return write
