# Notes for Claude

- Public data repo for The Book Ledger (the app's code is private in home-library-app/home-library-app). Owner is business-focused, not a programmer: plain language, click-by-click steps.
- `scripts/build_index.py` streams Open Library dumps (authors, editions, then works to fill missing authors/subjects) into a SQLite ISBN index; `.github/workflows/build-data.yml` runs it monthly/on demand and publishes zstd-compressed files as a prerelease (`data-YYYY-MM-runN`). Files >2 GB are split into 1.9 GB parts (GitHub's per-file limit).
- The cloud workspace cannot reach openlibrary.org; test the script locally with synthetic dump lines, verify the real run with `gh run view` / the job summary.
- Credit Open Library as the data source; keep the data public-domain only (no Google Books data here).
