# JMeter catalog API tests

This plan sends only GET requests to the product API. It checks HTTP 200,
pagination, active products, laptop search, a matching active variant priced at
most VND 15,000,000, and the requested product detail slug.

Run against a local test server with the project's configured database. Do not
point it at a production service without agreeing on a load window.

JMeter 5.6.3 and Java 11 were used for the initial run. Use CLI mode for load;
the GUI can open `catalog.jmx` for inspecting or changing the plan.

From the repository application directory, in PowerShell:

```powershell
$taskJmeter = 'F:\nam 4\ki 2 nam 4\SQA\apache-jmeter-5.6.3\apache-jmeter-5.6.3\bin\jmeter.bat'
$taskSlug = '<existing-active-product-slug>'
$taskOutput = '.runtime/jmeter/<unique-run-directory>'
New-Item -ItemType Directory -Path $taskOutput -Force | Out-Null
& $taskJmeter -n -t tests/jmeter/catalog.jmx -Jhost=127.0.0.1 -Jport=8001 `
  -Jthreads=20 -Jramp=30 -Jduration=180 -Jrate=90 -Jloops=-1 "-Jslug=$taskSlug" `
  -l "$taskOutput/normal.jtl" -j "$taskOutput/normal.log" `
  -e -o "$taskOutput/normal-report"
```

Start Django separately, for example:

```powershell
cd be
..\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8001 --noreload
```

Parameters: `host`, `port`, `threads`, `ramp` (seconds), `duration` (seconds),
`rate` (total requests/minute across all threads), `loops` (per user), `slug`.
Use a positive `rate`. A high rate does not bypass the API throttle.

## Evaluation

The initial, proposed normal-load targets are p95 <= 1,000 ms and error rate
< 1%. These are project test targets, not a production SLA. An anonymous IP is
limited to 120 requests/minute, so the normal run uses 90 requests/minute total.
20 virtual users with this pacing does not establish maximum server capacity.

For a bounded burst, use a new output directory and set `threads=20`, `ramp=1`,
`duration=30`, `rate=60000`, `loops=5` (at most 400 requests). A shared IP should
receive HTTP 429 after exhausting its quota. These responses deliberately fail
the normal HTTP-200 assertion and must be reported separately from unexpected
HTTP 5xx, connection failures, timeouts, and data assertion failures. Do not
present a burst's aggregate error rate as normal-load performance.

The plan does not exercise browser rendering, login, checkout, payment callbacks,
chatbot/Gemini, or database transaction races. Run those as separate scenarios.
The initial measurements used Django's development server and local MySQL;
they cannot be extrapolated to a deployed server.

Raw JTL files, JMeter logs, and HTML dashboards belong in the ignored `.runtime/`
directory. Keep durable findings in a dated report under `docs/`.
