# CLAUDE.md — finmodel

Guidance for Claude Code working in this repository.

## What this is

`finmodel` is an equity-analysis toolkit in Python. It pulls live public data
(SEC EDGAR for fundamentals, Yahoo Finance for prices), builds a linked
3-statement model, and layers valuation, factor, portfolio, risk, and options
models on top. Two tracks:

- **Fundamental:** 3-statement model → DCF (intrinsic value vs. market price)
- **Market/risk:** CAPM/beta → WACC → factors → Markowitz → VaR → options

## Setup & run

```bash
pip install -r requirements.txt
export EDGAR_USER_AGENT="Real Name email@example.com"   # SEC blocks requests without this
python example_live.py AAPL     # financials + 12-metric health scorecard
python example_dcf.py  AAPL     # CAPM/WACC + DCF intrinsic value vs price
python example_quant.py         # universe → Markowitz, VaR, options demo
```

`EDGAR_USER_AGENT` must contain a real email or SEC throttles/blocks the pull.
Network access is required (EDGAR + Yahoo). This repo's earlier development was
done in a sandbox without network, so live data paths are validated by the user;
the test suites use synthetic data and run fully offline.

## Architecture (read these to orient)

```
finmodel/
  data/edgar.py        SEC EDGAR client: ticker->CIK, throttled companyfacts pull
  data/concepts.py     XBRL tag -> line-item maps with fallbacks (EXTEND HERE for coverage)
  data/prices.py       PriceFeed interface; YFinancePriceFeed (default) + FramePriceFeed (offline)
  data/store.py        local disk cache for companyfacts (DataStore), pluggable client
  data/quality.py      data-quality report: coverage, missing items, BS articulation
  statements.py        raw facts -> clean annual statements (handles duration vs instant periods)
  projections.py       driver-based linked projection; cash is the balancing plug
  scorecard.py         12-metric health scorecard with tunable thresholds (ScorecardConfig)
  capm.py              beta (excess-return OLS, Blume-adjusted) -> cost of equity -> WACC
  dcf.py               unlevered FCFF DCF + terminal value + sensitivity grid
  model.py             ThreeStatementModel orchestrator (from_ticker / from_facts / from_file)
  screener.py          run engine across a watchlist -> ranked, filterable table (Screener)
  valuation.py         relative valuation multiples (P/E, EV/EBITDA, P/B, PEG, yields)
  sectors.py           per-sector MEDIAN benchmarks + company-vs-peer percentiles
  research.py          evidence-based research notes (NO buy/sell verdict, by design)
  portfolio_builder.py strategies x risk profiles -> constrained allocation + assessment
  data/sp500.py        S&P 500 constituents (fetched + cached; no stale hardcoded list)
  data/profiles.py     Yahoo per-ticker profiles: forward P/E, analyst targets,
                       52-week range (bounded universes only)
  data/yahoo.py        hardened price import: shape normalisation, vintage-stamped
                       cache, coverage report, bad-print audit (audit_prices)
  returns.py           return distribution: both annualizations, JB, tail counts,
                       rolling vol, kurtosis_concentration
  performance.py       TWR / MWR(XIRR) with external cash flows, rebalancing
  report.py            self-contained HTML screening dashboard (dashboard_html)
  quant/universe.py    multi-ticker aligned returns panel (Universe)
  quant/factors.py     statement factors (value/quality/growth/profitability), cross-sectional z-scores
  quant/portfolio.py   Markowitz: Ledoit-Wolf cov, frontier, min-var, max-Sharpe (analytic + SLSQP)
  quant/risk.py        VaR (hist/parametric/Cornish-Fisher), CVaR, drawdown, stress tests
  quant/options.py     Black-Scholes price, Greeks, implied vol
  quant/stochastic.py  Brownian/GBM/OU/jump-diffusion/Heston simulators + Euler-Maruyama
  quant/rates.py       Vasicek & CIR short-rate models (analytic ZCB + simulation)
  quant/credit.py      Merton structural credit (equity as call on assets)
  quant/montecarlo.py  multivariate path simulation (normal/t/bootstrap/block),
                       MC VaR + ES with simulation error
  web/prices.py        price_history loader: Yahoo -> rows -> tables (worker pass)
  web/series.py        what the stored price series says: per-holding return and
                       volatility, growth curve, expected return, wealth outlook
  web/growth.py        growth-of-capital chart + wealth-threshold panel markup
  web/atlas.py         Market Atlas sector strip + market summary (both surfaces)
  web/rail.py          right rail: Portfolio/Watchlist (browser store) + Upcoming
  web/events.py        dated events from providers; derived 10-K filing windows
  web/store.py         DB layer; DATABASE_URL picks sqlite (dev) or postgres (prod)
  web/schema.sql       Postgres DDL (SQLITE_DDL in store.py mirrors it)
  web/loader.py        ThreeStatementModel -> DB rows; the scheduled worker's core
  web/api.py           FastAPI read-only JSON API (rate-limited, CORS-scoped)
  web/seed.py          demo data (real Micron + generated peers), no network needed
../web/                Next.js 14 frontend (app router, server components)
../worker.py           CLI: --seed | --universe | TICKER...  (the only SEC caller)
```

Entry point: `from finmodel import ThreeStatementModel, CapmModel, DcfModel`
and `from finmodel.quant import Universe, MarkowitzOptimizer, risk_report, ...`.

## Key design decisions (don't "fix" these — they're deliberate)

- **DCF discounts unlevered FCFF**, not the projection's levered `free_cash_flow`
  line. WACC already prices the debt tax shield; discounting levered CF at WACC
  would double-count it. See `dcf._fcff_from_projection`.
- **CAPM feeds DCF.** Cost of equity → WACC → discount rate. Beta is computed
  before the DCF even though it appears "later" in the conceptual list.
- **`driver_basis` defaults to "latest"** in Assumptions (not average). Averaging
  ratios across a cyclical swing (e.g. Micron FY23 -9% GM -> FY25 +40% GM) yields
  incoherent drivers. Options: latest | median | average. Assumptions.infer() also
  emits warnings when implied operating margin <= 0 or capex intensity > 25%.
- **Cash is the balance-sheet plug** in projections; `projection.balance_check`
  should be ~0 every year.
- **Beta uses Blume adjustment** (0.67·raw + 0.33) for cost of equity.
- **Factors are z-scored cross-sectionally** with signs normalized so higher =
  more attractive.
- **Missing debt tags read as zero debt** — verify leverage on unfamiliar names.
- **Point-in-time via `as_of`** — `build_financials(..., as_of=DATE)` and
  `from_ticker(..., as_of=DATE)` use only data filed on/before DATE (restatements
  included only once public). Use it for any backtest to avoid look-ahead bias.
- **The web app NEVER fetches from SEC in a request.** SEC rate-limits ~10 req/s
  and the bulk file is 1.5 GB. `worker.py` precomputes into the DB on a schedule;
  the API only reads. Do not "optimise" this into on-demand fetching.
- **Price fields are withheld unless SERVE_MARKET_DATA=true.** SEC data is public
  domain and republishable; scraped price data generally is not.
- **Sector percentile is a two-step rank**: mean of six metric percentile ranks,
  then rank THAT within sector. A mean of percentiles is not itself a percentile
  (it compresses toward 0.5 and never reaches 1), so skipping step two would
  misstate a company's standing. Applies to web/store.py and universe.py alike.
- **Sector comparisons use the MEDIAN, never the mean.** Valuation multiples are
  right-skewed; one company at 400x P/E drags a sector mean far above anything a
  typical constituent trades at. The mean is stored for reference only.
- **Multiples return None on non-positive denominators.** A P/E on negative
  earnings is undefined, not 'cheap'. Returning it would corrupt every sector
  median it lands in. See valuation._d.
- **research.py has NO buy/sell/hold field and must not gain one.** A public
  site issuing verdicts is giving regulated investment advice, and a verdict
  built on data up to 12 months stale would be confidently wrong often enough
  to cause losses. Findings state evidence; readers conclude.
- **The tangency portfolio does not always exist, and the failure is silent.**
  w ∝ Σ⁻¹(μ − rf·1) normalised by κ = 1'Σ⁻¹(μ − rf·1) = B − rf·A. κ > 0 exactly
  when rf is below the GMV return. Above it, `w / w.sum()` divides by a negative
  number, flips every weight, and lands on the *inefficient* branch — it returns
  the minimum-Sharpe portfolio labelled as the maximum. On the four-asset test
  case at rf=5% that was Sharpe −0.34 where +0.30 was available. `tangency()`
  now raises `NoTangencyPortfolio`, because along the efficient branch the
  Sharpe ratio climbs toward the asymptotic slope √(D/A) without attaining it:
  the maximum is a supremum, not a portfolio. `tangency(long_only=True)`
  searches the simplex, which is compact, so it always has a solution. Do not
  "fix" this by taking an absolute value — that returns a real portfolio for a
  question that has no answer.
