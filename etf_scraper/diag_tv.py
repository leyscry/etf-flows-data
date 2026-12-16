import re, json, requests, datetime
UA={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36","Accept-Language":"en-US,en;q=0.9"}
S=["VOO","EWH","BND","GBTC","IAU","VTIP","SGOV","EFA","EWT","ZCSH"]
print("=== A. TradingView symbol page ===")
for t in S:
    for ex in ("AMEX","NASDAQ","NYSE"):
        u=f"https://www.tradingview.com/symbols/{ex}-{t}/"
        try:
            r=requests.get(u,headers=UA,timeout=20)
        except Exception as e:
            print(f"{t} {ex} EXC {type(e).__name__}"); continue
        keys=re.findall(r'"?(?:shares_outstanding|sharesOutstanding|total_shares_outstanding)"?\s*:',r.text)
        ttl=re.search(r"<title>(.*?)</title>",r.text,re.S)
        print(f"{t:5s} {ex:6s} status={r.status_code} len={len(r.text):7d} keys={set(keys)} title={(ttl.group(1).strip()[:70] if ttl else '')}")
        if keys: break

print("\n=== B. scanner.tradingview.com batch API ===")
try:
    body={"symbols":{"tickers":[f"AMEX:{t}" for t in S]+["NASDAQ:QQQ","AMEX:SPY"],"query":{"types":[]}},"columns":["name","description","total_shares_outstanding","close"]}
    r=requests.post("https://scanner.tradingview.com/america/scan",headers={**UA,"Content-Type":"application/json"},json=body,timeout=25)
    print("status",r.status_code,"len",len(r.text))
    print(r.text[:1500])
except Exception as e:
    print("EXC",type(e).__name__,e)

print("\n=== C. yfinance freshness ===")
try:
    import yfinance as yf
    d=yf.download("SPY",period="7d",interval="1d",progress=False,auto_adjust=False)
    print(d.tail(4).to_string())
    print("max date:",d.index.max())
except Exception as e:
    print("EXC",type(e).__name__,e)
print("utc now",datetime.datetime.utcnow().isoformat())
