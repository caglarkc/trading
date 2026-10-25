#!/usr/bin/env python3
"""Bounded historical-data access checks; no purchases or full archive ingestion.

Run on the intended collection host. HTTP success alone is not data validation.
Authenticated products without configured credentials remain unverified.
"""
import argparse
import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

CAP = 4 * 1024 * 1024
USER_AGENT = "Trading historical research access check contact alicaglarkocer@gmail.com"


def fetch(url, headers=None, payload=None, cap=CAP):
    request_headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    request_headers.update(headers or {})
    data = None if payload is None else json.dumps(payload).encode()
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    started = time.monotonic()
    req = urllib.request.Request(url, headers=request_headers, data=data)
    try:
        response = urllib.request.urlopen(req, timeout=22)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        body = response.read(cap + 1)
        meta = {"http_status": response.code, "bytes_read": len(body),
                "seconds": round(time.monotonic() - started, 3),
                "content_type": response.headers.get("Content-Type"),
                "content_encoding": response.headers.get("Content-Encoding"),
                "content_range": response.headers.get("Content-Range"),
                "content_length": response.headers.get("Content-Length"),
                "read_capped": len(body) > cap,
                "sample_sha256": hashlib.sha256(body[:cap]).hexdigest()}
    return meta, body[:cap]


def spec(name, provider, kind, url, mode, **extra):
    return dict(name=name, provider=provider, kind=kind, url=url, mode=mode, **extra)


