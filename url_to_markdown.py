"""
Convert the content behind a URL to Markdown using MarkItDown.

Usable as a module or as a command-line script:
    python url_to_markdown.py <url> <output_path>
"""

import argparse
import sys
from pathlib import Path

from markitdown import MarkItDown


def convert_url_to_markdown(url: str, output_path: str) -> bool:
    """
    Convert content from a URL to Markdown and save it to a file.

    Args:
        url (str): The URL to convert (web page, PDF, YouTube video, etc.).
        output_path (str): Path where the Markdown file will be written.

    Returns:
        bool: True if the conversion succeeded, False otherwise.
    """
    try:
        md = MarkItDown()

        print(f"Converting: {url}")
        result = md.convert(url)

        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(result.text_content, encoding="utf-8")

        if result.title:
            print(f"Title: {result.title}")
        print(f"Saved to: {output_file.absolute()} ({len(result.text_content)} chars)")

        return True

    except Exception as e:
        print(f"Conversion failed: {e}", file=sys.stderr)
        return False


def main() -> None:
    """Run the converter from the command line."""
    parser = argparse.ArgumentParser(
        description="Convert the content behind a URL to Markdown",
        epilog='Example: python url_to_markdown.py "https://www.python.org" output.md',
    )
    parser.add_argument("url", help="URL of the content to convert")
    parser.add_argument("output_path", help="Path of the Markdown file to write")
    args = parser.parse_args()

    if not args.url.startswith(("http://", "https://")):
        sys.exit(f"Error: URL must start with 'http://' or 'https://' (got: {args.url})")

    sys.exit(0 if convert_url_to_markdown(args.url, args.output_path) else 1)


if __name__ == "__main__":
    main()
