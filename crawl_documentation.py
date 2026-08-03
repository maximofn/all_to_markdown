"""
Crawl documentation pages by following "next page" navigation links with an LLM.

Usage:
    python crawl_documentation.py <start_url> [options]

Requirements:
    - OPENAI_API_KEY environment variable (a .env file is loaded automatically)
"""

import argparse
import os
import sys
import time
from typing import List, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

load_dotenv()

# Defaults, all overridable from the command line
DEFAULT_MODEL = "gpt-5.1"
DEFAULT_REASONING_EFFORT = "high"
DEFAULT_MAX_PAGES = 500
DEFAULT_DELAY = 2.0
DEFAULT_URLS_FILE = "documentation_urls.txt"

# How much HTML to send to the model (head + tail, where nav links usually live)
MAX_HTML_CHARS = 50000


def build_llm(model: str = DEFAULT_MODEL, reasoning_effort: str = DEFAULT_REASONING_EFFORT) -> ChatOpenAI:
    """
    Create the ChatOpenAI client used for link extraction.

    Args:
        model (str): OpenAI model name.
        reasoning_effort (str): Reasoning effort level ("low", "medium" or "high").

    Returns:
        ChatOpenAI: A configured client.

    Raises:
        ValueError: If OPENAI_API_KEY is not set.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not found. Set it in your environment or in a .env file.")

    # Temperature is not configurable on reasoning models, so it is left at its default
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        model_kwargs={"reasoning_effort": reasoning_effort},
    )


def download_html(url: str) -> Optional[str]:
    """
    Download HTML content from a given URL.

    Args:
        url (str): The URL to download HTML from.

    Returns:
        Optional[str]: The HTML content, or None if the download fails.
    """
    try:
        print(f"Downloading: {url}")
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        return response.text
    except requests.RequestException as e:
        print(f"Error downloading {url}: {e}")
        return None


def extract_next_link(html: str, current_url: str, llm: ChatOpenAI) -> Optional[str]:
    """
    Use an LLM to extract the next documentation page link from HTML content.

    Args:
        html (str): The HTML content to analyze.
        current_url (str): The current page URL (used to resolve relative links).
        llm (ChatOpenAI): The language model instance to use for extraction.

    Returns:
        Optional[str]: The absolute next page URL, or None if no next link is found.
    """
    # Truncate HTML if too long (keep first and last parts where nav links usually are)
    if len(html) > MAX_HTML_CHARS:
        half = MAX_HTML_CHARS // 2
        truncated_html = html[:half] + "\n\n[... middle content truncated ...]\n\n" + html[-half:]
    else:
        truncated_html = html

    system_prompt = SystemMessage(content="""You are an expert at analyzing documentation HTML to find navigation links.

TASK: Find the link to the NEXT page in a sequential documentation.

CRITICAL RULES:
1. Look for links that navigate FORWARD in the documentation (not backward/previous)
2. Common patterns: arrows (→), "Next", page titles that indicate progression
3. Return the href value EXACTLY as written in the HTML - copy it character-by-character
4. Do NOT interpret, modify, fix, or normalize the href
5. If no next link exists, return exactly: NO_NEXT_LINK

WHAT TO LOOK FOR:
- Navigation bars (top/bottom of page)
- Sidebar navigation
- Inline "next page" links
- Links with arrows pointing right (→)
- Links labeled "Next", "Continue", or showing the next topic name

OUTPUT FORMAT:
Return ONLY the href value, nothing else.

EXAMPLES:
<a href="/main/guides/the-interface-class">The Interface Class →</a>
→ Output: /main/guides/the-interface-class

<a href="../more-examples/">More Examples</a>
→ Output: ../more-examples/

<a href="https://example.com/docs/next">Next</a>
→ Output: https://example.com/docs/next

No next link present
→ Output: NO_NEXT_LINK""")

    user_prompt = HumanMessage(content=f"""Here is the HTML from the current documentation page:

{truncated_html}

