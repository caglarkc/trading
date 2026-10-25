#!/usr/bin/env python3
"""Free-source raw history archive. No trading, news, or paid API calls.

SQLite checkpoints and immutable gzip blobs are deliberately separate from the
later normalized dataset. A response is archived before its cursor advances.
"""
import argparse
import csv
import datetime as dt
import fcntl
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

UTC = dt.timezone.utc
CATALOGS = {
    'nasdaq': 'https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt',
    'otherlisted': 'https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt',
    'sec_tickers': 'https://www.sec.gov/files/company_tickers_exchange.json',
    'tiingo_symbols': 'https://apimedia.tiingo.com/docs/tiingo/daily/supported_tickers.zip',
}


class Archive:
    def __init__(self, root, start, end):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = (self.root / 'collector.lock').open('a')
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.db = sqlite3.connect(self.root / 'manifest.sqlite3')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          PRAGMA journal_mode=WAL;
          PRAGMA synchronous=FULL;
          CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
          CREATE TABLE IF NOT EXISTS responses(
            id INTEGER PRIMARY KEY,job_id INTEGER,provider TEXT,symbol TEXT,
            observed_at TEXT,request TEXT,http_status INTEGER,sha256 TEXT,
            path TEXT,rows INTEGER,first_time TEXT,last_time TEXT);
          CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY,provider TEXT,symbol TEXT,payload TEXT,
            state TEXT DEFAULT 'pending',due REAL DEFAULT 0,attempted REAL DEFAULT 0,
            failures INTEGER DEFAULT 0,error TEXT,
            UNIQUE(provider,symbol));
          CREATE TABLE IF NOT EXISTS requests(provider TEXT,at REAL);
          CREATE INDEX IF NOT EXISTS requests_at ON requests(provider,at);
          CREATE INDEX IF NOT EXISTS responses_path ON responses(path);
          CREATE TABLE IF NOT EXISTS cloud_blobs(
            path TEXT PRIMARY KEY,drive_file_id TEXT,batch_id TEXT,verified_at TEXT);
        ''')
        config = json.dumps({'start': start, 'end': end}, sort_keys=True)
        old = self.db.execute("SELECT value FROM settings WHERE key='range'").fetchone()
        if old and old[0] != config:
            raise ValueError('Use a separate archive root for another date range')
        self.db.execute("INSERT OR IGNORE INTO settings VALUES('range',?)", (config,))
        self.start, self.end = start, end
        for name, url in CATALOGS.items():
            self.enqueue('catalog', name, {'url': url})
        # Backfill the new source without refetching catalogs or changing old cursors.
        self.db.execute("""INSERT OR IGNORE INTO jobs(provider,symbol,payload)
            SELECT 'alpaca_minute',symbol,'{}' FROM jobs WHERE provider='twelve_minute'""")
        self.db.commit()

    def enqueue(self, provider, symbol, payload):
        self.db.execute('INSERT OR IGNORE INTO jobs(provider,symbol,payload) VALUES(?,?,?)',
                        (provider, symbol, json.dumps(payload)))

    def fetch(self, provider, url):
        # Count attempts durably, including failures and requests interrupted by a crash.
        now = time.time()
        self.db.execute('INSERT INTO requests VALUES(?,?)', (provider, now))
        self.db.commit()
        headers = {
            'User-Agent': 'Trading historical research alicaglarkocer@gmail.com',
            'Accept-Encoding': 'identity'}
        if provider == 'alpaca_minute':
            headers.update({'APCA-API-KEY-ID': os.environ['APCA_API_KEY_ID'],
                            'APCA-API-SECRET-KEY': os.environ['APCA_API_SECRET_KEY']})
        req = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.urlopen(req, timeout=35)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read(24 * 1024 * 1024 + 1)
            if len(body) > 24 * 1024 * 1024:
                raise ValueError('Response exceeds bounded archive size')
            return response.code, body

    def save(self, job, url, status, body, rows=0, first=None, last=None):
        digest = hashlib.sha256(body).hexdigest()
        rel = Path('raw') / job['provider'] / digest[:2] / (digest + '.gz')
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        archived = self.db.execute('SELECT 1 FROM cloud_blobs WHERE path=?', (str(rel),)).fetchone()
        if not dest.exists() and not archived:
            temp = dest.with_suffix('.tmp')
            with temp.open('wb') as handle:
                handle.write(gzip.compress(body, compresslevel=6, mtime=0))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, dest)
            descriptor = os.open(dest.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        parts = urllib.parse.urlsplit(url)
        query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query)
                 if k.lower() not in ('apikey', 'api_key', 'token')]
        safe_url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
        self.db.execute('''INSERT INTO responses(job_id,provider,symbol,observed_at,
            request,http_status,sha256,path,rows,first_time,last_time)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)''', (job['id'], job['provider'], job['symbol'],
            dt.datetime.now(UTC).isoformat(), safe_url, status, digest, str(rel), rows, first, last))

    def seed(self, name, body):
        symbols = set()
        if name in ('nasdaq', 'otherlisted'):
            for row in csv.DictReader(io.StringIO(body.decode()), delimiter='|'):
                symbol = row.get('Symbol') or row.get('ACT Symbol', '')
                if symbol and not symbol.startswith('File Creation') and row.get('Test Issue') == 'N':
                    symbols.add(symbol)
        elif name == 'tiingo_symbols':
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                info = archive.infolist()[0]
                if info.file_size > 64 * 1024 * 1024:
                    raise ValueError('Catalog expansion exceeds limit')
                rows = csv.DictReader(io.TextIOWrapper(archive.open(info)))
                for row in rows:
                    if (row['exchange'] in ('NASDAQ', 'NYSE', 'NYSE ARCA', 'NYSE MKT', 'AMEX', 'BATS')
                        and row['priceCurrency'] == 'USD'
                        and row['assetType'] in ('Stock', 'ETF')
                        and row['startDate'] and row['startDate'] <= self.end
                        and row['endDate'] >= self.start):
                        symbols.add(row['ticker'])
        else:
            data = json.loads(body)
            if not data.get('data') or 'cik' not in data.get('fields', []):
                raise ValueError('Invalid SEC ticker catalog')
            for record in data['data']:
                company = dict(zip(data['fields'], record))
                cik = str(company['cik']).zfill(10)
                self.enqueue('sec_identity', cik,
                             {'url': 'https://data.sec.gov/submissions/CIK' + cik + '.json'})
        # These are source-native identifiers; no inferred cross-provider merging.
        for symbol in sorted(symbols, key=lambda s: (s not in ('QQQ', 'TQQQ', 'EWC', 'SPY'), s)):
            self.enqueue('yahoo_daily', symbol, {})
            self.enqueue('twelve_minute', symbol, {'end': self.end + ' 23:59:59'})
            self.enqueue('alpaca_minute', symbol, {})

    def ready_at(self, provider, now):
        last = self.db.execute('SELECT max(at) FROM requests WHERE provider=?', (provider,)).fetchone()[0] or 0
        spacing = 9 if provider == 'twelve_minute' else 2
        if provider == 'alpaca_minute':
            spacing = 0.4
        due = last + spacing
        if provider == 'twelve_minute':
            day = dt.datetime.fromtimestamp(now, UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            count = self.db.execute('SELECT count(*) FROM requests WHERE provider=? AND at>=?',
                                    (provider, day)).fetchone()[0]
            if count >= 750:
                due = max(due, day + 86400 + 60)
            if not os.environ.get('TWELVE_DATA_API_KEY'):
                due = max(due, now + 3600)
        if provider == 'alpaca_minute':
            if not all(os.environ.get(k) for k in ('APCA_API_KEY_ID', 'APCA_API_SECRET_KEY')):
                return now + 3600
            recent = self.db.execute('SELECT count(*) FROM requests WHERE provider=? AND at>?',
                                     (provider, now - 60)).fetchone()[0]
            if recent >= 180:
                due = max(due, now + 60)
        return due

    def process(self, job):
        provider, symbol = job['provider'], job['symbol']
        payload = json.loads(job['payload'])
        if provider in ('catalog', 'sec_identity'):
            url = payload['url']
        elif provider == 'yahoo_daily':
            start = int(dt.datetime.fromisoformat(self.start).replace(tzinfo=UTC).timestamp())
            end = int((dt.datetime.fromisoformat(self.end).replace(tzinfo=UTC) + dt.timedelta(days=1)).timestamp())
            query = urllib.parse.urlencode({'period1': start, 'period2': end, 'interval': '1d',
                                           'events': 'div,splits,capitalGains', 'includeAdjustedClose': 'true'})
            # Yahoo uses hyphens for share classes. Raw catalog retains original symbol.
            url = 'https://query1.finance.yahoo.com/v8/finance/chart/' + urllib.parse.quote(symbol.replace('.', '-'), safe='') + '?' + query
        elif provider == 'alpaca_minute':
            query = {'symbols': symbol, 'timeframe': '1Min', 'start': self.start + 'T00:00:00Z',
                     'end': self.end + 'T23:59:59Z', 'feed': 'sip', 'adjustment': 'raw',
                     'asof': '-', 'sort': 'asc', 'limit': 10000}
            if payload.get('page_token'):
                query['page_token'] = payload['page_token']
            url = 'https://data.alpaca.markets/v2/stocks/bars?' + urllib.parse.urlencode(query)
        else:
            query = urllib.parse.urlencode({'symbol': symbol, 'interval': '1min',
                'start_date': self.start + ' 00:00:00', 'end_date': payload['end'],
                'outputsize': 5000, 'timezone': 'UTC', 'order': 'DESC',
                'adjust': 'none', 'prepost': 'false',
                'apikey': os.environ['TWELVE_DATA_API_KEY']})
            url = 'https://api.twelvedata.com/time_series?' + query
        status, body = self.fetch(provider, url)
        if status != 200:
            # Persist no error bodies: authentication providers may reflect secrets.
            raise ValueError('HTTP_' + str(status))
        rows, first, last, next_end, next_token = 0, None, None, None, None
        terminal_state = 'done'
        if provider == 'catalog':
            self.seed(symbol, body)
        elif provider == 'sec_identity':
            data = json.loads(body)
            if 'filings' in data:
                rows = len(data['filings'].get('recent', {}).get('accessionNumber', []))
                for older in data['filings'].get('files', []):
                    if older.get('filingTo', '') >= self.start and older.get('filingFrom', '') <= self.end:
                        name = older['name']
                        if '/' in name or not name.startswith('CIK'):
                            raise ValueError('Invalid SEC archive filename')
                        self.enqueue('sec_identity', name,
                                     {'url': 'https://data.sec.gov/submissions/' + name})
            elif 'accessionNumber' in data:
                rows = len(data['accessionNumber'])
            else:
                raise ValueError('Invalid SEC company filing metadata')
        elif provider == 'yahoo_daily':
            chart = json.loads(body)['chart']
            if chart.get('error') or not chart.get('result'):
                raise ValueError('Yahoo unavailable identifier')
            result = chart['result'][0]
            stamps = result.get('timestamp', [])
            if not stamps:
                raise ValueError('No daily observations; coverage unresolved')
            rows = len(stamps)
            first = dt.datetime.fromtimestamp(min(stamps), UTC).isoformat()
            last = dt.datetime.fromtimestamp(max(stamps), UTC).isoformat()
        elif provider == 'alpaca_minute':
            data = json.loads(body)
            bars = data.get('bars')
            if not isinstance(bars, dict) or set(bars) - {symbol}:
                raise ValueError('Alpaca response contains unexpected instrument')
            values = bars.get(symbol, [])
            next_token = data.get('next_page_token')
            if next_token and (not isinstance(next_token, str) or next_token == payload.get('page_token')):
                raise ValueError('Nonadvancing Alpaca pagination token')
            rows = len(values)
            if values:
                stamps = [v['t'] for v in values]
                first, last = min(stamps), max(stamps)
                if first < self.start + 'T00:00:00Z' or last > self.end + 'T23:59:59Z':
                    raise ValueError('Alpaca page outside requested time range')
                for value in values:
                    if not all(field in value for field in ('o', 'h', 'l', 'c', 'v', 't')):
                        raise ValueError('Incomplete Alpaca OHLCV row')
            elif not payload.get('page_token') and not next_token:
                terminal_state = 'unavailable'
        else:
            data = json.loads(body)
            if data.get('status') != 'ok':
                raise ValueError('TWELVE_' + str(data.get('code', 'invalid_response')))
            meta, values = data.get('meta', {}), data.get('values', [])
            if (meta.get('symbol', '').upper() != symbol.upper()
                or meta.get('interval') != '1min' or meta.get('exchange_timezone') is None
                or meta.get('currency') != 'USD'
                or meta.get('mic_code') not in ('XNAS', 'XNMS', 'XNYS', 'ARCX', 'XASE', 'BATS', 'EDGX', 'EDGA', 'XNCM', 'XNGS', 'XNMS')):
                raise ValueError('Minute metadata does not match requested identifier')
            if not values:
                raise ValueError('No minute observations; coverage unresolved')
            stamps = [v['datetime'] for v in values]
            first, last, rows = min(stamps), max(stamps), len(stamps)
            if first < self.start or last > payload['end'] or first >= payload['end']:
                raise ValueError('Nonadvancing or out of range minute page')
            for value in values:
                for field in ('open', 'high', 'low', 'close', 'volume'):
                    if field not in value:
                        raise ValueError('Incomplete OHLCV row')
            # A partial page exhausts this source's range, not proof of full history.
            if rows == 5000 and first[:10] > self.start:
                next_end = (dt.datetime.fromisoformat(first) - dt.timedelta(seconds=1)).isoformat(sep=' ')
        self.save(job, url, status, body, rows, first, last)
        if next_end:
            payload['end'] = next_end
        if next_token:
            payload['page_token'] = next_token
        self.db.execute('UPDATE jobs SET state=?,payload=?,failures=0,error=NULL WHERE id=?',
                        ('pending' if next_end or next_token else terminal_state, json.dumps(payload), job['id']))
        self.db.commit()
        print(json.dumps({'provider': provider, 'symbol': symbol, 'rows': rows,
                          'first': first, 'last': last, 'more': bool(next_end or next_token)}), flush=True)

    def step(self):
        if shutil.disk_usage(self.root).free < 10 * 1024**3:
            print('PAUSED: less than 10 GiB disk free; checkpoints retained', flush=True)
            return False
        now = time.time()
        job = None
        for provider in ('catalog', 'sec_identity', 'yahoo_daily', 'twelve_minute', 'alpaca_minute'):
            if self.ready_at(provider, now) > now:
                continue
            job = self.db.execute("SELECT * FROM jobs WHERE provider=? AND state='pending' AND due<=? ORDER BY CASE WHEN symbol IN ('QQQ','TQQQ','EWC','SPY') THEN 0 ELSE 1 END,attempted,id LIMIT 1",
                                  (provider, now)).fetchone()
            if job:
                break
        if job is None:
            return False
        self.db.execute('UPDATE jobs SET attempted=? WHERE id=?', (now, job['id']))
        self.db.commit()
        try:
            self.process(job)
        except Exception as exc:
            self.db.rollback()
            # Exception messages may contain request URLs. Only known safe categories persist.
            category = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            if 'http' in category.lower() and not category.startswith('HTTP_'):
                category = type(exc).__name__
            category = category[:120]
            failures = job['failures'] + 1
            due = now + min(86400, 60 * 2**min(failures, 10))
            if category in ('HTTP_429', 'TWELVE_429'):
                due = now + (65 if job['provider'] == 'alpaca_minute' else 86400)
                # Back off the entire provider, not just one symbol.
                self.db.execute("UPDATE jobs SET due=max(due,?) WHERE provider=? AND state='pending'", (due, job['provider']))
            if category in ('HTTP_401', 'HTTP_403') and job['provider'] in ('alpaca_minute', 'twelve_minute'):
                due = now + 3600
                self.db.execute("UPDATE jobs SET due=max(due,?) WHERE provider=? AND state='pending'", (due, job['provider']))
            self.db.execute('UPDATE jobs SET failures=?,error=?,due=?,state=? WHERE id=?',
                            (failures, category, due, 'blocked' if failures >= 5 else 'pending', job['id']))
            self.db.commit()
            print(json.dumps({'provider': job['provider'], 'symbol': job['symbol'], 'error': category}), flush=True)
        return True

    def report(self):
        return {
            'range': {'start': self.start, 'end': self.end},
            'jobs': [dict(row) for row in self.db.execute('SELECT provider,state,count(*) AS count FROM jobs GROUP BY provider,state')],
            'responses': dict(self.db.execute('SELECT count(*) AS files,coalesce(sum(rows),0) AS observations FROM responses').fetchone()),
            'free_bytes': shutil.disk_usage(self.root).free,
            'coverage_note': 'Source availability only; done does not certify complete historical universe or event coverage.',
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--start', default='2023-10-25')
    parser.add_argument('--end', default='2026-10-23')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--max-steps', type=int, default=0)
    args = parser.parse_args()
    if args.status:
        # Read-only status can run while the collector holds its single-writer lock.
        db = sqlite3.connect('file:' + str(Path(args.root) / 'manifest.sqlite3') + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        print(json.dumps({'jobs': [dict(r) for r in db.execute('SELECT provider,state,count(*) AS count FROM jobs GROUP BY provider,state')],
                          'responses': [dict(r) for r in db.execute('SELECT provider,count(*) AS responses,sum(rows) AS observations FROM responses GROUP BY provider')]}, indent=2))
        return
    archive = Archive(args.root, args.start, args.end)
    steps = 0
    while not args.max_steps or steps < args.max_steps:
        if archive.step():
            steps += 1
        else:
            time.sleep(2)


if __name__ == '__main__':
    main()
