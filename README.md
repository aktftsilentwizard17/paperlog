# paperlog

A small, quiet front end for reading research papers. No feed, no infinite scroll: three papers per field per day, a list of must-reads per field, and a few hand-ordered reading paths.

**Live site: https://aktftsilentwizard17.github.io/paperlog/**

Built because opening arXiv and seeing everything at once makes it easy to close the tab.

## What it shows

- **today** – three papers per field you pick. For ML, NLP and vision these are ranked by Hugging Face Daily Papers upvotes. Other fields have no reliable trending signal, so they show the newest arXiv submissions and are labelled as unranked.
- **must-reads** – the most-cited papers at the main venues of each field (all-time, or the last 12 months).
- **start here** – short, hand-ordered reading paths with a level tag and a one-line reason for each paper.
- **saved** – whatever you bookmarked. Read/saved state is kept in your browser's local storage. There are no accounts.

Ten fields: OS, distributed systems and databases, architecture and hardware, ML, LLMs and NLP, vision, security, networking, algorithms and theory, languages and compilers.

## How it works

```
GitHub Actions (daily cron)
  └─ scripts/build_data.py     arXiv + OpenAlex + Hugging Face  ->  site/data/papers.json
  └─ upload site/ -> GitHub Pages
```

The page is static. The data is fetched once a day by the workflow, so the browser never calls the APIs, no keys are involved, and rate limits are not an issue. Python standard library only.

| Source | Used for |
| --- | --- |
| Hugging Face Daily Papers | upvote-ranked trending (AI) |
| arXiv API | newest papers per category, categories for trending items |
| OpenAlex | citation counts and venues for must-reads and reading paths |

Reading paths live in [config/paths.json](config/paths.json) and fields in [config/fields.json](config/fields.json). Edit them and the next build picks them up.

## Run it locally

```
python scripts/build_data.py        # writes site/data/papers.json (about a minute, arXiv asks for 3 s between calls)
python -m http.server --directory site 8000
```

Then open http://localhost:8000. The page needs to be served over http, opening `index.html` directly will not load the data.

## Limits

- Citation counts measure influence, not quality, and favor older papers. Must-reads is a reading order, not a verdict.
- OpenAlex coverage of some venues is thin or missing (ECCV is absent; recent programming-languages venues return nothing for the last 12 months). Empty lists are shown as empty.
- "Trending" only exists where Hugging Face has data, so it is AI-heavy.
- Summaries are the first sentences of each abstract, not generated text.

## Credits

Designed and built by **Arnav K**.
