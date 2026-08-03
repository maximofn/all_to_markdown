# All to Markdown

Crawl a documentation site and convert every page to Markdown. An LLM follows the
"next page" links so you don't have to enumerate URLs by hand, and
[MarkItDown](https://github.com/microsoft/markitdown) does the conversion.

- `crawl_documentation.py` — walks the docs from a start URL and writes the list of pages it finds.
- `url_to_markdown.py` — converts a single URL (web page, PDF, YouTube video, Office doc...) to Markdown.
- `main.py` — runs both: crawl, then convert.

## Install

```bash
uv sync
echo "OPENAI_API_KEY=your_key_here" > .env
```

## Usage

Full pipeline:

```bash
python main.py "https://www.gradio.app/main/guides/quickstart"
python main.py "https://docs.python.org/3/tutorial/" -o python_docs -n 50
```

Crawl only, so you can prune the URL list before converting:

```bash
python crawl_documentation.py "https://docs.example.com/intro" -o urls.txt
python main.py "https://docs.example.com/intro" --skip-crawl -f urls.txt
```

Single URL:

```bash
python url_to_markdown.py "https://www.python.org" output.md
```

## Options

Shared by `main.py` and `crawl_documentation.py`:

| Flag | Description | Default |
|------|-------------|---------|
| `-m`, `--model` | OpenAI model used to find navigation links | `gpt-5.1` |
| `-r`, `--reasoning-effort` | `low`, `medium` or `high` | `high` |
| `-n`, `--max-pages` | Page limit for the crawl | `500` |
| `-d`, `--delay` | Seconds between requests | `2` |

`main.py` adds `-o/--output` (Markdown directory), `-f/--file` (URL list) and
`--skip-crawl`. Run either script with `--help` for the full list.

## As a library

```python
from crawl_documentation import crawl_documentation
from url_to_markdown import convert_url_to_markdown

urls = crawl_documentation("https://docs.example.com/intro", max_pages=100)
convert_url_to_markdown("https://www.python.org", "output.md")
```

## Notes

- The crawler stops when a page has no next link, a download fails, it revisits a
  URL, or it hits `--max-pages`.
- Some formats need extra MarkItDown dependencies, e.g. `youtube-transcript-api`
  for video transcripts.

## License

MIT