- **`efficient_frontier` spans from the GMV return, not from μ.min().** The
  frontier is a hyperbola with its vertex at the GMV portfolio, so sampling
  target returns from the lowest asset return puts roughly half the points on
  the dominated lower branch. Plotting that draws a sideways parabola; picking
  from it by volatility silently selects the worse of the two portfolios at
  that risk. `include_inefficient=True` returns both branches with an
  `efficient` flag for plotting, and nothing else.
- **A whole frontier is four scalars.** A, B, C, D in `geometry()`, cached on
  the optimizer. Every closed form — GMV at (√(1/A), B/A), σ²(r) =
  (Ar²−2Br+C)/D, max Sharpe √(C−2·rf·B+rf²·A), asymptote √(D/A) — is a function
  of them. Recomputing Σ⁻¹ per call was the old pattern; don't reintroduce it.
- **Sharpe is constant along the CAL.** `complete_portfolio` changes y, which
  moves risk, never the reward-to-risk ratio. If a complete portfolio ever
  reports a different Sharpe from its tangency portfolio, the weights and the
  cash position have gone out of sync.
- **Over h periods the mean scales with h and the volatility with sqrt(h).**
  `risk_report` used to scale the whole quantile by sqrt(h), which inflates
  the mean term. At h=1 the two are identical, which is why every one-day
  test passed; at the Basel 10-day horizon it overstated VaR by about half a
  percentage point of portfolio value. `test_risk.py` checks h=1,5,10,20
  against the closed form AND against genuinely aggregated h-day returns.
- **A VaR number is worthless without a backtest, and there are two separate
  ways it fails.** `backtest_var` re-estimates on a rolling window so every
  breach is out of sample, then runs Kupiec (coverage: are there about
  (1-c) breaches?) and Christoffersen (independence: do breaches cluster?).
  They catch different things. On simulated GARCH data every estimator gets
  the breach COUNT right and every one fails independence — the model has
  the right average and the wrong timing, which no comparison of VaR
  magnitudes can reveal. Never report a VaR comparison table without it.
- **Sizing a portfolio to a loss tolerance must account for the cash leg.**
  `volatility_for_loss_tolerance` answers the fully-invested question,
  sigma = (L + mu)/|z|. On the CAL the blend earns less than the risky fund
  when cash is held, so using the tangency return overshoots: an 8%
  tolerance delivered an 11% bad year. `cal_volatility_for_loss_tolerance`
  solves it jointly, sigma = (L + rf)/(|z| - Sharpe), which depends on the
  risky fund only through its Sharpe ratio. The error flips sign at y=1 —
  levered investors undershoot — but the overshoot half covers every profile
  conservative enough to hold cash, which is the default.
- **Conditioning on the panel's own average return does NOT measure
  "correlation in a crash".** Selecting the worst days by the cross-sectional
  mean conditions on the sum of the series, which forces the components apart
  within the selected sample. On simulated data with the true correlation
  pinned at 0.35 that method reports 0.27 calm and 0.06 "stress" — an
  apparent collapse in diversification that is pure selection. This was
  written, measured, and removed. `exceedance_correlation` conditions each
  pair on BOTH series breaching a threshold and benchmarks the result against
  a Gaussian copula at the same full-sample correlation, so the reported
  `excess_lower` is the dependence a normal distribution cannot explain.
  Calibrated: Gaussian data gives |excess| < 0.07, a Clayton copula gives
  +0.43 with strong downside asymmetry.
