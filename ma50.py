"""
50 日均線買賣 vs 目前的策略（S1、D、S1＋D 組合、V 觀察組）vs 一直持有（2026-12-15，使用者要求比較）

=== 事先寫定（寫於執行之前）===
50 日均線規則：日收盤（UTC）> 50 日均線 → 隔天開盤買進（或續抱）；收盤 ≤ 均線 → 隔天開盤賣出。現貨只做多、全進全出
  訊號用 D 日收盤，D+1 才生效（shift(1)），成交價用 D+1 00:00 UTC 開盤，每邊 0.15%（同 D）
資料：OKX BTC-USDT 現貨 4H（paper/data，2018-01 起）；S1、D 直接用 paper/engine.py 的 s1_run、d_run，V 用 strategy_v
期間：全期 2019-01-01 起（S1、D 暖身後）；樣本內 2019–2023、樣本外 2024-01-01 起；Sharpe 一律日報酬 √365
另外：均線長度 {20, 30, 50, 100, 150, 200} 的網格（看 50 是不是剛好特別好）；循環平移隨機對照 2000 次（保留在場比例與段落長度）
長歷史：用 data/valuation_series.csv 的日收盤（2012 起）再算一次 50 日均線 vs 一直持有（只有價格，沒有 S1、D）
=== 事先寫定到此 ===

執行：.venv/bin/python ma50.py
"""
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, "paper")
import engine as E  # noqa: E402
import strategy_v as V  # noqa: E402

COST = 0.0015
START, IS_END, OOS = "2019-01-01", "2023-12-31", "2024-01-01"
RNG = np.random.default_rng(20261215)

k = E.load_k()
day_open = k.open.resample("1D").first(); day_close = k.close.resample("1D").last()
day_open.index = day_open.index.tz_localize(None); day_close.index = day_close.index.tz_localize(None)
full = k.index[k.index.hour == 20].normalize().tz_localize(None)
day_close = day_close.reindex(full).dropna(); day_open = day_open.reindex(day_close.index)


def ma_strategy(close, opn, n, cost=COST):
    """回傳每日淨值（收盤）、在場序列（當天收盤時持有）"""
    sig = (close > close.rolling(n).mean()).astype(float)          # D 收盤的訊號
    pos = sig.shift(1).fillna(0.0)                                  # D+1 開盤起持有
    prev = pos.shift(1).fillna(0.0)
    # 當天報酬：持有中 = 收盤/前收；當天開盤買進 = 收盤/開盤；當天開盤賣出 = 開盤/前收
    r_hold = close / close.shift(1) - 1
    r_in = close / opn - 1
    r_out = opn / close.shift(1) - 1
    r = np.where((pos == 1) & (prev == 1), r_hold, np.where((pos == 1) & (prev == 0), (1 + r_in) * (1 - cost) - 1,
                 np.where((pos == 0) & (prev == 1), (1 + r_out) * (1 - cost) - 1, 0.0)))
    r = pd.Series(np.nan_to_num(r), close.index)
    return r, pos


def stats(r, a=START, b=None):
    x = r.loc[a:b]
    eq = (1 + x).cumprod()
    yrs = len(x) / 365.25
    return dict(total=eq.iloc[-1] - 1, cagr=eq.iloc[-1] ** (1 / yrs) - 1, sharpe=x.mean() / x.std() * np.sqrt(365) if x.std() > 0 else 0.0,
                maxdd=(eq / eq.cummax() - 1).min())


def daily_r(value):
    v = value.resample("1D").last(); v.index = v.index.tz_localize(None)
    return v.reindex(day_close.index).ffill().pct_change().fillna(0.0)


# ---- 目前的策略
S = {n: E.s1_run(k, n) for n in E.NS}
s1v = sum(0.5 * (1 + (S[n]["ret"] * S[n]["size"])).cumprod() for n in E.NS)
dv = E.d_run(k)["value"]
s1r, dr = daily_r(s1v), daily_r(dv)
comb_v = 0.5 * (1 + s1r.loc[START:]).cumprod() + 0.5 * (1 + dr.loc[START:]).cumprod()   # 各半、不再平衡（同網站）
comb_r = comb_v.pct_change().fillna(0.0)
vdf, _ = V.load_series(k, True, E.http_json)
vr = daily_r(V.v_run(vdf, k)["value"])
bh = day_close.pct_change().fillna(0.0)
ma50, pos50 = ma_strategy(day_close, day_open, 50)

