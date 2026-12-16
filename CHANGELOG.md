## 5.4.2-rc.2 (2026-12-16)

### Feat

- **lakehouse**: store extracted text and pages container alongside

### Fix

- **support/shell**: don't wait on a child the command left behind
- **ingestors/email**: run readpst without parallel jobs
- **ingestors/email**: retry ripmime without OLE decoding when it crashes

## 5.4.2-rc.1 (2026-12-14)

### Fix

- **ocr**: try to cap tesseract

## 5.4.2-rc.0 (2026-12-09)

### Feat

- **ci**: switch to commitizen, release workflow
- **cli,tasks**: add incremental ingest-lakehouse
- dedupe and cache children emissions better

### Fix

- **settings**: opt-in to pdf2email parsing
- **ci**: fix installer
- tweak address parsing
- **ingestors/email**: handle broken msglite props
- tweak archive call signature

## 5.4.1 (2026-11-27)

### Fix

- cleanup
- license identifier

## 5.4.1-rc2 (2026-11-26)

### Fix

- bubble up more tika and calamine errors

## 5.4.1-rc1 (2026-11-25)

### Fix

- **deps**: temporarily pin procrastinate<3.12

## 5.4.0 (2026-11-16)

## 5.4.0-rc5 (2026-11-05)

### Fix

- re-add requirements.txt

## 5.4.0-rc4 (2026-11-02)

### Feat

- **docs**: migrate to zensical
- make calamine and tika the defaults, drop python xls
- **cli**: incremental -> resume
- add http api

### Fix

- forward logs to standard anystore structlog
- **ingestors/email**: handle broken msglite props
- **tests**: export lakehouse properly
- **linter**: remove unused imports
- adapt ftm-lakehouse 0.10.0

### Refactor

- drop external unoserver, not worth it

## 5.4.0-rc3 (2026-10-03)

### Feat

- **cli/crawl**: use thread pool producer

## 5.4.0-rc2 (2026-10-02)

### Fix

- **support/convert**: free LibreOffice memory with jemalloc, spawn correctly

## 5.4.0-rc1 (2026-10-01)

### Feat

- **tika**: add setup for tika server
- **deps**: install anystore dev

### Fix

- **tests/e2e**: create minio bucket
- **manager**: emit split fragments to not supersede parent/ancestors
- **deps**: up ftmq for nomenklatura 4.17. fix
- **tests**: tighten assertion

## 5.3.3-rc3 (2026-09-25)

### Feat

- **cli**: add --incremental to ingest path

### Fix

- **support/tika**: adjust log levels

## 5.3.3-rc2 (2026-09-24)

### Feat

- **make**: publish documentation

## 5.3.3-rc1 (2026-09-09)

### Feat

- **unoserver**: add inline server (like py-tika pattern)
- **compose**: add haproxy loadbalancer for unoserver
- **tests/e2e**: add unoserver test
- **unoserver**: add build and config example
- **support/table**: emit csv text fragments as text chunks

### Fix

- **tests/e2e**: new minio image, proper exit status
- **manager**: always auction based on libmagic
- **ingestors/email**: bound ripmime depth to only direct children
- **support/email**: harden ical parsing

## 5.3.2 (2026-08-24)

## 5.3.2-rc5 (2026-08-24)

## 5.3.2-rc4 (2026-08-24)

## 5.3.2-rc3 (2026-08-22)

### Feat

- **tasks**: add tracer

### Fix

- **ci**: add redis service to compose depends
- **ci**: add redis service

## 5.3.2-rc2 (2026-08-21)

## 5.3.2-rc1 (2026-08-21)

### Feat

- **tasks**: move journal flush to openaleph-procrastinate
- **manager**: use transparent repositories from openaleph-procrastinate
- **tasks**: cache cache key
- **tasks**: flush journal after cap size
- **cli**: ingest entity from stream
- pass through origin
- **ci**: add postgres service
- **tests/e2e**: tweak scripts for both backends
- **support/pdf**: don't store converted pdf twice
- **repo/entities**: buffer journal writes
- simplify repos, test isolation
- **tests**: add ingest_path regression test
- initial wip lakehouse storage backend
- **deps**: add dev ftm-lakehouse

### Fix

- **tasks**: correctly decide defer to analyze
- **manager**: ensure default fragment for lakehouse store write
- **manager**: ensure default fragment for store write
- **tasks**: log debug
- pass through crawl origin via manager emit
- **ingestors**: import make_checksum from correct place
- **tests**: initialize repo per tmp dir
- **repo/entities**: log error on dataset delete via api
- default db urls (upstream openaleph-procrastinate)
- **threading**: initialize tesserocr in main thread
- **cli**: iterate from correct entity store
- **ocr**: make latest tesserocr not fail
- **tests**: reset procrastinate in-memory connector
- **contrib/deps**: add missing ripmime
- **docker**: switch to correct base

## 5.3.1 (2026-07-29)

## 5.3.1-rc7 (2026-07-16)

### Feat

- skip some schemata for analyze task

## 5.3.1-rc6 (2026-07-16)

### Feat

- use unoserver for libreoffice

### Refactor

- **tables**: use calamine directly instead of xberg

## 5.3.1-rc5 (2026-07-05)

## 5.3.1-rc4 (2026-06-29)

### Feat

- **support/table**: log remaining row fragment
- **support/table**: rework table cell performance
- **ingestors**: add kreuzberg opt-in for spreadsheets
- **manager**: bubble up ProcessingException to procrastinate

### Fix

- **ingestors/xlsx**: pass file handle to make openpyxl work locally

## 5.3.1-rc3 (2026-06-11)

### Fix

- **manager**: honor dehydration setting due to upstream fix
- **manager**: honor dehydration setting

## 5.3.1-rc2 (2026-06-11)

