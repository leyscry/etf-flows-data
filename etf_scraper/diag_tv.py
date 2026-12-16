"""Temp: probe TradingView quota window from a runner IP."""
import re, time, requests, datetime

UA={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36","Accept-Language":"en-US,en;q=0.9"}
T="KBA EWH EWT EWY INDY EPI VNM EIDO THD EWS EWM EWW ECH ILF VWO EMXC KSA UAE IAU SIVR USO BNO XOP OIH UNG FCG CPER COPX DBC PDBC SGOV BIL IEI VGIT TLH VGLT IGSB IGIB VCSH VCIT JNK USHY VTIP SCHP MUB VTEB BND BNDX IAGG BWX IGOV VWOB EMLC FBTC GBTC ARKB BITB ETHA FETH ETHE BSOL VSOL GSOL ZCSH VOO QQQ".split()

t0=time.time()
codes=[]
for i,t in enumerate(T,1):
    st=None
    for ex in ("AMEX","NASDAQ","NYSE"):
        try:
            r=requests.get(f"https://www.tradingview.com/symbols/{ex}-{t}/",headers=UA,timeout=20)
            st=r.status_code
            has=bool(re.search(r'"shares_outstanding"\s*:\s*\d',r.text))
        except Exception as e:
            st=f"EXC:{type(e).__name__}"; has=False
        if isinstance(st,int) and st==200:
            break
    codes.append((i,t,ex,st,has))
    print(f"{i:3d} {t:6s} {ex:6s} {st} shares={has} t={time.time()-t0:.0f}s", flush=True)
    if st==429 or (isinstance(st,int) and st>=500):
        print("  -> blocked-ish, sleeping 60s then retry same ticker", flush=True)
        time.sleep(60)
        r=requests.get(f"https://www.tradingview.com/symbols/AMEX-{t}/",headers=UA,timeout=20)
        print(f"  -> after 60s: {r.status_code} shares={bool(re.search(r'\"shares_outstanding\"\\s*:\\s*\\d',r.text))}", flush=True)