What is the href of the NEXT page link? Return only the URL path or "NO_NEXT_LINK".""")

    print("Asking the model for the next link...")

    # Retry logic for rate limits
    max_retries = 3
    retry_delay = 3  # seconds

    for attempt in range(max_retries):
        try:
            response = llm.invoke([system_prompt, user_prompt])
            answer = response.content.strip()

            print(f"Model response: {answer}")

            if "NO_NEXT_LINK" in answer.upper():
                return None

            # Clean up the response (remove quotes, extra whitespace)
            answer = answer.strip('"').strip("'").strip()
            if not answer:
                return None

            # urljoin handles every URL flavour (absolute, relative, with .., etc.)
            absolute_url = urljoin(current_url, answer)
            normalized_url = _normalize_url(absolute_url)

            print(f"Next: {absolute_url}")
            if normalized_url != absolute_url:
                print(f"Normalized: {normalized_url}")

            return normalized_url

        except Exception as e:
            error_msg = str(e)

            if "rate_limit" in error_msg.lower() or "429" in error_msg:
                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)
                    print(f"Rate limit hit. Waiting {wait_time}s before retry {attempt + 2}/{max_retries}...")
                    time.sleep(wait_time)
                    continue
                print(f"Rate limit exceeded after {max_retries} retries")
                return None

            print(f"Error calling the model: {e}")
            return None

    return None


def _normalize_url(url: str) -> str:
    """
    Collapse duplicated consecutive path segments (e.g. /guides/guides/ -> /guides/).

    Args:
        url (str): The URL to normalize.

    Returns:
        str: The normalized URL.
    """
    parsed = urlparse(url)

    normalized_parts: List[str] = []
    for part in parsed.path.split("/"):
        if not normalized_parts or normalized_parts[-1] != part or part == "":
            normalized_parts.append(part)

    return urlunparse(parsed._replace(path="/".join(normalized_parts)))


def crawl_documentation(
    start_url: str,
    max_pages: int = DEFAULT_MAX_PAGES,
    model: str = DEFAULT_MODEL,
    reasoning_effort: str = DEFAULT_REASONING_EFFORT,
    delay: float = DEFAULT_DELAY,
    urls_file: Optional[str] = None,
) -> List[str]:
    """
    Crawl documentation pages starting from a base URL.

    Follows "next page" links with an LLM until the chain ends, a page fails to
    download, a loop is detected or max_pages is reached.

    Args:
        start_url (str): The starting URL of the documentation.
        max_pages (int): Maximum number of pages to crawl.
        model (str): OpenAI model name.
        reasoning_effort (str): Reasoning effort level ("low", "medium" or "high").
        delay (float): Seconds to wait between page requests.
        urls_file (Optional[str]): If given, the collected URLs are written there, one per line.

    Returns:
        List[str]: All documentation page URLs found, in crawl order.
    """
    print(f"Initializing {model} (reasoning effort: {reasoning_effort})...")
    llm = build_llm(model, reasoning_effort)

    visited_urls: List[str] = []
    current_url = start_url

    print(f"Starting crawl from: {start_url} (max {max_pages} pages)\n")

    while current_url and len(visited_urls) < max_pages:
        if current_url in visited_urls:
            print(f"Already visited {current_url}, stopping to avoid a loop")
            break

        visited_urls.append(current_url)
        print(f"\nPage {len(visited_urls)}: {current_url}")

        html = download_html(current_url)
        if not html:
            print("Failed to download HTML, stopping crawl")
            break

        next_url = extract_next_link(html, current_url, llm)
        if not next_url:
            print("No more pages found, crawl complete")
            break

        current_url = next_url
        # Be respectful to the server and stay under rate limits
        time.sleep(delay)

    if len(visited_urls) >= max_pages:
        print(f"\nReached the maximum page limit ({max_pages})")

    print(f"\nCrawl complete: {len(visited_urls)} pages found")

    if urls_file:
        with open(urls_file, "w", encoding="utf-8") as f:
            for url in visited_urls:
                f.write(f"{url}\n")
        print(f"URLs saved to: {urls_file}")

    return visited_urls


def build_parser() -> argparse.ArgumentParser:
    """
    Build the command-line parser, also reused by main.py.

    Returns:
        argparse.ArgumentParser: The configured parser.
    """
    parser = argparse.ArgumentParser(
        description="Crawl a documentation site by following its 'next page' links with an LLM",
        epilog='Example: python crawl_documentation.py "https://www.gradio.app/main/guides/quickstart" -o urls.txt',
    )
    parser.add_argument("start_url", help="URL to start crawling from")
    parser.add_argument(
        "-o", "--output",
        default=DEFAULT_URLS_FILE,
        help=f"File to write the crawled URLs to (default: {DEFAULT_URLS_FILE})",
    )
    parser.add_argument(
        "-m", "--model",
        default=DEFAULT_MODEL,
        help=f"OpenAI model used to find navigation links (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "-r", "--reasoning-effort",
        default=DEFAULT_REASONING_EFFORT,
        choices=["low", "medium", "high"],
        help=f"Reasoning effort of the model (default: {DEFAULT_REASONING_EFFORT})",
    )
    parser.add_argument(
        "-n", "--max-pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        help=f"Maximum number of pages to crawl (default: {DEFAULT_MAX_PAGES})",
    )
    parser.add_argument(
        "-d", "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help=f"Seconds to wait between page requests (default: {DEFAULT_DELAY})",
    )
    return parser


def main() -> None:
    """Run the crawler from the command line."""
    args = build_parser().parse_args()

    try:
        urls = crawl_documentation(
            start_url=args.start_url,
            max_pages=args.max_pages,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            delay=args.delay,
            urls_file=args.output,
        )
    except ValueError as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        sys.exit("\nInterrupted by user.")

    print("\nPages found:")
    for i, url in enumerate(urls, 1):
        print(f"{i:3d}. {url}")


if __name__ == "__main__":
    main()