## 5.3.1-rc1 (2026-06-03)

### Fix

- **tests**: adjust to new behaviour
- **util**: Don't filter out numeric values on text fragments

## 5.3.0 (2026-05-21)

## 5.3.0-rc3 (2026-05-17)

## 5.3.0-rc2 (2026-05-16)

## 5.3.0-rc1 (2026-05-07)

## 5.2.1 (2026-04-08)

## 5.2.1-rc2 (2026-04-08)

## 5.2.1-rc1 (2026-04-07)

## 5.2.0 (2026-03-04)

## 5.2.0-rc7 (2026-03-02)

## 5.2.0-rc6 (2026-03-02)

## 5.2.0-rc5 (2026-02-26)

## 5.2.0-rc4 (2026-02-26)

### Fix

- **tags**: Ensure correct database uri

## 5.2.0-rc3 (2026-02-25)

## 5.2.0-rc2 (2026-02-24)

## 5.2.0-rc1 (2026-02-23)

### Fix

- Change mbox ingestor score to 10 (from 6). (#26)
- **support/email**: Correctly identify attachment mtype

## 5.1.0 (2025-12-19)

## 5.1.0-rc12 (2025-12-17)

## 5.1.0-rc11 (2025-12-16)

## 5.1.0-rc10 (2025-11-07)

## 5.1.0-rc9 (2025-11-05)

## 5.1.0-rc8 (2025-11-04)

## 5.1.0-rc7 (2025-10-30)

### Fix

- **support/html**: Get better metadata
- **manager**: Make sure to emit Folders
- **tests/manager**: Make sure we emit what we emitted
- **manager**: Properly iterate through emitted memory store
- **tasks**: Fix ingest_path emitted store as well
- **manager**: Fix emitted store
- **manager**: Make sure to instantiate a new MemoryStore for every cycle
- use openaleph-procrastinate@git fixed pool

### Perf

- **manager**: Use in-memory emitted entity store
- **manager**: Don't reiterate store at finish

## 5.1.0-rc6 (2025-10-20)

## 5.1.0-rc5 (2025-10-20)

## 5.1.0-rc4 (2025-10-20)

## 5.1.0-rc3 (2025-10-20)

## 5.1.0-rc2 (2025-10-20)

### Perf

- **tables**: Index distinct cell values
- Make 1000 rows chunks for tables

## 5.1.0-rc1 (2025-10-13)

## 5.0.2 (2025-09-17)

## 5.0.1 (2025-09-16)

## 5.0.0 (2025-09-01)

## 5.0.0-rc7 (2025-09-01)

### Feat

- Add tika fallback for text extraction

### Fix

- That was dumb

## 5.0.0-rc6 (2025-08-31)

## 3.24.0 (2025-07-19)

### Fix

- **vcard**: Fix vcard field values to strings

## 3.23.1 (2025-06-19)

## 3.23.0 (2025-06-18)

## 3.22.2 (2025-06-12)

## 3.22.1 (2025-05-21)

## 3.22.0 (2024-05-27)

## 3.22.0-rc1 (2024-05-23)

### Feat

- Introduce a setting to disable sending ProcessingExceptions to Sentry

## 3.21.0-rc1 (2024-02-01)

## 3.20.3 (2024-04-17)

## 3.20.2 (2024-03-01)

## 3.20.2-rc1 (2024-02-29)

## 3.20.1 (2024-02-21)

## 3.20.1-rc3 (2024-02-21)

## 3.20.1-rc2 (2024-02-21)

## 3.20.1-rc1 (2024-02-21)

## 3.20.0 (2024-01-22)

## 3.20.0-rc2 (2024-01-10)

## 3.20.0-rc1 (2023-11-22)

## 3.19.3 (2023-10-24)

### Fix

- linter issues

## 3.19.2 (2023-08-29)

## 3.18.4 (2023-05-04)

## 3.18.4-rc4 (2023-04-06)

## 3.18.4-rc3 (2023-04-05)

## 3.18.4-rc1 (2023-03-24)

## 3.18.3-rc1 (2023-02-04)

## 3.18.2 (2023-01-19)

## 3.18.2-rc1 (2023-01-19)

## 3.18.1-rc2 (2023-01-17)

## 3.18.0 (2023-01-09)

## 3.18.0-rc4 (2023-01-06)

## 3.18.0-rc3 (2023-01-02)

## 3.18.0-rc2 (2022-12-08)

## 3.18.0-rc1 (2022-11-30)

## 3.16.4 (2022-07-12)

## 3.16.3 (2022-06-07)

## 3.16.2 (2022-05-26)

## 3.16.1 (2021-11-30)

## 3.16.0 (2021-11-16)

## 3.15.2 (2021-10-07)

## 3.15.1 (2021-08-25)

## 3.15.0 (2021-08-20)

## 3.14.4 (2021-06-25)

## 3.14.3 (2021-05-28)

## 3.14.2 (2021-05-07)

## 3.14.1 (2021-05-07)

## 3.14.0 (2021-04-21)

## 3.13.2 (2021-04-01)

## 3.13.1 (2021-03-15)

## 3.13.0 (2021-03-03)

## 3.12.2 (2021-02-24)

## 3.12.1 (2021-02-10)

## 3.12.0 (2021-01-27)

## 3.11.2 (2021-01-12)

## 3.11.1 (2021-01-07)

## 3.11.0 (2021-01-06)

## 3.10.1 (2020-12-15)

## 3.10.0 (2020-10-19)

### Fix

- variable
- variable
- up csv newlines
- image ingestor
- assertion post pdflib 0.1.6
- tests: part 2
- test
- up some error handling.
- date issue
- explicit file name handling
- keyword space stripping.
- up HTML meta extraction
- up readme.

### Refactor

- OCR languages support
