"""
Crawl a documentation site and convert every page to Markdown.

Usage:
    python main.py <start_url> [options]
    python main.py <start_url> --skip-crawl -f urls.txt
"""

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import crawl_documentation as crawler
from crawl_documentation import crawl_documentation
from url_to_markdown import convert_url_to_markdown

DEFAULT_OUTPUT_DIR = "markdown_output"


def sanitize_filename(url: str) -> str:
    """
    Turn a URL into a filename that is safe on every operating system.

    Args:
        url (str): The URL to convert.

    Returns:
        str: A sanitized ``.md`` filename.

    Example:
        "https://example.com/docs/getting-started" -> "docs_getting-started.md"
    """
    parsed = urlparse(url)

    path = parsed.path.strip("/").replace("/", "_")
    path = re.sub(r"[^\w\-_\.]", "_", path)
    path = re.sub(r"_+", "_", path)

    # Landing pages have an empty path, so fall back to the domain
    if not path:
        path = parsed.netloc.replace(".", "_")

    return f"{path}.md"


def process_documentation(
    start_url: str,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    urls_file: str = crawler.DEFAULT_URLS_FILE,
    skip_crawl: bool = False,
    max_pages: int = crawler.DEFAULT_MAX_PAGES,
    model: str = crawler.DEFAULT_MODEL,
    reasoning_effort: str = crawler.DEFAULT_REASONING_EFFORT,
    delay: float = crawler.DEFAULT_DELAY,
) -> None:
    """
    Crawl a documentation site and write one Markdown file per page.

    Args:
        start_url (str): URL the crawl starts from.
        output_dir (str): Directory where the Markdown files are written.
        urls_file (str): File the crawled URLs are written to and read back from.
        skip_crawl (bool): Reuse an existing urls_file instead of crawling again.
        max_pages (int): Maximum number of pages to crawl.
        model (str): OpenAI model used to find navigation links.
        reasoning_effort (str): Reasoning effort of the model.
        delay (float): Seconds to wait between page requests.
    """
    print(f"Base URL:  {start_url}")
    print(f"Output:    {output_dir}")
    print(f"URLs file: {urls_file}\n")

    urls_path = Path(urls_file)

    if skip_crawl:
        print(f"Skipping crawl, reusing {urls_path}")
    else:
        print("Step 1/2: crawling the documentation")
        crawl_documentation(
            start_url=start_url,
            max_pages=max_pages,
            model=model,
            reasoning_effort=reasoning_effort,
            delay=delay,
            urls_file=urls_file,
        )

    if not urls_path.exists():
        print(f"Error: URLs file not found: {urls_path.absolute()}")
        return

    urls_to_convert = [line.strip() for line in urls_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not urls_to_convert:
        print(f"Error: no URLs in {urls_path.absolute()}")
        return

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    print(f"\nStep 2/2: converting {len(urls_to_convert)} pages to Markdown")

    succeeded = 0
    failed = 0

    for index, url in enumerate(urls_to_convert, 1):
        print(f"\n[{index}/{len(urls_to_convert)}] {url}")

        filename = sanitize_filename(url)
        if convert_url_to_markdown(url, str(output_path / filename)):
            succeeded += 1
        else:
            failed += 1

    print(f"\nDone: {succeeded} pages converted, {failed} failed")
    print(f"Files written to: {output_path.absolute()}")


def build_parser() -> argparse.ArgumentParser:
    """
    Build the command-line parser.

    Returns:
        argparse.ArgumentParser: The configured parser.
    """
    parser = argparse.ArgumentParser(
        description="Crawl a documentation site and convert every page to Markdown",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python main.py "https://www.gradio.app/main/guides/quickstart"
  python main.py "https://docs.python.org/3/tutorial/" -o python_docs -n 50
  python main.py "https://example.com/docs" --skip-crawl -f urls.txt
""",
    )
    parser.add_argument("start_url", help="URL to start crawling from")
    parser.add_argument(
        "-o", "--output",
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for the Markdown files (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "-f", "--file",
        default=crawler.DEFAULT_URLS_FILE,
        help=f"File the crawled URLs are written to and read back from (default: {crawler.DEFAULT_URLS_FILE})",
    )
    parser.add_argument(
        "--skip-crawl",
        action="store_true",
        help="Reuse the URLs already in --file instead of crawling again",
    )
    parser.add_argument(
        "-m", "--model",
        default=crawler.DEFAULT_MODEL,
        help=f"OpenAI model used to find navigation links (default: {crawler.DEFAULT_MODEL})",
    )
    parser.add_argument(
        "-r", "--reasoning-effort",
        default=crawler.DEFAULT_REASONING_EFFORT,
        choices=["low", "medium", "high"],
        help=f"Reasoning effort of the model (default: {crawler.DEFAULT_REASONING_EFFORT})",
    )
    parser.add_argument(
        "-n", "--max-pages",
        type=int,
        default=crawler.DEFAULT_MAX_PAGES,
        help=f"Maximum number of pages to crawl (default: {crawler.DEFAULT_MAX_PAGES})",
    )
    parser.add_argument(
        "-d", "--delay",
        type=float,
        default=crawler.DEFAULT_DELAY,
        help=f"Seconds to wait between page requests (default: {crawler.DEFAULT_DELAY})",
    )
    return parser


def main() -> None:
    """Run the full pipeline from the command line."""
    args = build_parser().parse_args()

    if not args.start_url.startswith(("http://", "https://")):
        sys.exit(f"Error: URL must start with 'http://' or 'https://' (got: {args.start_url})")

    try:
        process_documentation(
            start_url=args.start_url,
            output_dir=args.output,
            urls_file=args.file,
            skip_crawl=args.skip_crawl,
            max_pages=args.max_pages,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            delay=args.delay,
        )
    except ValueError as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        sys.exit("\nInterrupted by user.")


if __name__ == "__main__":
    main()
