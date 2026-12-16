Ingest file can be used stand-alone or in the context of [OpenAleph](https://openaleph.org)

!!! info
    This guide assumes a proper [setup](./setup.md)

Depending on [setup](./setup.md), the commands have to be run with or without the docker container. When using docker, make sure to mount the volumes needed and attach to a running postgres container if needed.

**docker**

    docker run -it ghcr.io/openaleph/ingest-file ingestors ...

**locally**

    ingestors ...

## Directory or File Ingestion

Store files in archive and dispatch tasks. This accepts as well a single file as path argument.

```bash
ingestors ingest -d my_dataset ./path/to/files
```

### Resuming an ingest

With the [lakehouse](https://openaleph.org/docs/lib/ftm-lakehouse) storage backend (`OPENALEPH_LAKEHOUSE=1`), `--resume` skips the files a previous run already crawled. They are looked up in the dataset's documents crawl export (`exports/documents.crawl.csv`) by their path below the crawl root, so run it against the same (relative) root as before.

```bash
ingestors ingest -d my_dataset --resume ./path/to/files
```

### Extracted text in the lakehouse

With the lakehouse backend the extracted text of a file is stored next to its blob as `ingest.txt`: `bodyText` and `indexText` of the file's entity, not for tables. For paged documents (pdf and everything converted to pdf) it holds all pages, joined by a form feed, and `ingest.pages` indexes them, so a single page can be read without the rest:

```python
from ftm_lakehouse import get_archive

archive = get_archive("my_dataset")
archive.get_txt(content_hash, origin="ingest")
archive.get_page(content_hash, 17, origin="ingest")
```

### Ingesting crawled lakehouse documents

Requires the global `OPENALEPH_LAKEHOUSE=1`

When a crawler (e.g. [memorious](https://darc.li/docs/memorious)) has written files and their (initial) document entities to the lakehouse, `ingest-lakehouse` queues them for ingest. Without `-d` it goes through every dataset of the lakehouse.

```bash
ingestors ingest-lakehouse -d my_dataset
ingestors ingest-lakehouse  # every dataset
```

It reads the documents crawl export of the dataset (`exports/documents.crawl.csv`) and its diff files, one job per csv. A dataset's first run queues the whole export, after that each new diff file. Once all documents of a csv are queued, the job tags it under the tag tenant `ingestors` of the dataset (`tags/ingestors/...`), and it is not read again. Only the `ADD` rows of a diff file are queued.

With `--from-entities` it reads no csv but queries the dataset's entities for the crawled documents ingest-file hasn't processed yet (no `processingStatus`).

```bash
ingestors ingest-lakehouse -d my_dataset --from-entities
```

### Start worker(s)

```bash
procrastinate worker -q ingest --concurrency 8
```

### One-shot ingestion

Instead of having long-running workers, run the worker in sync mode. It will stop after all tasks are processed:

```bash
procrastinate worker -q ingest --one-shot --concurrency 8
```

### debug mode

This will run the worker in-memory, so no additional worker command needed:

```bash
DEBUG=1 ingestors ingest -d my_dataset ./path/to/files
```

## Minimal docker example

Ingest `example.pdf` from the current directory. The task queue needs postgres (a sqlite file doesn't work as `OPENALEPH_DB_URI`), and the image expects it and redis at the hosts `postgres` and `redis`, so run both as containers of these names in a shared network:

```bash
docker network create ingest
docker run -d --network ingest --name postgres \
    -e POSTGRES_USER=aleph -e POSTGRES_PASSWORD=aleph -e POSTGRES_DB=aleph \
    postgres:17
docker run -d --network ingest --name redis redis:alpine
```

Once postgres is up, initialize the database:

```bash
docker run --rm --network ingest ghcr.io/openaleph/ingest-file openaleph-procrastinate init-db
```

Ingest the file:

```bash
docker run -it --rm --network ingest \
    -v "$PWD":/data \
    -e ARCHIVE_PATH=/data/archive \
    -e FTM_STORE_URI=sqlite:////data/followthemoney.store \
    -e DEBUG=1 \
    ghcr.io/openaleph/ingest-file \
    ingestors ingest -d my_dataset /data/example.pdf
```

The file is stored in `./archive`, and its entities are written to the sqlite database `./followthemoney.store` and printed to stdout.

## CLI Reference

[CLI reference](./reference/cli.md)
