"""CLI: python -m webc <url> [--text] [--budget N] [--find Q]"""
import argparse, json, sys
from .compiler import compile_url
from .runtime import Session


def main(argv=None):
    p = argparse.ArgumentParser(prog="webc", description="compile a web page for AI agents")
    p.add_argument("url")
    p.add_argument("--budget", type=int, default=12000, help="max content chars")
    p.add_argument("--text", action="store_true", help="markdown instead of JSON")
    p.add_argument("--find", help="search inside the compiled page")
    p.add_argument("--selectors", action="store_true", help="keep CSS selectors for browser execution")
    p.add_argument("--quiet", action="store_true", help="drop diagnostics/stats")
    a = p.parse_args(argv)

    if a.find:
        s = Session(max_chars=a.budget)
        s.open(a.url)
        print(json.dumps(s.find(a.find), indent=2, ensure_ascii=False))
        return 0

    page = compile_url(a.url, max_chars=a.budget, selectors=a.selectors)
    if a.text:
        print(page.as_text())
        return 0
    d = page.to_dict()
    if a.quiet:
        d.pop("diagnostics", None); d.pop("stats", None)
    print(json.dumps(d, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