- **Correlation estimates on log returns, portfolios aggregate simple
  returns.** log(1 + w'R) != w'log(1 + R). The two correlations agree to
  about 0.001 at daily frequency so estimating on log returns is fine, but
  the covariance handed to the optimiser must pair with an arithmetic mean.
  `prepare_returns(kind=...)` makes the choice explicit.
- **A correlation matrix must be PSD before it is inverted.**
  `DataFrame.corr()` deletes pairwise, so cells can come from different
  samples and the matrix can describe no possible set of assets.
  `correlation_matrix(repair=True)` clips negative eigenvalues and restores
  the unit diagonal rather than letting an optimiser return confident
  nonsense.
- **Portfolio position and sector caps are satisfied JOINTLY**, by alternating
  until both hold (portfolio_builder._enforce_constraints). Applying them in
  sequence lets sector redistribution push a position back over its cap — this
  was a real bug caught by the test suite. The position cap wins ties.
- **Weighted portfolio metrics exclude out-of-bounds readings** (METRIC_BOUNDS)
  and report how many were dropped. Companies with near-zero book equity after
  buybacks show ROE in the hundreds of percent and would destroy the average.
- **Default history is 5 years** (n_years=5) for filings, and 5y monthly for
  prices. One price request yields last price, volatility, Blume-adjusted beta,
  1y/total return and max drawdown together.
- **Caching is default** — `from_ticker` reads/writes a disk cache via DataStore;
  pass `use_cache=False` to force a live pull.

## Default parameters (override per use; these are the dials that matter)

Scorecard (`ScorecardConfig`): D/E ≤ 2.0, NetDebt/EBITDA ≤ 3.0, interest cov ≥ 3.0,
current ≥ 1.2, quick ≥ 1.0, FCF margin ≥ 5%, cash conversion ≥ 0.8, gross ≥ 30%,
operating ≥ 10%, ROE ≥ 12%, ROIC ≥ 8%, positive FCF required.

CAPM (`CapmConfig`): risk_free_rate 4.2%, equity_risk_premium 5.0%, market ^GSPC,
monthly returns, 5y lookback. **Set rf and ERP deliberately each run.**

DCF (`DcfConfig`): terminal_growth 2.5%, Gordon method (or exit_ev_ebitda 10×),
mid-year on, tax inferred from history. **terminal_growth must be < WACC.**

## Monte Carlo (quant/montecarlo.py)

A Gaussian Monte Carlo VaR is a slow parametric VaR. The simulation earns
its cost only through the three things the closed form cannot do: fat tails
and empirical dependence (`t`, `bootstrap`, `block`), path-dependent
statistics (drawdown, probability of ruin, barrier crossings), and an
honest error bar on the answer. Tested by `test_montecarlo.py`, offline.

- **Simulate in log space, and adjust the drift.** The generator is handed
  `m = ln(1 + mu/k) - s²/2`, so the ARITHMETIC mean of the simple returns
  lands on `mu/k`. Feeding `mu` straight in understates every expected
  return by half a variance — invisible daily, percentage points a year.
  Log space is also what keeps wealth positive: a normal simple return can
  be below -100%, which is a share price through zero.
- **A single asset compounds to an exactly lognormal wealth**, so there is
  a closed form to hit at every horizon:
  `VaR_α = -(exp(h·m + z_α·s·√h) - 1)`. The suite checks it at h = 1, 5,
  10, 20, 60 and 252 days. Nothing else in the suite is this strict, and it
  pins the drift adjustment, the log construction and the horizon
  arithmetic together.
- **Beyond one day the parametric VaR OVERSTATES the loss, and that is not
  a bug in either.** Compounding is multiplicative, so the horizon return
  is right-skewed and its left tail is thinner than a normal with the same
  mean and variance. Measured on the test portfolio: +0.10pp at 10 days,
  +0.34pp at 60, +0.63pp at 252. At h=1 the two coincide, which is why that
  is where the wiring check lives. Do not "fix" the gap by asserting
  agreement at long horizons — that asserts the engine shares the
  shortcut's flaw.
- **Fat tails do NOT raise VaR at every confidence level.** Holding
  variance fixed, the mass a Student-t puts in the extreme tails comes out
  of its shoulders, so inside the crossover the t quantile is *closer* to
  the mean. On the test portfolio the crossover sits between 95% and 97.5%:

  ```
  conf    normal      t(5)     t - normal
  0.900  0.01329   0.01182   -0.00147
  0.950  0.01710   0.01616   -0.00094
  0.975  0.02037   0.02062   +0.00025
  0.990  0.02414   0.02692   +0.00279
  ```

  So switching to a fat-tailed model and reporting 95% VaR *lowers* the
  number by about 6% and reads as a safer portfolio. The regulatory 99% is
  past the crossover; the conventional 95% is not. Expected shortfall has
  no crossover — it averages everything past the cut, so the extra tail
  mass always shows up. That is the argument for reporting ES alongside
  VaR, and the suite asserts the sign on both sides of the crossover.
- **Student-t draws are rescaled by sqrt((df-2)/df)** so the target
  covariance survives. Without it the "fat tail" is really a higher
  volatility, which is a different claim. `df` floors at 2.5 (below 4 the
  kurtosis does not exist, below 2 neither does the variance).
- **The block bootstrap must be CIRCULAR.** Drawing block starts from
  `[0, n-b)` — the obvious reading of "a block that fits" — underweights
  both ends badly, because observation `i` is only reachable from starts in
  `[i-b+1, i]` and near an edge most of those do not exist. Counted at
  n=1253, b=20, as a fraction of fair weight: first three 0.052 / 0.105 /
  0.157, middle 1.024, last three 0.103 / 0.052 / **0.000** — the final
  observation is never sampled at all. That biased the resampled mean by
  -3% on a series whose worst stretch sat at the start, and on the live
  5-year NVDA run it quietly discounted the 2022 drawdown and moved the
  whole simulated distribution right: median +14pp, a BETTER 5th
  percentile and a lower probability of loss. It reads as "volatility
  clustering improves outcomes", which is backwards, and it is pure edge
  effect. Starts now span `[0, n)` and wrap, giving every observation
  weight exactly `b` (Politis & Romano 1992). `test_montecarlo.py` counts
  the coverage exactly over every possible start — a sampled version of
  that test needs an enormous number of draws before its own noise falls
  below the bias it is hunting — and keeps a regression guard asserting
  the old range still fails it.
- **The block bootstrap exists for autocorrelation and nothing else.**
  Resampling single rows keeps the cross-sectional dependence and the
  marginal tails exactly and destroys volatility clustering, which is the
  failure that makes a one-day VaR pass and a ten-day VaR lie. The test
  fixture must therefore be a real GARCH(1,1) recursion with the variance
  feeding back on the realised shock; a first attempt drove it with an
  independent noise term, which produced a series that looked
  volatility-varying, had no autocorrelation in |r| at all, and let both
  bootstraps pass the test meant to separate them.
- **Antithetic sampling returns the REQUESTED path count**, half drawn and
  half mirrored — it does not silently double it. The independent-draw
  count is what the standard error scales on, so a path count that doubled
  behind the caller's back would make every reported error optimistic. It
  also does nothing for a statistic deep in one tail, so a 99% estimate is
  no less noisy for it.
- **Every quantile comes with its standard error**, `sqrt(p(1-p)/n)/f(q)`
  with the density taken from the spacing of the order statistics. The same
  path count gives a far noisier 99% VaR than 95%, because the density out
  there is thinner. A VaR printed to four decimals off a thousand paths is
  mostly noise, and the only way a reader can know is if the number carries
  its error.
- **`simulate_portfolio` generates in chunks of paths, and builds wealth in
  place.** The asset cube is `n_assets` times larger than anything kept
  from it: a year of daily steps on 200,000 paths and three assets is a
  1.2 GB intermediate that collapses immediately to the portfolio returns
  actually wanted. On a small container the process is OOM-killed first,
  which hands the caller a dead process and no error to read. Chunking
  bounds the intermediate at `CHUNK_CELLS` regardless of path count, and
  `np.add(port, 1.0, out=...)` avoids the third full-size array that
  `np.cumprod(1.0 + port, ...)` allocates for its temporary.
- **`mu` is the ARITHMETIC annual mean, and `annualize_mean` defaults to
  GEOMETRIC.** Passing the geometric return into the drift slot runs every
  path light by about sigma^2/2 — 13 percentage points a year on a 52%-vol
  name. It does not raise. It returns a plausible distribution centred in
  the wrong place, and on real data it reads as a *modelling result*: the
  bootstraps resample realised returns and so carry the true arithmetic
  mean, so they come out ABOVE the normal paths and the gap looks like fat
  tails adding return. The first live NVDA run showed exactly that
  (+20.1% normal median against +32% bootstrap, +45.7% block); corrected,
  all four land together and differ only in the tails. Callers must pass
  `method="arithmetic"` explicitly.
- **The identity that catches it: the median compound return must
  reproduce the geometric mean implied by the inputs**,
  `exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1`. For a PORTFOLIO that reference
  uses `w'mu` and `w'Sigma w`, not an average of the per-asset geometric
  returns — diversification makes the portfolio variance smaller than any
  weighted average of the asset variances, so its drag is smaller and its
  median higher. `example_montecarlo.py` prints the implied median next to
  the four simulated ones so the output self-checks, and
  `test_montecarlo.py` asserts the identity at 18% and 52% volatility.
- **Note that the arithmetic mean is not always the larger of the two.**
  At low volatility and high mean the convexity of compounding exceeds the
  variance drag, so the geometric annualization comes out above the
  arithmetic one. That is the same arithmetic `variance_drag` documents;
  it is not a sign of the error above.
- **A simulation is not evidence.** It reproduces whatever was assumed, so
  `example_montecarlo.py` ends with `backtest_var` on the real series:
  Kupiec for coverage, Christoffersen for independence. That is the only
  section of a Monte Carlo report that can falsify a model.
- **A passing Christoffersen test is weak evidence, and weakest where it is
  most often quoted.** The test needs breach PAIRS, and at 99% over ~1,000
  days only about 0.1 are expected even under independence. Measured on
  simulated GARCH data with genuine volatility clustering, it rejects in
  7 of 12 trials at 95% and 4 of 12 at 99% — so "independence OK" at 99%
  means none was detected, not that none is there. The example prints that
  power caveat with the result rather than leaving a clean p=1.000 to be
  read as a pass.

## Testing

```bash
python test_pipeline.py   # 3-statement build, tag fallback, distressed case
python test_capm.py       # beta recovery on synthetic data, WACC integration
python test_dcf.py        # DCF recomputed independently + sensitivity monotonicity
python test_quant.py      # BS textbook value + parity, optimizer, VaR=z·σ, factor ranks
python test_montecarlo.py # exact lognormal quantile at 6 horizons, t crossover,
                          # block-vs-iid autocorrelation, quantile stderr
python test_atlas.py      # sector medians, the filer floor, the dark palette
python test_rail.py       # filing windows, the panels, the per-row licence gate
python test_price_history.py  # the price layer: the loader against a fixture,
                          # return/volatility against hand-computed values, the
                          # growth curve against a hand-computed wealth path,
                          # the Monte Carlo identity (and the geometric mean
                          # FAILING it), a short history producing an empty
                          # cell, the write-path-only migration, the licence
                          # gate and the empty states
```

All tests are known-answer or analytic-identity checks on synthetic data and run
offline. When adding a model, add a matching known-answer test in the same style.

## Conventions

- Python 3.10+, deps: numpy, pandas, scipy, requests, yfinance. Add heavy deps
  (statsmodels, arch, sklearn, xgboost) only with the staged batch below.
- Keep modules dependency-light; options.py uses `math.erf` rather than scipy.
- Type hints + dataclasses for results; `__str__`/`summary()` for human-readable output.
- Do NOT create nested `finmodel/finmodel/finmodel` folders. The project root is
  `finmodel/` and the package is `finmodel/finmodel/`. One level of nesting only.

## Staged next (not yet built)

Fama-French (size/value/profitability/investment/momentum vs Ken French data),
GARCH(1,1) volatility, pairs trading / cointegration (Engle-Granger), ML
(XGBoost/RF/NN with walk-forward + leakage controls), execution/market-impact
(Almgren-Chriss). Heston has an MC pricer; a Fourier/characteristic-function
version and HJM rates are also open. These plug into `Universe` and `FactorModel` and feed the
eventual long/short portfolio model.

## Streamlit app (streamlit_app.py + views/)

```
streamlit_app.py       entry point: st.set_page_config + st.navigation ONLY
views/screener.py      filter/sort/rank the universe
views/company.py       statements, peer comparison, research note
views/portfolio.py     build under constraints, or assess existing holdings
views/frontier.py      efficient frontier, CAL, complete portfolio (no DB needed)
views/methodology.py   thresholds, formulas, limitations
finmodel/web/ui.py     cached DB reads, formatting, the licensing gate, footer
```

Run it: `streamlit run streamlit_app.py`. Tested by `test_streamlit.py`
(offline, via Streamlit's AppTest harness).

- **Navigation is declared, not discovered.** `st.navigation` in the entry
  point, with explicit `url_path` per page. There is no `pages/` directory:
  that convention derives sidebar labels from filenames ("streamlit app") and
  URL paths that change when a file is renamed.
- **`st.set_page_config` belongs to the entry point only.** Calling it from a
  view under `st.navigation` raises. Views set no page config.
- **Every DB read in ui.py is cached** — `@st.cache_resource` for the
  connection, `@st.cache_data` with a TTL for queries. Streamlit re-runs the
  whole script on every widget interaction, so an uncached query runs again on
  every click. `clear_caches()` is wired to the sidebar's Refresh button.
- **Caches persist across AppTest runs in one process.** Any test that changes
  the database or flips `SERVE_MARKET_DATA` must call `ui.clear_caches()`, or
  it replays the previous phase's result and silently passes.
- **Sliders that mean percentages hold integers**, not 0-1 fractions. A
  `"%d%%"` format on 0.35 renders as "0%" — this shipped once.
- **`assess_portfolio` takes `{ticker: weight}`**, not a list of dicts.
- **The same licensing gate as the API**: `ui.strip_market()` and the
  `PRICE_DERIVED_METRICS` filters. SEC data is public domain and
  republishable; scraped price data is not. Off by default, and the footer
  says so.
- **requirements.txt is the superset** (core + web + streamlit) because
  Streamlit Cloud only reads that filename. `requirements-core.txt` is the
  models alone; `requirements-web.txt` adds FastAPI. CI installs the superset
  so an undeclared dependency cannot pass.

## Market Atlas sector strip (finmodel/web/atlas.py)

The screener leads with a row of sector cards — name, median FCF margin,
change pill, area sparkline — and a four-statement market summary, on BOTH
surfaces: `build_site.py` renders it at build time, `views/screener.py`
renders it through `ui.load_atlas_html()`. One module produces the markup
for both. Tested by `test_atlas.py`, offline.

- **The metric is the MEDIAN free-cash-flow margin per sector per fiscal
  year**, from `financial_history` joined to `companies`. Nothing on the
  page touches a price: the one number a sector strip would most obviously
  show — an index level — is exactly the number the licensing position
  forbids. The median, not the mean, for the reason stated throughout this
  file: eight filers at 1% and one at 90% have a mean of 10.9%.
- **A fiscal year needs `MIN_FILERS` (8) constituents or it is dropped, and
  the surviving count is printed on the card.** Fiscal years do not align:
  on the live index FY2026 holds 28 IT filers and 1 Materials filer because
  most of the index has not filed yet. A median over one company is not a
  sector, and drawing it invents a swing that is pure sampling. The
  consequence is that cards end on different years — Industrials at FY2026
  next to Energy at FY2025 — and the span on each card says so. Forcing a
  common year would throw away complete observations to tidy a grid.
- **The zero baseline is drawn whenever the series goes negative, not only
  when it crosses.** Utilities is persistently negative (medians around
  −9%); scaled to its own min and max it draws the same shape as a healthy
  climb. Zero enters the y-domain and the fill hangs from the dotted rule
  rather than from the frame, so the deficit is the area you see.
- **The summary states evidence and never a verdict.** Same rule as
  `research.py`, applied to the slot most likely to drift: it is where
  Google Finance puts news. Statements are generated from the aggregates,
  each carries its filer count, and `test_atlas.py` greps the output for
  buy/sell/attractive/overvalued and friends. One of the four is always a
  coverage note, because what a dashboard is standing on is the first thing
  a reader should be able to check.
- **The strip is decoration and must fail like decoration.**
  `atlas.from_database` swallows the read and `atlas_html([])` returns an
  empty string, so a broken history query costs the strip and not the
  screener. `test_web.py` asserts both directions by building the page from
  a fixture below the filer floor.
- **`glyphs._vals` dropped None but not NaN.** `float("nan")` converts
  without raising, so a NaN reached an SVG coordinate and emitted
  `points="85.0,nan"`, which a browser draws as nothing — indistinguishable
  from a legitimately flat mark. pandas produces NaN for every missing
  cell, so this was the common case. It is filtered now.

## The right rail: Portfolio, Watchlist, Upcoming (finmodel/web/rail.py)

The screener is two columns. The sector strip stays full width above both;
the main column keeps the tools and the table; the rail (~316px, stacking
below at narrow widths) carries three panels. One module renders them for
BOTH surfaces — `build_site.py` for the static page, `views/screener.py`
through `ui` — like atlas.py, and for the same reason. Tested by
`test_rail.py`, offline, plus browser checks in `test_web.py` and
`test_streamlit.py`.

- **The lists live in the viewer's browser, behind `list / add / remove`.**
  The static site is files on a CDN with no server to write to, so a DB
  table could only ever be filled by the Streamlit app and the published
  site would have no lists at all. The interface is three calls wide so a
  table can replace the store later without touching the panels.
- **Every storage read and write is wrapped.** `localStorage` throws in a
  private window and where site data is blocked, and returns null after a
  clear. All three cases render the empty state. The same applies to
  `SessionLists`, which is the Streamlit half: `st.session_state`, not a
  new third-party component, so the panels are shared and only the backing
  store differs. It is per session there and per browser on the static
  page, and the note under the panels says which — never "your portfolio",
  which would imply an account.
- **Only tickers in the loaded dataset can be stored**, and an unknown one
  is dropped at render as well as refused at add. A stored ticker with no
  data behind it draws a row of blank cells, which reads as missing data
  about a real company rather than as a typo.
- **An absent reading is an EMPTY cell.** Not a dash, which reads as a
  value in a column of numbers, and not a zero, which is a different claim.
  The row stays intact. `rail._num` applies the `glyphs._vals` rule (NaN is
  missing) on both surfaces, and `railNum` does the same in the browser.
- **Two renderers, one set of column definitions.** Only the browser can
  know what is in its own storage, so the static page renders its rows in
  JS; the columns come from `rail.COLUMNS` injected into that JS, because
  the two surfaces showing different columns is the divergence that would
  be invisible until someone compared them side by side.

### Upcoming is a list of events from providers, not a list of filings

- **The panel renders `Event`s and never asks where one came from.** Each
  row carries `kind` (filing / earnings / economic), `source`, `licence`
  and `exact`. Adding a government release calendar or a vendor earnings
  feed means writing a provider and listing it in `rail.providers_for`; it
  must not mean reopening the panel.
- **The licence is per ROW, and it is the existing gate.** US government
  calendars (SEC, BLS, BEA, Census, the Fed) are government work and
  publishable; a vendor compilation sits where the price and profile
  columns sit. `ui.strip_market_events` reads the same module-level
  `SERVE_MARKET_DATA` as `ui.strip_market`, and is passed to
  `events.collect` as the gate — there is no second switch. Filtering per
  row means an unlicensed vendor feed cannot blank a public-domain
  calendar beside it.
- **The derived filing window is a first-class provider, not a
  placeholder.** It is the only one that needs no network and no vendor,
  and it answers a different question from an earnings date.
- **It reads three things from a company's own filings and assumes
  nothing else**: the cadence (median gap between its period ends, taken
  from the filer rather than assumed to be 365 days — a 52/53-week
  retailer is not), the next period end, and the lag between a period
  closing and the 10-K appearing. The lag's observed spread is the width
  of the window, floored at ten days: two filings that landed on the same
  day are not evidence that the next one will.
- **`filed` is the EARLIEST filing carrying a period, not the latest.** A
  fiscal year reappears as the comparative column of the next year's
  10-K, so the latest filing reporting FY2025 is usually the FY2026
  report — a year of apparent lag no company ever took.
- **A window, never a date.** `events.window_label` prints "late Aug
  2027", or "Mar 2027" when the band is wider than twelve days, or
  "Feb–Mar". Calling a 30-day statutory band "mid March" would claim a
  fortnight of precision it has not got.
- **Nothing is produced where the history cannot support it**: fewer than
  two period ends, an implausible cadence, or a window that has already
  closed. That last one means the filing has almost certainly been made
  and this dataset is behind; projecting to the cycle after it would
  quietly skip a year. Those companies are counted, not drawn.
- **The empty state names the provider it is waiting on.** No data yet,
  nothing due, and a licence gate closed over every row look identical
  otherwise. An earlier draft of this panel shipped plausible sample dates
  and was rejected; a derivation that silently falls back to a guess is
  the same failure with better manners.

### The schema change this needed

`financial_history` stored `fiscal_year` as an integer label and nothing
else, while `statements.py` reads real period end dates and deliberately
ignores the filer's own `fy` tag. So the dates behind the label were being
discarded at the DB boundary.

- `statements.annual_period_dates` resolves `{year: period_end, filed}`
  over the income statement's duration tags, and `Financials` carries
  `period_ends` / `filed_dates`. `web/loader.py` writes them into the new
  `period_end` and `filed_date` columns, in `schema.sql` and the
  `SQLITE_DDL` mirror alike.
- **The migration runs on the WRITE path only.** `CREATE TABLE IF NOT
  EXISTS` does nothing to an existing table, so `upsert_history` calls
  `ensure_history_columns` once per process. It is deliberately NOT in
  `init_schema`: the app opens the committed `data/sp500.db` on every
  start, and a schema change triggered by someone merely viewing a page
  would rewrite a file in the repository.
- **The existing dataset therefore has no period_end, and the panel is
  empty until the worker next runs.** `Database.filing_period_rows`
  returns `[]` rather than raising when the columns are absent, which is
  what makes that an honest empty state instead of a traceback on the
  screener.

## Ratio sets: what the screener table is about (web/ratio_sets.py)

A screener with one fixed column set answers one question. The "Ratio
set" control at the head of the table swaps which metric columns it shows
AND what it sorts by: Overview, Profitability, Cash flow, Leverage &
liquidity, Growth, Forensic scores, Valuation. Defined once and used by
both surfaces — `views/screener.py` renders server-side,
`build_site.py` injects `spec_json()` into the page's own renderer, the
same split rail.py uses. Tested by `test_ratio_sets.py`, offline.

- **`lower=True` flips the SORT and nothing else.** Accruals, debt/equity,
  net debt/EBITDA, the Beneish score and every valuation multiple carry
  it. It does not flip a colour: colour on this page marks direction (a
  number rose, a number fell) and overloading it with judgement is what
  research.py refuses to do. `test_ratio_sets.py` asserts both halves.
- **A missing reading sorts LAST, in both directions and on both
  backends.** `NULLS LAST` is Postgres-only and SQLite puts NULL first on
  ASC, so the first ascending ratio set led with every company that
  reports no interest coverage at all — which reads as "these are the
  most fragile names in the index". `Database.screen` orders on
  `(col IS NULL)` first, which is false-before-true on both engines.
- **Overview keeps the glyph columns.** The sparklines, margin bullets and
  threshold marks are the reason that table is not a dataframe, so the set
  carries `glyphs: True` and the numeric renderer is used for the rest.
- **Valuation is empty and says why.** Every column in it lives in
  `market_data`, which models all of them and holds zero rows. A wall of
  blank cells reads as "no company in the S&P 500 has a P/E", so the set
  carries a one-line note naming the table, the row count and the licence
  flag. The option is NOT hidden and NOT disabled: what the dataset cannot
  answer is as much a fact about it as what it can — the same argument the
  ratio-coverage panel makes per company.
- **The sidebar's "Sort by" has a `By ratio set` default** that follows the
  selected set, including its direction. The explicit choices still
  override it.
- **Formatters cannot cross into JavaScript**, so each column ships the
  NAME of a format and the static page holds one function per name. The
  set membership and the `lower` flags — the parts that could silently
  diverge — are injected, not restated.

## The Portfolio page: the holdings table and the exposures (web/book.py)

The approved layout: control bar, the strategy's own description, a
five-tile KPI row, then the holdings table beside sector exposure and
weighted characteristics.

- **There is no funnel panel, and the data behind one is still there.**
  "How the universe narrowed" was removed on request. `build_portfolio`
  still returns `universe_size`, `rejected` and `eligible_size` and
  `PortfolioResult` still carries all three; `book.py` has no
  `funnel_html` and the view draws no such card. Removing the rendering
  and keeping the data is deliberate: the JSON API already serves those
  three fields, so a panel elsewhere — or a caller of `build_portfolio` —
  still has the whole descent. Do not reintroduce the panel, and do not
  "tidy up" the now-unused fields on `PortfolioResult`.
- **Amber means a constraint is binding**, on a position sitting exactly
  on the position cap and on a sector exactly on the sector cap. That is a
  different fact from "this is the largest holding", and it is the one a
  reader needs.
- **The sector bars are scaled to the CAP, not to 100%.** A full bar means
  the limit decided the number; scaling to 100% draws a 40% sector that
  has run into its 40% limit as a bar not quite half full, which reads as
  headroom at exactly the moment there is none.
- **The amount column is weight times capital.** It needs no data the page
  does not have and it is the question every weight column raises. With no
  capital set the column is omitted rather than printed as zero.
- **The licence filter matched by SUBSTRING, and "pe" is inside
  "oPErating".** `weighted_operating_margin` — a filed figure, public
  domain, nothing to do with a price — was withheld on every deployment,
  and the page showed a blank cell with no reason. The keys are
  `weighted_<metric>`, so `_unpriced` compares the metric name whole.
- **Both tabs render on every run**, so the two download buttons need
  distinct keys; Streamlit derives an id from the parameters otherwise and
  refuses the second one.

### Saving a built book into the rail (rail.replace)

"Save to Portfolio" puts the holdings in the screener's Portfolio panel,
through the existing `list / add / remove` interface and nothing else.
That interface is three calls wide precisely so the backing store can
change without the panels changing; writing to `localStorage` from the
Portfolio page, or opening a second store, would throw that away.

- **It is EXPLICIT and it REPLACES.** Not automatic on every build — a
  build happens on every slider nudge, and silently wiping tickers
  somebody typed by hand is destructive. A built portfolio is a complete
  set, so merging would leave a list that is neither the book nor what
  was typed and no reader could tell which rows were which. The caption
  says it replaces before the press; the result says what happened after.
- **`replace` is one call, not a loop of `add`.** Adding a set a ticker
  at a time hits `MAX_TICKERS` part-way and leaves a truncated book under
  a heading that says otherwise, and it has to clear the list first to
  make room — so a failure half-way loses what the reader had and stores
  nothing in its place.
- **The rail keeps its cap of 12.** It is a panel beside a screener and
  the full book is on the page that built it. `replace` keeps the LARGEST
  positions by weight and returns the count that did not fit, which the
  message states; it is never silently dropped.
- **The stored shape is `[TICKER, weight]`, and `list()` did not change.**
  A weight needs somewhere to live, so an entry is a pair with a null
  weight for a hand-typed ticker — which genuinely has no weight and must
  not be given one. `list()` still returns tickers, so the panels, the
  renderers and `rows_for` were untouched; `weights()` is the new read.
  A legacy entry that is a bare string still reads, because a list already
  in somebody's browser must survive a shape change, and `parse_entries`
  handles both on both surfaces.
- **The Weight column comes from `COLUMNS`**, so it appears on both
  surfaces or neither — the divergence that would be invisible until
  someone compared them. `rows_for` merges the weight onto a COPY of the
  company row, because `_index` is the cached index the table and every
  other panel read.

## The price layer: price_history and what the Portfolio page does with it

`market_data` is 33 columns, one row per CIK, point in time. It cannot
hold a series, so every figure on the Portfolio page that needs one — a
holding's return and volatility, the book's expected return, the growth of
capital, the distribution of where it lands — had nothing to stand on.
`price_history(cik, date, close, adj_close, volume)` and
`benchmark_history(symbol, date, close, adj_close)` are that layer.
Tested by `test_price_history.py` (173 checks, offline) plus the page
checks in `test_streamlit.py` and the export check in `test_web.py`.

```
data/yahoo.py          the fetch and the audit — reused, NOT reimplemented
web/prices.py          the worker pass: frame -> rows -> tables
web/series.py          what the stored series says: stats, curve, simulation
web/growth.py          the markup for both panels, and the empty states
```

- **Weekly bars are the default, and it is a repository-size decision.**
  503 tickers x 5 years DAILY is ~634,000 rows, about 31 MB with volume,
  against a committed `data/sp500.db` of half a megabyte — and git keeps
  every version, so each refresh commits another full copy. Weekly is
  about a fifth of that, it is what the approved chart is drawn at, and it
  serves every figure the page reports. `interval` is an explicit
  parameter of `attach_price_history`, of `worker.py --price-interval` and
  of the workflow input, so daily is a decision somebody makes rather than
  a default nobody noticed.
- **The tables are created on the WRITE path only.** Same rule and same
  reason as the `period_end` migration: `init_schema` runs on every app
  start against the committed `data/sp500.db`, and `CREATE TABLE IF NOT
  EXISTS` on a table that does not exist yet is a WRITE — so merely
  viewing a page would rewrite a file in the repository. `schema.sql`
  carries the DDL below a `-- >>> WRITE PATH ONLY` marker and
  `Database._schema_parts` splits on it; `store.PRICE_DDL` mirrors it for
  SQLite; `ensure_price_tables` runs it, called once per process from
  `upsert_prices`. Every reader returns `[]` when the tables are absent.
- **The benchmark is not a filer.** No CIK, no `companies` row, so it has
  its own table rather than a sentinel CIK that would break the Postgres
  foreign key and that every join would then have to exclude.
- **SPY, not ^GSPC, and `auto_adjust=True` on BOTH sides from ONE
  request.** The index level is a price return; the ETF trades and its
  adjusted series is a total return, which is what the holdings are
  measured on. A price-return strategy against a total-return benchmark
  loses roughly the dividend yield every year and reads as a strategy
  failure; a benchmark on a different vintage or calendar produces a gap
  that is entirely bookkeeping.
- **`align="none"` on the download.** A common sample across five hundred
  names drops every date on which any one of them did not trade, which is
  most of them. Alignment is the reading side's job, per book, where a
  short history is visible AS a short history.
- **A transposed response must raise.** `reindex(columns=tickers)` turns a
  transposed frame into the right shape and entirely NaN, which reads
  downstream as "every symbol you asked for has been delisted" — and
  yfinance 1.8 and pandas 3 are both major versions away from what
  `data/yahoo.py` was written against. `normalize_download` checks whether
  the tickers are in the INDEX and raises naming them; `check_panel`
  raises when a parse produced no usable data for any ticker. The sandbox
  reaches no feed, so this is the one failure that can only show up live,
  and it has to be loud there rather than a blank chart later.
- **ONE window rule for all three figures (`series.common_window`).**
  `dropna(how="any")` on a panel is a JOINT operation: one holding with
  twenty bars truncates every other to twenty. So the holdings are ordered
  by their own history and the longest prefix clearing `MIN_COMMON` is
  taken, and the names left out are RETURNED and named on the page —
  drawing a curve for a different book than the table lists is the failure
  to avoid. This was not originally shared: the curve dropped a short name
  and carried on while the simulation returned nothing, so adding one
  recently-listed holding to a book of twelve removed the whole wealth
  panel and left the chart, which reads as a bug in the panel rather than
  as a fact about the history.
- **A holding below `MIN_OBSERVATIONS` (40) gets an EMPTY cell.** Filing
  coverage is not price coverage — a spun-out company files years of
  carve-out financials while its stock has months of history. Not a zero,
  which is a different claim, and not a figure annualised from six
  observations. `seed_price_history` gives every fifteenth demo name a
  history below that floor, read FROM `series.MIN_OBSERVATIONS` rather
  than written down, so raising the floor cannot leave the fixture above
  it and the empty cell untested.
- **`annual_return` is GEOMETRIC and `expected_return` is ARITHMETIC, and
  both are labelled.** The geometric figure is the rate that turned the
  first price into the last, which is what a reader means by "what did it
  return". The arithmetic one is what the simulator's drift slot wants.
  Passing the geometric mean there runs every path light by about
  sigma^2/2 — it does not raise, it returns a plausible distribution
  centred in the wrong place. The KPI tile says "arithmetic p.a." for that
  reason, and `test_price_history.py` asserts that the wrong mean fails
  the identity.
- **`SimulationResult.terminal` is terminal WEALTH per 1.00 invested.**
  Every quantile subtracts 1 before being treated as a return. The
  identity that catches it, `exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1` with
  `w'mu` and `w'Sigma w` — not an average of the per-asset geometric
  returns, because diversification shrinks the portfolio variance below
  any weighted average of the asset variances — is computed beside the
  simulated median and PRINTED under the quantile table, so the page
  self-checks on real output and not only in a test.
- **Correlation on log returns, portfolios on simple returns.** The
  covariance handed to the simulator comes from
  `prepare_returns(kind="log")` and is paired with an ARITHMETIC mean of
  the simple returns, which is what weights multiply.
- **Every quantile carries its standard error**, and the table prints one
  per row. The 99% is several times the 95%'s because the density out
  there is thinner.
- **`audit_prices` runs in the loader, and the flags are counted, not
  dropped.** `reversal` is the one that matters: a real crash is not
  undone the next day and a mis-adjusted price is, almost exactly. March
  2020 produced genuine moves past every threshold, so this marks what to
  open rather than what to delete.
- **Everything here is behind `SERVE_MARKET_DATA`, and the empty states
  say WHICH thing is missing.** `series.from_database` checks the gate
  FIRST and reads nothing at all with it closed. Four cases that look
  identical as a blank chart get four different sentences: the gate is
  closed, the table has no rows, these holdings have none, or the history
  is too short. The licence flag is part of the view's cache KEY, because
  a memo that ignored it serves the closed-gate answer after the flag is
  turned on — which makes a licence test pass in both directions.
- **`export_dataset.py` empties both tables**, so a price series can never
  reach the committed dataset, and `test_web.py` asserts it with rows
  present beforehand.
- **The curve is NOT a point-in-time backtest, and the pill says so.** The
  screen ran once on the filings public today and the holdings were then
  carried back over past prices. A replay re-runs the screen at each
  rebalance date with `as_of=DATE`; labelling this one as though it had
  would be the most flattering lie on the page.
- **`gw-thr` named two different things and both stylesheet rules fired.**
  The threshold rule in the fan SVG and the tiles grid shared a class, so
  `stroke` and `display:grid` landed on whichever element matched first
  and the tiles grid measured zero high. The line is `gw-vthr` now. Found
  in the browser, which is the only place it shows.
- **Streamlit's markdown container is 16px/1.6 and these are `<p>`
  elements**, so `.gw-sub`, `.gw-note` and `.gw-id` tie it on specificity
  and lose on source order. Measured before the fix: the caption at 13px
  against 14px and the note at 16px/28px against 11.5px/20.1px. They carry
  `!important` rather than a Streamlit-only selector, because the markup
  is shared and the two surfaces must measure the same.
- **Streamlit's segmented control emits `data-variant="segmented_control"`
  and marks the current button with `aria-checked`**, not with a
  `data-testid`. Anchoring on a testid matched nothing and the controls
  rendered at Streamlit's own 14px/16px against the approved 12px/13px.

### Inverse-volatility allocation, now that something can supply it

`build_portfolio(..., volatility=..., allocation="inverse_vol")` existed
and was dead, because the schema held no series. `universe_volatility()`
fills it from `price_history`.

- **Measured per ticker on that ticker's own calendar.** A name with no
  measurable volatility is ABSENT from the map rather than carrying a
  placeholder; `_allocate` uses the median of what it has for it, and
  falls back to equal weight entirely below two.
- **The fallback is stated, not hidden.** With the gate closed or the
  table empty the map is empty, the book comes out equally weighted, and
  the page says the weights are NOT inverse-volatility weights. Score
  weighting remains the default.
- **The position cap still binds first.** `max(risk.max_position, 1/n)` is
  25% on four names, so a four-name book is equally weighted whatever the
  allocation asked for. That is the cap doing its job; the proportionality
  is asserted on `_allocate` directly and the ordering on a ten-name book.

### The fetch workflow commits nothing

`.github/workflows/price-history.yml`, manual dispatch. It fetches, audits
and reports, and then stops. It deliberately does NOT copy the ending of
`sp500-real-data.yml` (`git add -f`, commit, `git push origin HEAD:main`,
Pages deploy), for two separate reasons: a price series is scraped vendor
data and committing it would publish the one thing the repository is
careful never to redistribute; and this run loads prices only, so
committing `data/sp500.db` from it would replace the published
filings dataset with whatever this run happened to hold. `permissions:
contents: read`. The filled database leaves as a build artifact, with the
audit as a second artifact and the counts in the job summary. To fill a
real deployment, set the `DATABASE_URL` secret and dispatch with
`use_live_database: yes` — the worker writes, the app reads.

**The consequence is that the committed dataset has no price history and
the panels are empty until a run with a real database happens.** That is
the same honest-empty-state position the Upcoming panel is in, and the
panels name what they are waiting on rather than drawing a generated
series.

## The company page: identity, tabs and ratio coverage (web/detail.py)

The company page is one layout on both surfaces — `views/company.py` under
Streamlit and the `#c/TICKER` view on the static site — and
`finmodel/web/detail.py` holds the markup for both, the way atlas.py and
rail.py already do. Tested by `test_ratios.py` plus the browser checks in
`test_web.py` and `test_streamlit.py`.

- **Colour marks the FAVOURABLE direction, not the increase.** In the
  statement table a rise is green for revenue and red for debt.
  `detail.STATEMENTS` carries a `lower` flag per row and the flagged rows
  print a quiet "lower is better" beside the label. The obvious rule —
  colour the increase — paints a rising debt column green, which reads as
  "good" to anyone scanning it, and it shipped that way in a layout mock.
  A row added to that table must have its polarity decided explicitly:
  cost of goods sold, interest expense, total liabilities and the diluted
  share count would all take the flag.
- **An absent figure is an EMPTY cell.** `detail._money`/`_pct`/`_x`
  return "" where `ui.fmt_*` return "—". In a column that is read down, a
  dash is a value; the table's job is to be scanned.
- **There is no price chart on the COMPANY page.** When this was written
  the schema had no price history at all. It has one now
  (`price_history`), so a chart here is possible rather than invented —
  but it would be licence-gated, empty on the committed dataset, and the
  anchor visual is deliberately a FILED metric with the operating margin
  over it. Adding one is a decision to make on purpose, not a gap to fill
  because the table exists. The margin keeps its own scale because a
  percentage against a currency axis would otherwise sit flat on the
  baseline.
- **A tab with no data source says so, in the pane.** Earnings needs a
  quarterly period parser that does not exist and Events needs a provider
  that is not wired; `detail.GAPS` states both. Neither gets sample rows,
  which is the same rule the Upcoming panel follows.
- **Streamlit's widgets are restyled, not designed around.** The tab bar,
  the chart's metric select and its span pills are real controls pulled
  back to the approved chrome through `st-key-*` classes, which Streamlit
  emits from the widget key and which therefore survive an emotion-hash
  change. Dead chrome would be worse than no chrome, so every control
  does something.
- **Streamlit's markdown container is 16px/1.6.** The approved body is
  13px/1.45, so the cards, the KPI tiles, the coverage grid and the tables
  set both explicitly. Without that every row of every card is two pixels
  taller than the layout that was signed off, which is invisible per row
  and obvious down a page.

### Ratio coverage is computed, never written down (web/ratios.py)

Eight categories, each scored out of ten named ratios, with a blocked
category naming WHY it is blocked.

- **The counts come from the row, not from a table of answers.**
  `coverage()` is handed the company row, its filed history and the market
  row, and asks of every input: is this a column the schema carries at
  all, and does THIS filer carry a number in it? A field is "in the
  schema" exactly when the row dict has the key, because `SELECT *`
  returns one key per column. Nothing restates the DDL, so a migration
  that adds `current_assets` to `financial_history` moves the liquidity
  count on its own — `test_ratios.py` asserts exactly that.
- **Three blockers, not one.** `needs schema` is a line item concepts.py
  extracts and the database drops; `needs a price feed` is the licence
  gate over `market_data`; `not filed` is the company's own disclosure.
  The mock attached one fixed string with a CSS `::after`, which cannot
  say two different things in two cells and goes on saying whichever it
  was after the schema moves.
- **concepts.py extracts 35 line items and `financial_history` keeps
  eleven.** That is why liquidity is one ratio (the `current_ratio`
  carried on `companies`, latest year only) and efficiency is two. The
  numbers in the layout mock were estimates and were wrong; the panel does
  not reproduce them.
- **The closed gate must not name the multiples.** A tooltip reading
  "Trailing P/E — needs a price feed" puts the withheld layer's vocabulary
  back on the page, and `test_streamlit.py` greps for exactly those
  strings with `SERVE_MARKET_DATA` off. Priced ratios are counted, not
  named.
- **The static site embeds the answer, not the rule.** Unlike the rail's
  lists, coverage depends on nothing the browser knows, so `build_site.py`
  computes it per company at build time and ships `[[count, reason], ...]`
  — the atlas.py pattern. Full markup for 497 companies would be a
  megabyte of duplicated spans.

### The split starts under the strip

The approved dashboard puts the two-column split directly below the sector
strip, so the rail runs beside the market summary as well as the table.
With the summary full width above the grid the rail began level with the
table's first row and the top of the page carried a 316px hole.
`atlas.strip_html` and `atlas.summary_html` are rendered separately for
that — `build_site.atlas_sections` and `ui.load_atlas_parts` — and
`atlas_html` is kept for callers that want both.

- **The rail is pinned, not weighted.** Streamlit sizes columns by ratio,
  so a rail set by weight grows with the window: measured at 1920px it
  reached 417px against the approved 316. `views/screener.py` pins the
  column in CSS off a marker element inside it, reached with `:has()`;
  anchoring on `nth-child` would move the first time a column was added.
- **The panels are one card holding the controls.** Stock widgets cannot
  reach the approved density — a full-width text input and two buttons per
  panel is 120px of chrome under a 90px table — so the markup renders with
  `frame=False` inside a keyed container that supplies the border, and the
  add row is a small input with two icon-width controls on one line. The
  widget KEYS are unchanged, because they are the behaviour contract
  `test_streamlit.py` holds the rail to.
- **A card is a hairline on the page ground, not a raised tile.** The
  sector cards, the summary and the rail panels all carry a 1px rule, an
  11px radius and no fill.

### The navigation is three pages

`views/frontier.py` and `views/methodology.py` are off `app.PAGES` and
still on disk, both still tested. Their absence is deliberate;
`test_streamlit.py` asserts the navigable set and that neither file was
deleted.

## Dark is the default (tokens.DEFAULT_DARK)

Every surface renders dark unless the viewer asks for light. The static
page's unqualified `:root` carries the dark palette, `prefers-color-scheme:
light` and `data-theme="light"` reach the light one, and the Streamlit app
follows `theme.base` in `.streamlit/config.toml` (Streamlit resolves its own
text and widget colours server-side, so a media query there paints one
theme's text over the other's ground — see theme.py).

- **Flipping the default is not a swap of two hex values.** The glyph
  opacities were calibrated against white, where a 10% wash of a colour is a
  visible tint; against near-black the same 10% is the background. Each
  palette now carries its own (`fill_op`, `track_op`, `l1_op`, `off_op`,
  `tick_op`, `mono_pct`) and `glyphs.CSS` reads them as custom properties
  with the light values as fallbacks. Measured: sparkline fills and health
  "off" segments were invisible on black at the old numbers.
- **A hairline is a step DOWN in luminance on white and a step UP on
  black.** `line`, `hair` and `hover` are chosen against their own ground,
  not inverted. `test_atlas.py` asserts the ordering page < hover < line.
- **`#0c0f12` reads as charcoal, not black.** The dark background is
  `#0a0a0b`, near-neutral; the blue cast is gone. Changed in tokens.py only
  — it remains the single source of truth, and `.streamlit/config.toml` is
  the one place a hex is repeated because TOML cannot import Python.
  `test_atlas.py` asserts the four values still match `tokens.DARK`.
- **The exception-based colouring survives the flip.** A healthy row is
  still uncoloured; the neutral is simply light ink instead of black.
  Contrast of `up`, `down`, `warn`, `ink` and `accent` against the dark
  background is asserted at 4.5:1, and `up`/`down` are checked for hue
  distance AND greyscale separation so the deuteranopia-safe pairing holds.
- **The toggle's first press must leave the default.** Reading an unset
  `data-theme` and flipping to "dark" made the first click appear to do
  nothing, because dark was already what was showing.

## Return statistics and performance (returns.py, performance.py, data/yahoo.py)

Ported from the FINA4472 return-statistics and multi-asset notebooks, with the
corrections that moving from teaching code to production requires. Tested by
`test_returns.py`, `test_performance.py`, `test_yahoo.py` — all offline.

- **TWR is invariant to flow size only for pro-rata contributions.** Adding
  money in proportion to current holdings leaves the asset mix untouched, so
  returns after the flow are unchanged and TWR measures the strategy alone —
  which is the entire point of TWR. `contribution_weights` defaults to
  `'pro_rata'` for that reason. `'equal'`, `'initial'` or an explicit array
  genuinely change the mix and therefore every subsequent return; that is real
  portfolio behaviour, not an artefact, but it does break the invariance.
  The test suite asserts both halves.
- **With no external flows, MWR equals annualized TWR exactly.** Asserted to
  1e-8. If that identity ever breaks, the cash-flow signing or the day count
  is wrong.
- **Cash flows dated before the price history raise.** The notebook version
  silently applied them on day one, where they are indistinguishable from the
  opening capital and quietly inflate the capital base.
- **XIRR returns NaN rather than a number when no root is bracketed**, and
  `sign_changes` warns when the flows alternate more than once, because the
  NPV equation can then have several roots.
- **variance_drag is the Jensen gap**, `periods x (mean(r) - mean(log(1+r)))`,
  which is non-negative by construction and is what the sigma^2/2 result
  refers to. It is NOT the difference between the two annualized returns —
  that can be negative, because compounding is convex (`exp(x)-1 > x`) and
  for a high-mean low-variance series the convexity gain exceeds the drag.
  Do not "fix" a negative annualized gap; it is arithmetic.
- **kurtosis_concentration is the reason returns.py exists.** Excess kurtosis
  is a fourth moment, so one 12-sigma observation contributes 20,736 where an
  average day contributes 1. A 2,500-day sample can post excess kurtosis above
  30 on the strength of two observations. The share of the fourth moment held
  by the top k observations separates a genuinely fat-tailed series (share
  spread wide) from a bad dividend adjustment (share above ~85%). Measured
  over 40 samples of 2,512 draws: t(3) 59%, t(5) 28%, t(6) 17%, two planted
  spikes 89%. A high share also flags distributions whose population kurtosis
  does not exist (t with df <= 4), where the statistic is simply not estimable.
- **Never use t(3) as a "fat tails" fixture.** Its population kurtosis is
  infinite, so the sample statistic never converges and concentration is as
  high as a bad print's. t(5) or t(6) have finite kurtosis and behave.
- **Jarque-Bera is tested by its rejection RATE, not one sample.** A correctly
  calibrated 5% test rejects 5% of true nulls, so asserting that one normal
  draw passes is a flaky test by construction. The suite runs 400 samples and
  checks the rate lands near 5%.
- **audit_prices before trusting any moment.** `reversal` is the strongest
  flag: a real crash is not undone the next day, a mis-adjusted price is,
  almost exactly. `jump` and `sigma` alone fire on genuine crisis days too.
- **The price cache records its vintage.** Yahoo restates history
  retroactively, so the same request on two dates returns different numbers.
  Keying a cache only on the date range serves a stale vintage forever without
  saying so — the FINA4472 notebook has exactly this bug. `max_age_hours`
  defaults to 24 and the cache key separates `auto_adjust` settings, because
  adjusted and quoted prices must never share an entry.

## EDGAR User-Agent (data/edgar.py)

- **Normalise the User-Agent before it reaches a header.** HTTP forbids CR
  and LF in header values, so `requests` raises `InvalidHeader` and nothing
  is sent. A value pasted into a GitHub Actions secret box almost always
  carries a trailing newline. The failure is brutal to diagnose from
  outside: CI masks the secret in its own error (`'***'`), every endpoint
  fails identically, and it looks exactly like SEC blocking the runner's IP.
  `normalize_user_agent` collapses whitespace; `EdgarClient` applies it at
  construction so one chokepoint covers every caller. `BulkData` and
  `sp500.fetch_sp500` do the same for their own headers.
- **The regression test asserts header legality, not tidiness.**
  `test_edgar.py` checks that `requests.PreparedRequest.prepare_headers`
  *rejects* a raw trailing newline and *accepts* the normalised value. A
  string-equality test would have passed while the bug remained.
- **Verified live.** `.github/workflows/check-edgar.yml` (manual dispatch)
  pulls real filings using only `EDGAR_USER_AGENT` and reports each layer
  as a workflow annotation. Annotations are readable through the API when
  log archives are not, so failures stay diagnosable from a sandbox.
  Confirmed working: MU -> CIK 0000723125, 632 us-gaap concepts, full model
  build. Micron FY2022-FY2025 revenue reconciles exactly to reported
  figures, which validates the duration-period parser against real data.
- **The parser correctly ignores the `fy` label and uses period end dates.**
  Micron's FY2026 10-K tags the prior year (2024-08-30..2025-08-28) as both
  fy2025 and fy2026. Trusting `fy` would silently pick the comparative.

## S&P 500 focus and Yahoo profiles (data/profiles.py)

The project's primary universe is the S&P 500. `worker.py --sp500` is the
main path; `--universe` still works for whole-market sweeps but skips the
profile pass.

- **`.info` is affordable at 500 names and not at 8,000.** `market.py` never
  calls it, and that rule is right *for the whole market*: one HTTP round
  trip per ticker is hours across ~8,000 filers. Measured on a GitHub runner
  it returns in 0.2-0.5s, so the S&P 500 costs about four minutes.
  `data/profiles.py` exists only for a bounded universe and raises above
  `MAX_REASONABLE` (1,200) unless `allow_large=True`. Do not reach for it in
  whole-market code.
- **Forward P/E now has a source.** `valuation.py` leaves `forward_pe` empty
  because analyst consensus is not in SEC filings. Yahoo has it, along with
  forward EPS, PEG, payout ratio, price targets and the 52-week range.
- **GICS sectors beat SIC-derived ones for this index.** The constituent list
  carries `gics_sector` and `cik`, so `--sp500` uses them directly.
  `compare_sectors` reports where Yahoo disagrees with ours — neither is
  authoritative, but a misclassified company is benchmarked against the wrong
  peers and that is invisible in the output.
- **Yahoo's dividendYield scale is not stable across versions.** Current
  releases report a percent (0.32 meaning 0.32%); older ones reported a
  fraction. `_dividend_yield` derives the scale from `dividendRate / price`
  rather than assuming either, because hard-coding one eventually tells a
  user that Apple yields 32%.
- **`upsert_market` writes only the columns supplied.** Prices arrive from
  `attach_valuation` and profile fields from `attach_profiles`, so a full-row
  write makes whichever runs second blank the other with None. It now uses
  ON CONFLICT DO UPDATE on the supplied columns; `INSERT OR REPLACE` deletes
  the row first and reverts every unlisted column to its default. The failure
  was silent — row present, page rendering, numbers gone — so `test_profiles.py`
  writes two partial passes and asserts both survive.
- **Everything from profiles is behind SERVE_MARKET_DATA.** It is scraped
  vendor data, in the same licensing position as the price fields.

### Validating against real data

`validate_real_data.py` checks a loaded database rather than the models:
coverage per metric, plausibility ranges wide enough to catch a unit error
without second-guessing the market, benchmark sanity, scorecard pass rates by
sector, research notes, portfolio construction, and that every Streamlit page
renders. Thresholds come from `EXPECT_MIN_COMPANIES` / `EXPECT_MIN_FORWARD_PE`
so a `--limit` smoke run is a legitimate use.

`.github/workflows/sp500-real-data.yml` runs the whole thing on live data into
throwaway SQLite. It is the only place the real pipeline executes: the
development sandbox reaches neither SEC nor Yahoo. Smoke-test with a small
`limit` before the full ~503-name run.

## Revenue is resolved by MAX, not first-wins (concepts.SUBSET_MAX)

A full S&P 500 run reported a 9,587% operating margin for Essex Property
Trust: revenue $9.38M against operating income $899M. Every REIT and insurer
in the index was distorted the same way (UDR, EXR, CCI, AMT, MetLife).

The cause is accounting, not parsing. `RevenueFromContractWithCustomer
ExcludingAssessedTax` is ASC 606 revenue. A property trust books rental
income under ASC 842 and an insurer books premiums under ASC 944, so that
tag holds only a sliver of their total while `Revenues` holds all of it. The
chain listed the ASC 606 tag first and `_merge_by_priority` takes the first
tag that carries data.

- **Revenue now resolves to the LARGEST candidate** (`_merge_by_max`), because
  every alternative revenue concept is a subset of total revenue. Reordering
  the chain alone would have been luck, not a rule: it only helps when the
  fuller tag happens to sit earlier.
- **This applies to revenue and nothing else.** `SUBSET_MAX = {"revenue"}`.
  There is no subset argument for costs or income lines, and taking the
  largest there would silently prefer the broadest expense definition on
  offer. Do not add items to that set without one.
- **The 350-380 day period filter still applies first**, so "largest" cannot
  reach for a multi-year cumulative figure. `test_concepts.py` asserts it.
- **The chain gained REIT and insurer tags**: RealEstateRevenueNet,
  OperatingLeaseLeaseIncome, RevenuesNetOfInterestExpense.
- Single-tag filers are unaffected — Micron still resolves to $37.38B.

This class of bug is invisible on synthetic data and invisible on any single
company you happen to check. It took running the real index and plotting the
range of every metric to find it, which is what `validate_real_data.py` is
for.

## ROE and ROIC are undefined on a non-positive capital base

The real S&P 500 run showed McDonald's at -478% ROE on $8.6B of earnings,
Mettler-Toledo at -3,677%, O'Reilly, HP and Masco similarly. None of it was
a parsing error: those companies carry *negative book equity* after years of
buybacks, and net income over a negative denominator is a large negative
number that reads as catastrophe.

- **`_return_on(income, capital)` returns NaN when capital <= 0**, in
  scorecard.py and screener.py. It is the rule `valuation._d` already applies
  to a P/E on negative earnings: a ratio on a non-positive denominator is
  undefined, not extreme.
- **This matters beyond display.** The scorecard tests ROE >= 12%, so a
  profitable company with negative equity was being marked as *failing* a
  profitability test. Missing now counts as n/a and is excluded from the
  score, which is the existing rule for absent data.
- **Only half of that fix originally landed, and the other half took a
  year to notice.** `_return_on` returned NaN correctly, and then `_grade`
  turned the NaN straight into `passed = False` one line later while
  `total` stayed hard-coded at `len(metrics)`. So the documented fix was
  not in force for any company with an absent line item — 330 of 497 on
  the real index. The damage was worst where an entire industry does not
  report a concept: a lender has no gross profit, no inventory and no
  current ratio, so Bank of America scored 1/12 (8%), Wells Fargo 1/12,
  JPMorgan 2/12 — a reading that says *nearly insolvent* about the largest
  banks in the country. Financials converted 20 of 76 and Real Estate 4 of
  30, which looked like a finding about those sectors and was entirely an
  artifact. `_grade` now sets `applicable=False` on an absent input, and
  the score divides by the applicable count.
- **Fixing it alone replaces one wrong answer with another.** The score
  divides by the applicable count, so a bank with three applicable checks
  and two passes scores 67% and clears the 60% screen on no evidence at
  all — after the fix, Financials went from 20 of 76 to 67 of 76, which is
  not a better answer, just a differently wrong one. `ScreenConfig
  .min_applicable` (default 8) is the floor: below it a company is not
  judged, which is the honest outcome until the scorecard grows a metric
  set built for lenders — capital ratios, net interest margin, efficiency
  ratio, non-performing loans — rather than one built for manufacturers.
  `compute_scorecard` also returns `confidence` (high >= 10 applicable,
  medium >= 6, low below), because 5/5 and 12/12 are both 100% and nothing
  downstream can otherwise tell them apart.
- **A genuine miss must still FAIL.** `test_scorecard_na.py` asserts both
  directions, because the obvious over-correction — treating anything
  unflattering as not-applicable — would make every company look healthy
  and is a far worse failure than the one being fixed.
- **A small but positive equity base is left alone.** Colgate's $54M equity
  gives a real 3,948% ROE. It is genuine, and `portfolio_builder.METRIC_BOUNDS`
  already excludes readings like it from weighted averages. Clipping at
  source as well would be a second, inconsistent rule.