rows = [("50 日均線", ma50), ("S1（N20＋N30）", s1r), ("D 日線趨勢", dr), ("S1＋D 各半（目前的帳戶）", comb_r), ("V 估值觀察組", vr), ("一直持有 BTC", bh)]
print(f"資料 {day_close.index[0].date()}～{day_close.index[-1].date()}，最後收盤 {day_close.iloc[-1]:,.0f}")
for lab, a, b in (("全期 2019 起", START, None), ("樣本內 2019–2023", START, IS_END), ("樣本外 2024 起", OOS, None)):
    print(f"\n== {lab}")
    for name, r in rows:
        s = stats(r, a, b)
        print(f"  {name:<18} 累計 {s['total']:+8.0%}  年化 {s['cagr']:+6.1%}  Sharpe {s['sharpe']:5.2f}  最大回撤 {s['maxdd']:6.0%}")

print("\n== 逐年報酬")
yr = pd.DataFrame({name: r.loc[START:] for name, r in rows}).groupby(lambda d: d.year).apply(lambda x: (1 + x).prod() - 1)
print(yr.map(lambda v: f"{v:+.0%}").to_string())

p = pos50.loc[START:]
print(f"\n50 日均線：在場 {p.mean():.0%} 的時間，{int((p.diff() == 1).sum())} 次買進（每年約 {(p.diff() == 1).sum() / (len(p) / 365.25):.0f} 次）")
print(f"和 D 的日報酬相關 {np.corrcoef(ma50.loc[START:], dr.loc[START:])[0, 1]:.2f}，和 S1 {np.corrcoef(ma50.loc[START:], s1r.loc[START:])[0, 1]:.2f}")
cur = "持有" if day_close.iloc[-1] > day_close.rolling(50).mean().iloc[-1] else "空手"
print(f"目前：收盤 {day_close.iloc[-1]:,.0f}、50 日均線 {day_close.rolling(50).mean().iloc[-1]:,.0f} → {cur}")

print("\n== 均線長度網格（全期／樣本內／樣本外 Sharpe、最大回撤）")
for n in (20, 30, 50, 100, 150, 200):
    r, _ = ma_strategy(day_close, day_open, n)
    a, i, o = stats(r), stats(r, START, IS_END), stats(r, OOS)
    print(f"  MA{n:<4} 全期 {a['sharpe']:.2f}  IS {i['sharpe']:.2f}  OOS {o['sharpe']:.2f}  年化 {a['cagr']:+.1%}  最大回撤 {a['maxdd']:.0%}")

print("\n== 循環平移隨機對照（50 日均線，2000 次）")
for lab, a, b in (("全期", START, None), ("樣本內", START, IS_END), ("樣本外", OOS, None)):
    h = pos50.loc[a:b].values; rm = bh.loc[a:b].values
    def sh(hh):
        x = hh * rm - COST * np.abs(np.diff(np.r_[0, hh]))
        return x.mean() / x.std() * np.sqrt(365)
    real = sh(h); sims = np.array([sh(np.roll(h, RNG.integers(30, len(h) - 30))) for _ in range(2000)])
    print(f"  {lab}：Sharpe {real:.2f}（近似算法），勝過 {(sims < real).mean():.0%}")

print("\n== 長歷史（2012-06 起，只有價格）")
L = pd.read_csv("data/valuation_series.csv", parse_dates=["date"]).set_index("date").close
lr, lpos = ma_strategy(L, L.shift(1), 50)                          # 沒有開盤價：用前一天收盤代替
for lab, a, b in (("2012-06 起", "2012-06-01", None), ("2012–2018", "2012-06-01", "2018-12-31")):
    s, h = stats(lr, a, b), stats(L.pct_change().fillna(0), a, b)
    print(f"  {lab}：50 日均線 年化 {s['cagr']:+.0%} Sharpe {s['sharpe']:.2f} 最大回撤 {s['maxdd']:.0%}｜一直持有 年化 {h['cagr']:+.0%} Sharpe {h['sharpe']:.2f} 最大回撤 {h['maxdd']:.0%}")
