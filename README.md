# The Book Ledger — book data

Public, offline ISBN lookup data for [The Book Ledger](https://github.com/home-library-app), a private catalog app for book collectors.

Once a month an automatic job downloads the public [Open Library data dumps](https://openlibrary.org/developers/dumps), keeps the details the app needs for each ISBN (title, authors, publisher, year, pages, subjects), and publishes a compact lookup file on this repository's Releases page. The app downloads that file so that every lookup happens on the user's own computer.

**Data source and credit:** book records come from [Open Library](https://openlibrary.org), a project of the Internet Archive. Open Library's catalog records came from libraries that placed them in the public domain.
