"""Compile media URLs from selected web search results into a provenance catalog."""
import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


MAX_HTML = 4 * 1024 * 1024
MEDIA = re.compile(r"\.(?:avif|gif|jpe?g|png|webp|mp4|webm)$", re.I)


def web_url(url):
    parsed = urlsplit(url)
    return parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None


class MediaLinks(HTMLParser):
    def __init__(self, base, pattern):
        super().__init__()
        self.base = base
        self.pattern = pattern
        self.links = {}

    def handle_starttag(self, tag, attrs):
        for attr, value in attrs:
            if not value or attr not in {"href", "src", "data-src"}:
                continue
            url = urljoin(self.base, value.strip()).split("#", 1)[0]
            if web_url(url) and MEDIA.search(urlsplit(url).path) and self.pattern.search(url):
                self.links[url] = None


def fetch(url):
    request = Request(url, headers={"User-Agent": "DumbLabs-ReferenceCollector/1.0"})
    with urlopen(request, timeout=10) as response:
        if response.headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
            raise ValueError("expected an HTML page")
        data = response.read(MAX_HTML + 1)
        if len(data) > MAX_HTML:
            raise ValueError("HTML exceeds the byte limit")
        charset = response.headers.get_content_charset() or "utf-8"
        return response.geturl(), data.decode(charset, "replace")


def compile_references(seeds, pattern, fetch_page):
    catalog, errors, pages = {}, [], {}
    for seed in seeds:
        url, query = seed["url"], seed["query"]
        if url not in pages:
            try:
                base, html = fetch_page(url)
                parser = MediaLinks(base, pattern)
                parser.feed(html)
                pages[url] = parser.links
            except (OSError, ValueError, LookupError) as error:
                errors.append({"url": url, "error": str(error)})
                pages[url] = ()
        for media in pages[url]:
            catalog.setdefault(media, {})[(url, query)] = None
    references = [
        {"url": media, "sources": [{"url": url, "query": query} for url, query in sources]}
        for media, sources in catalog.items()
    ]
    return {"seeds": seeds, "errors": errors, "references": references}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("seeds", type=Path, help="UTF-8 JSONL with url and query on each row")
    cli.add_argument("output", type=Path, help="New JSON catalog path")
    cli.add_argument("--match", required=True, help="Regex against complete media URLs")
    cli.add_argument("--snapshots", type=Path, help="Directory of saved HTML files named by seed rows")
    args = cli.parse_args()
    try:
        if args.output.exists():
            raise ValueError("output already exists")
        pattern = re.compile(args.match, re.I)
        with args.seeds.open(encoding="utf-8-sig") as stream:
            seeds = [json.loads(line) for line in stream if line.strip()]
        for seed in seeds:
            if not isinstance(seed["query"], str) or not isinstance(seed["url"], str) or not web_url(seed["url"]):
                raise ValueError("each seed requires a query and an HTTP(S) page URL")
        fetch_page = fetch
        if args.snapshots is not None:
            snapshots = {seed["url"]: Path(seed["snapshot"]) for seed in seeds}
            if any(path.name != str(path) or not path.name for path in snapshots.values()):
                raise ValueError("snapshot must be a filename inside the snapshots directory")

            def fetch_page(url):
                with (args.snapshots / snapshots[url]).open("rb") as stream:
                    data = stream.read(MAX_HTML + 1)
                if len(data) > MAX_HTML:
                    raise ValueError("HTML exceeds the byte limit")
                return url, data.decode("utf-8", "replace")

        report = compile_references(seeds, pattern, fetch_page)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError, KeyError, TypeError, re.error) as error:
        cli.error(str(error))
    print(f"{len(report['references'])} unique media links, {len(report['errors'])} failed pages")
    return int(not report["references"] or bool(report["errors"]))


if __name__ == "__main__":
    sys.exit(main())