def check(s):
    result = {k: v for k, v in s.items() if k not in ("mode", "payload", "headers")}
    if s["mode"] == "account":
        result.update(status="not_tested_no_account", detail="No configured account/entitlement; product-page reachability is not archive access.")
        return result
    try:
        meta, body = fetch(s["url"], s.get("headers"), s.get("payload"), s.get("cap", CAP))
        result.update(meta)
        if meta["http_status"] not in (200, 206):
            result["status"] = "credentials_required" if s["mode"] == "auth" and meta["http_status"] in (400, 401, 403) else "http_error"
            # No request contains credentials. Do not persist response bodies.
            return result
        if s["mode"] == "auth":
            result.update(status="unauthenticated_response_unverified", detail="Response without credentials does not establish paid data entitlement.")
            return result
        if meta["read_capped"] and s["mode"] != "zip_prefix":
            raise ValueError("response exceeds bounded validation cap")
        mode = s["mode"]
        if mode == "submissions":
            d = json.loads(body)
            if not d.get("cik") or "recent" not in d.get("filings", {}):
                raise ValueError("not SEC company submissions")
            rows = d["filings"]["recent"]
            result["sample"] = {"cik": d["cik"], "recent_filings": len(rows["accessionNumber"]), "older_files": len(d["filings"].get("files", []))}
            candidates = [i for i, day in enumerate(rows["filingDate"]) if day.startswith("2023") and day <= "2023-10-25" and rows["form"][i] == "10-Q"]
            if not candidates:
                for older in d["filings"].get("files", []):
                    if older["filingFrom"] <= "2023-10-25" and older["filingTo"] >= "2023-01-01":
                        old_meta, old_body = fetch("https://data.sec.gov/submissions/" + older["name"])
                        if old_meta["http_status"] != 200 or old_meta["read_capped"]:
                            raise ValueError("older SEC submission list unavailable")
                        rows = json.loads(old_body)
                        candidates = [i for i, day in enumerate(rows["filingDate"]) if day.startswith("2023") and day <= "2023-10-25" and rows["form"][i] == "10-Q"]
                        if candidates:
                            break
            if not candidates:
                raise ValueError("2023 original filing not located")
            index = candidates[0]
            accession = rows["accessionNumber"][index]
            url = f"https://www.sec.gov/Archives/edgar/data/{int(d['cik'])}/{accession.replace('-', '')}/{rows['primaryDocument'][index]}"
            filing_meta, filing_body = fetch(url)
            result["original_filing"] = dict(filing_meta, url=url, accession=accession, filing_date=rows["filingDate"][index])
            if filing_meta["http_status"] != 200 or filing_meta["read_capped"] or b"<html" not in filing_body.lower():
                raise ValueError("original 2023 filing HTML unavailable")
        elif mode == "facts":
            d = json.loads(body)
            dates = [v["filed"] for f in d["facts"].get("us-gaap", {}).values() for series in f["units"].values() for v in series if "filed" in v]
            if not dates:
                raise ValueError("no filed XBRL facts")
            result["sample"] = {"earliest_filed": min(dates), "latest_filed": max(dates), "filed_years": sorted(set(x[:4] for x in dates))}
        elif mode == "boc":
            observations = json.loads(body)["observations"]
            dates = [v["d"] for v in observations if "FXUSDCAD" in v]
            if not dates:
                raise ValueError("no FXUSDCAD observations")
            result["sample"] = {"observations": len(dates), "first_date": min(dates), "last_date": max(dates), "frequency": "daily"}
        elif mode == "statcan":
            d = json.loads(body)
            if d.get("status") != "SUCCESS" or not str(d.get("object", "")).startswith("https://www150.statcan.gc.ca/"):
                raise ValueError("no StatCan download URL")
            m, b = fetch(d["object"], {"Range": "bytes=0-1023"}, cap=1024)
            result["download_sample"] = m
            if m["http_status"] not in (200, 206) or not b.startswith(b"PK"):
                raise ValueError("table ZIP not accessible")
            result["sample"] = {"zip_signature": True, "note": "Latest table; historical release vintages not established."}
        elif mode == "gdelt":
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                member = z.infolist()[0]
                if member.file_size > 32 * 1024 * 1024:
                    raise ValueError("uncompressed ZIP exceeds validation cap")
                lines = z.read(member).decode("utf-8").splitlines()
            fields = lines[0].split("\t")
            if len(fields) < 50:
                raise ValueError("not GDELT event rows")
            result["sample"] = {"rows": len(lines), "columns": len(fields), "first_event_date": fields[1], "first_record_date_added": fields[-2], "bodies_included": False,
                                "note": "Event occurrence date may precede the archive date; replay must gate on first-known/publication time."}
        elif mode == "ccnews":
            manifest = gzip.decompress(body).decode().splitlines()
            if not manifest or not manifest[0].startswith("crawl-data/CC-NEWS/"):
                raise ValueError("not CC-NEWS WARC manifest")
            m, b = fetch("https://data.commoncrawl.org/" + manifest[0], {"Range": "bytes=0-524287"}, cap=524288)
            result["warc_sample"] = m
            if m["http_status"] not in (200, 206) or not b.startswith(b"\x1f\x8b"):
                raise ValueError("WARC object not accessible")
            remaining = b
            article = None
            for _ in range(30):
                decoder = zlib.decompressobj(31)
                record = decoder.decompress(remaining, 4 * 1024 * 1024)
                if not decoder.eof:
                    break
                remaining = decoder.unused_data
                if b"\r\n\r\n" not in record:
                    continue
                warc_header, payload = record.split(b"\r\n\r\n", 1)
                if b"WARC-Type: response" not in warc_header or b"\r\n\r\n" not in payload:
                    continue
                http_header, html = payload.split(b"\r\n\r\n", 1)
                if b"<html" not in html.lower() or b"200" not in http_header.split(b"\r\n", 1)[0]:
                    continue
                headers = dict(line.split(": ", 1) for line in warc_header.decode(errors="replace").splitlines() if ": " in line)
                title = re.search(rb"<title[^>]*>(.*?)</title>", html, re.I | re.S)
                article = {"url": headers.get("WARC-Target-URI"), "crawl_date": headers.get("WARC-Date"),
                           "html_bytes": len(html), "html_sha256": hashlib.sha256(html).hexdigest(),
                           "title": None if title is None else title.group(1).decode(errors="replace")[:250]}
                break
            if article is None:
                raise ValueError("no complete HTML response in bounded WARC prefix")
            result["sample"] = {"warc_files": len(manifest), "html_response": article, "news_article_classification_verified": False,
                                "note": "One archived HTML response validated; may be a non-news page. Crawl time is not publication time and revision completeness remains unverified."}
        elif mode == "zip_prefix":
            if not body.startswith(b"PK"):
                raise ValueError("missing ZIP signature")
            result["sample"] = {"zip_signature": True, "note": "Prefix only; contents and fund-specific holdings coverage unverified."}
        elif mode == "zip":
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                info = z.infolist()[0]
                if info.file_size > 32 * 1024 * 1024:
                    raise ValueError("uncompressed ZIP exceeds validation cap")
                content = z.read(info)
            result["sample"] = {"member": info.filename, "uncompressed_bytes": len(content), "rows": len(content.splitlines())}
        elif mode in ("csv", "pipe"):
            text = body.decode("utf-8-sig")
            rows = list(csv.reader(io.StringIO(text), delimiter="|" if mode == "pipe" else ","))
            if len(rows) < 2 or len(rows[0]) < 2 or "<html" in text[:500].lower():
                raise ValueError("not nonempty CSV data")
            records = [row for row in rows[1:] if len(row) == len(rows[0])]
            if not records:
                raise ValueError("no data rows matching header")
            result["sample"] = {"rows": len(records), "header": rows[0], "first_row": records[0], "last_row": records[-1]}
        elif mode == "html":
            text = body.decode("utf-8", errors="replace")
            if "<html" not in text.lower() or s["expected"].lower() not in text.lower():
                raise ValueError("expected archive content absent")
            result["sample"] = {"expected_text_found": s["expected"], "note": "Single archived release body; publication/version history not exhaustively validated."}
        elif mode == "wayback":
            d = json.loads(body)
            if not isinstance(d, list) or len(d) < 2 or d[0][0] != "timestamp":
                raise ValueError("no archived capture returned")
            result["sample"] = {"captures_returned": len(d) - 1, "first_capture": d[1]}
            timestamp, original, _ = d[1]
            if not timestamp.isdigit() or urllib.parse.urlsplit(original).hostname != "www.microsoft.com":
                raise ValueError("unexpected archive capture target")
            archived_url = f"https://web.archive.org/web/{timestamp}id_/{original}"
            m, html = fetch(archived_url)
            result["archived_body"] = dict(m, url=archived_url)
            if html.startswith(b"\x1f\x8b"):
                decoder = zlib.decompressobj(31)
                html = decoder.decompress(html, CAP + 1)
                if not decoder.eof or len(html) > CAP:
                    raise ValueError("archived page decompression exceeds validation cap")
                result["archived_body"]["decoded_bytes"] = len(html)
                result["archived_body"]["decoded_sha256"] = hashlib.sha256(html).hexdigest()
            if m["http_status"] != 200 or m["read_capped"] or b"<html" not in html.lower() or b"Microsoft" not in html:
                raise ValueError("archived Microsoft page body unavailable")
        else:
            raise ValueError("unknown validator")
        result["status"] = "sample_data_validated"
    except Exception as exc:
        result.update(status="validation_or_transport_error", error=type(exc).__name__ + ": " + str(exc)[:220])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    start = dt.datetime.now(dt.timezone.utc).isoformat()
    tests = [
        spec("sec_submissions", "SEC", "filings", "https://data.sec.gov/submissions/CIK0000320193.json", "submissions"),
        spec("sec_companyfacts", "SEC", "financials", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json", "facts"),
        spec("sec_nport_2023q4", "SEC", "fund_holdings", "https://www.sec.gov/files/dera/data/form-n-port-data-sets/2023q4_nport.zip", "zip_prefix", headers={"Range": "bytes=0-1023"}, cap=1024),
        spec("boc_fx_three_years", "Bank of Canada", "fx", "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date=2023-10-25&end_date=2026-10-23", "boc"),
        spec("statcan_table_download", "Statistics Canada", "macro", "https://www150.statcan.gc.ca/t1/wds/rest/getFullTableDownloadCSV/14100287/en", "statcan"),
        spec("fed_statement_2023", "Federal Reserve", "macro_release", "https://www.federalreserve.gov/newsevents/pressreleases/monetary20230920a.htm", "html", expected="Federal Reserve"),
        spec("bls_cpi_release_2023", "BLS", "macro_release", "https://www.bls.gov/news.release/archives/cpi_11142023.htm", "html", expected="Consumer Price Index"),
        spec("bea_gdp_release_2023", "BEA", "macro_release", "https://www.bea.gov/news/2023/gross-domestic-product-third-quarter-2023-advance-estimate", "html", expected="Gross Domestic Product"),
        spec("boc_rate_release_2023", "Bank of Canada", "macro_release", "https://www.bankofcanada.ca/2023/10/fad-press-release-2023-10-25/", "html", expected="Bank of Canada"),
        spec("ecb_historical_fx", "ECB", "macro", "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?startPeriod=2023-10-25&endPeriod=2023-10-27&format=csvdata&includeHistory=true", "csv"),
        spec("cboe_vix_daily", "Cboe", "volatility", "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", "csv"),
        spec("finra_short_volume_2023", "FINRA", "positioning", "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20231025.txt", "pipe"),
        spec("cftc_cot_2023", "CFTC", "positioning", "https://www.cftc.gov/files/dea/history/fut_disagg_txt_2023.zip", "zip"),
        spec("wayback_ir_2023", "Internet Archive", "web_archive", "https://web.archive.org/cdx/search/cdx?url=www.microsoft.com%2Fen-us%2FInvestor%2Fearnings%2FFY-2024-Q1%2Fpress-release-webcast&output=json&filter=statuscode:200&from=2023&to=2023&fl=timestamp,original,statuscode&limit=2", "wayback"),
    ]
    for year in (2023, 2024, 2025, 2026):
        tests.append(spec(f"gdelt_events_{year}", "GDELT", "world_events", f"https://data.gdeltproject.org/gdeltv2/{year}1023120000.export.CSV.zip", "gdelt"))
    for year in (2023, 2026):
        tests.append(spec(f"ccnews_manifest_{year}", "Common Crawl", "news_archive", f"https://data.commoncrawl.org/crawl-data/CC-NEWS/{year}/09/warc.paths.gz", "ccnews"))
    # No keys found in the audited project/server configuration. These requests
    # intentionally verify the unauthenticated boundary, not an entitlement.
    tests += [
        spec("alpaca_minute_2023_no_auth", "Alpaca", "prices", "https://data.alpaca.markets/v2/stocks/bars?symbols=QQQ&timeframe=1Min&start=2023-10-25T13:30:00Z&end=2023-10-25T13:35:00Z&feed=sip&limit=5", "auth"),
        spec("alpaca_news_2023_no_auth", "Alpaca/Benzinga", "company_news", "https://data.alpaca.markets/v1beta1/news?symbols=MSFT&start=2023-10-25T00:00:00Z&end=2023-10-26T00:00:00Z&include_content=true&limit=1", "auth"),
        spec("massive_minute_2023_no_auth", "Massive", "prices", "https://api.massive.com/v2/aggs/ticker/QQQ/range/1/minute/2023-10-25/2023-10-25?limit=5", "auth"),
        spec("fred_vintage_no_auth", "FRED/ALFRED", "macro_vintages", "https://api.stlouisfed.org/fred/series/observations?series_id=CPIAUCSL&file_type=json&realtime_start=2023-10-25&realtime_end=2023-10-25&limit=1", "auth"),
        spec("benzinga_news_no_auth", "Benzinga", "company_news", "https://api.benzinga.com/api/v2/news?dateFrom=2023-10-25&dateTo=2023-10-25&pageSize=1", "auth"),
        spec("databento_metadata_no_auth", "Databento", "tick_data", "https://hist.databento.com/v0/metadata.list_datasets", "auth"),
        spec("eventregistry_news_no_auth", "Event Registry", "news_archive", "https://eventregistry.org/api/v1/article/getArticles", "auth", payload={"action": "getArticles", "keyword": "Microsoft", "dateStart": "2023-10-25", "dateEnd": "2023-10-25", "articlesCount": 1, "resultType": "articles"}),
    ]
    for provider, kind, url in [
        ("LSEG MRN / I/B/E/S / Tick History", "news_estimates_ticks", "https://www.lseg.com/en/data-catalogue/news"),
        ("FactSet PIT", "analyst_estimates", "https://developer.factset.com/"),
        ("S&P Global", "transcripts_events", "https://www.marketplace.spglobal.com/"),
        ("Nasdaq GIW", "index_constituents", "https://indexes.nasdaq.com/"),
        ("MSCI Index API", "index_constituents", "https://developer.msci.com/apis/index-api"),
        ("CRSP", "security_master", "https://www.crsp.org/research/"),
        ("TMX", "canadian_market_data", "https://www.tmxinfoservices.com/"),
        ("CME DataMine", "futures_ticks", "https://www.cmegroup.com/datamine.html"),
        ("Cboe DataShop", "options_ticks", "https://datashop.cboe.com/"),
    ]:
        tests.append(spec(provider, provider, kind, url, "account"))
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(check, s) for s in tests]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            results.append(result)
            print(json.dumps({k: result.get(k) for k in ("name", "status", "http_status", "error")}), file=sys.stderr, flush=True)
    prefixes = ("APCA_", "ALPACA_", "MASSIVE_", "POLYGON_", "FRED_", "BENZINGA_", "EVENT_REGISTRY_", "NEWSAPI_", "DATABENTO_", "LSEG_", "FACTSET_", "NASDAQ_", "MSCI_")
    present = {k for k, v in os.environ.items() if k.startswith(prefixes) and v}
    for filename in ("/etc/trading/historical.env", "/etc/trading/flow/historical.env", "/etc/trading/flow/api.env", "/etc/trading/flow/runner.env", "/etc/trading/flow/worker.env"):
        env_path = Path(filename)
        if not env_path.is_file():
            continue
        for line in env_path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                if key.strip().startswith(prefixes) and value.strip().strip("\"'"):
                    present.add(key.strip())
    report = {"version": "historical-access-v1", "started_at_utc": start,
              "finished_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
              "collection_host": "trading deployment host",
              "credential_audit": {"provider_credentials_present": bool(present), "provider_variable_names": sorted(present), "values_printed": False,
                                   "scope": "Known provider variable names in project env and /etc/trading historical/flow env files; no global credential-store search."},
              "scope": "Bounded sample access and content checks. No purchases, full downloads or trading changes.",
              "limitations": ["Success is a sample-access result, not complete three-year coverage.",
                              "Macro releases and financial facts require publication/vintage alignment.",
                              "WARC/ZIP prefixes prove object access only; original news revision completeness is unverified.",
                              "Archived HTML access does not establish that every captured page is a usable news article; classification/extraction coverage remains to be measured.",
                              "Authenticated data entitlements are not tested by intentionally unauthenticated requests, even if keys are later configured."],
              "results": sorted(results, key=lambda r: r["name"])}
    path = Path(args.output)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    counts = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    print(json.dumps({"output": str(path), "counts": counts}), flush=True)


if __name__ == "__main__":
    main()
