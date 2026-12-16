"""Temp: measure TradingView 403 recovery window."""
import re, time, requests
UA={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36","Accept-Language":"en-US,en;q=0.9"}
def hit(t):
    try:
        r=requests.get(f"https://www.tradingview.com/symbols/AMEX-{t}/",headers=UA,timeout=20)
        return r.status_code, bool(re.search(r'"shares_outstanding"\s*:\s*\d',r.text))
    except Exception as e:
        return f"EXC:{type(e).__name__}", False
t0=time.time(); n=0
print("phase1: burn until 403", flush=True)
while time.time()-t0 < 120:
    n+=1
    st,has=hit("EWH")
    if n%5==1 or st!=200:
        print(f"  req {n:3d} {st} shares={has} t={time.time()-t0:.0f}s", flush=True)
    if st in (403,429):
        break
print(f"blocked after {n} requests at t={time.time()-t0:.0f}s -> waiting for recovery", flush=True)
tb=time.time()
while time.time()-tb < 600:
    time.sleep(30)
    st,has=hit("EWH")
    print(f"  +{time.time()-tb:4.0f}s after block: {st} shares={has}", flush=True)
    if st==200:
        print("RECOVERED", flush=True); break
