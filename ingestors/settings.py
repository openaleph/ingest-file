from openaleph_procrastinate.settings import OpenAlephSettings
from pydantic_settings import SettingsConfigDict

OP_INGEST = "ingest"
TENANT = "ingestors"  # lakehouse tags prefix


class Settings(OpenAlephSettings):
    """
    `ingest-file` settings management using
    [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)

    Note:
        All settings can be set via environment variables, prepending
        `INGESTORS_` (except for those with another alias) via runtime or in a
        `.env` file.
    """

    model_config = SettingsConfigDict(
        env_prefix="ingestors_",
        env_file=".env",
        extra="ignore",  # other envs in .env file
    )

    convert_timeout: int = 300
    """Headless libreoffice document convert timeout in seconds"""

    soffice_bin: str = "/usr/bin/libreoffice"
    """Path to the LibreOffice/soffice binary"""

    xfa_dpi: int = 200
    """Resolution for XFA PDF forms before OCR"""

    ocr_timeout: int = 300
    """Tesseract recognition timeout per image in seconds, 0 for no limit"""

    ocr_max_pixels: int = 40_000_000
    """Images with more pixels are scaled down before OCR"""

    lakehouse_flush_size: int = 10_000
    """Size cap until when the journal should be flushed to parquet"""

    crawl_threads: int = 1
    """Crawl parallelization, worth raising if archive storage is over the network"""

    enrich_pdf: bool = False
    """Detect and enrich email print-to-PDF files with structured Email entities"""

    @property
    def tags_database_uri(self) -> str:
        """Resolve the tags database URI from fragments_uri, forcing psycopg3
        driver for PostgreSQL."""
        uri = self.fragments_uri
        if uri and uri.startswith("postgresql://"):
            uri = uri.replace("postgresql://", "postgresql+psycopg://", 1)
        return uri
