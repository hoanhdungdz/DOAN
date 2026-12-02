# JMeter scenarios from the supplied video transcript

This suite adapts the transcript's 100/1,000 homepage requests, 1,000 login
requests and 1,000 order requests to TechRetail's actual API. These are bounded
single-burst stress scenarios, separate from the existing 100-user, ten-minute
authenticated soak plan. They do not find an exact maximum capacity.

| Plan | Method and local target | Expected result |
|---|---|---|
| `video-homepage.jmx` | GET `http://127.0.0.1:5173/` | HTTP 200 and SPA root HTML |
| `video-login.jmx` | POST `http://127.0.0.1:8002/api/v1/auth/login/` | HTTP 200, matching customer email, rotated CSRF token |
| `video-order.jmx` | POST `http://127.0.0.1:8002/api/v1/orders/` | HTTP 201, matching customer, two items, correct total, PENDING/UNPAID |

Every thread sends one request. Defaults are 1,000 threads, ramp-up 0 seconds,
connect timeout 5 seconds, response timeout 90 seconds. A Synchronizing Timer
releases prepared threads together (30-second barrier timeout). Measure request
start spread rather than claiming that native threads start at an identical
instant. Login and order use different accounts and per-thread cookie jars.

TechRetail uses session authentication and CSRF, rather than the video's bearer
token example. Online orders use COD; the video's CASH body is not valid for
TechRetail's online checkout. A unique Idempotency-Key is supplied per customer.
Order sessions and two-item carts are fixture preconditions; session creation
and cart preparation are not included in order latency. The login burst itself
does perform the real password authentication and uses the unchanged hasher.

## Disposable MySQL fixture

`video_fixture.py` creates all model tables under a random `jl<hex>_` prefix in
the existing configured MySQL database, because the local app account cannot
create a separate database. It copies only catalog/store/inventory data, seeds
nonprivileged synthetic users, carts and sessions, and sets sufficient stock in
the **copied** balances. Real users, orders and payments are not copied.

The test server remaps model metadata to those tables before importing URL/view
querysets. An SQL wrapper rejects references to original application table names.
Constraint/index names are namespaced; cached ORM column aliases are cleared.
These changes exist only in the test process, not in application code/settings.
The private CSV and table manifest are stored in ignored `.runtime/` files.

Snapshot hashes/counts of the 49 original models before setup and after cleanup
verify that original data remains unchanged. Cleanup validates the exact prefix
and manifest table list, drops only those disposable tables, and removes CSV
credentials. Always stop the isolated server before dropping its tables.

The current DRF anonymous auth throttle uses `X-Forwarded-For` with
`NUM_PROXIES=None`. Local test requests use one simulated identity in 198.18.x.x
per thread, so login is not artificially limited to 10 requests/minute for one
IP. This is not a distributed network test and does not disable throttling.
Do not send these headers to a public service to evade controls.

## Run from the application root (PowerShell)

Use a new run directory for every run. Have local MySQL running first.

```powershell
.\.venv\Scripts\python.exe tests/jmeter/generate_video_plans.py
.\.venv\Scripts\python.exe tests/jmeter/video_fixture.py setup `
  --run-dir .runtime/jmeter/<run> --users 1000

# Separate terminal: isolated API, never the normal production/dev API.
.\.venv\Scripts\python.exe tests/jmeter/video_fixture.py serve `
  --run-dir .runtime/jmeter/<run> --port 8002

# Separate terminal, from fe/: start Vite with the isolated API proxy.
$env:API_PROXY_TARGET = 'http://127.0.0.1:8002'
node ../node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort
```

From the application root, run scenarios separately:

```powershell
$taskJmeter = 'F:\nam 4\ki 2 nam 4\SQA\apache-jmeter-5.6.3\apache-jmeter-5.6.3\bin\jmeter.bat'
& $taskJmeter -n -t tests/jmeter/video-homepage.jmx -Jthreads=100 -Jramp=0 `
  -l .runtime/jmeter/<run>/homepage-100.jtl -j .runtime/jmeter/<run>/homepage-100.log `
  -e -o .runtime/jmeter/<run>/homepage-100-report

& $taskJmeter -n -t tests/jmeter/video-homepage.jmx -Jthreads=1000 -Jramp=0 `
  -l .runtime/jmeter/<run>/homepage-1000.jtl -j .runtime/jmeter/<run>/homepage-1000.log `
  -e -o .runtime/jmeter/<run>/homepage-1000-report

& $taskJmeter -n -t tests/jmeter/video-login.jmx -Jthreads=1000 -Jramp=0 `
  '-Jusers=.runtime/jmeter/<run>/users.csv' `
  '-Jsample_variables=user_no,order_id,business_code' `
  -l .runtime/jmeter/<run>/login-1000.jtl -j .runtime/jmeter/<run>/login-1000.log `
  -e -o .runtime/jmeter/<run>/login-1000-report

& $taskJmeter -n -t tests/jmeter/video-order.jmx -Jthreads=1000 -Jramp=0 -Jtag=video `
  '-Jusers=.runtime/jmeter/<run>/users.csv' `
  '-Jsample_variables=user_no,order_id,business_code' `
  -l .runtime/jmeter/<run>/order-1000.jtl -j .runtime/jmeter/<run>/order-1000.log `
  -e -o .runtime/jmeter/<run>/order-1000-report
```

For a smoke check use `threads=5`, a separate output name and `tag=smoke` for
orders, so the verification excludes smoke orders. A fresh fixture is needed
for independent main reruns; reusing keys/sessions changes test conditions.

Before cleanup:

```powershell
.\.venv\Scripts\python.exe tests/jmeter/video_fixture.py verify --run-dir .runtime/jmeter/<run>
.\.venv\Scripts\python.exe tests/jmeter/analyze_video_results.py --run-dir .runtime/jmeter/<run>
# Stop the isolated API and frontend processes, then:
.\.venv\Scripts\python.exe tests/jmeter/video_fixture.py cleanup --run-dir .runtime/jmeter/<run>
```

For resource evidence, `resource_watch.py --run-dir .runtime/jmeter/<run>` samples
whole-machine CPU and available RAM each second. Creating `monitor.stop` in the
run directory ends that monitor. It also ends automatically after 20 minutes.

## Viewing the results like the video

Each plan includes **Summary Report**, **View Results Tree** and **Graph Results**
listeners, disabled for load execution. Open the JMX in JMeter, enable the
listener you want, and use its filename/Browse control to load the matching JTL
offline. Do not rerun a 1,000-thread test merely to display the results.

CSV JTL retains status, timing and assertion failures, not complete HTML/JSON
response bodies. Sample HTML and order JSON were saved separately for the
initial run. HTML dashboards include statistics, percentiles, response-time
graphs, throughput and error breakdowns. `summary-report.csv` supplies Samples,
Average, Min, Max, population Std. Dev., Error %, Throughput, received/sent KB/s
and Avg. Bytes. Throughput includes failed requests; report successful rates
separately. TCP connection refusal has no HTTP 400 status. Standard deviation
is not max minus min; that difference is the range.

Homepage GET measures the SPA HTML document only. It does not authenticate a
customer or render JavaScript/images. Burst results from Vite and Django's
development server on one machine are not a production capacity measurement.
