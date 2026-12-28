"""Optional headless Chromium control. Exercise the same adapter as Node offline."""

from base64 import b64encode
from pathlib import Path

from verify import encode_requests, verify

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    raise SystemExit(
        "Set BROWSER_PYTHON to a Python environment with Playwright and Chromium."
    ) from None


def encoded(path):
    return b64encode(Path(path).read_bytes()).decode("ascii")


def main():
    adapter = "data:text/javascript;base64," + encoded("tools/module.mjs")
    module = encoded(".work/lab.wasm")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            print(f"Chromium {browser.version}")
            page = browser.new_page(offline=True)

            def run(*requests):
                text = page.evaluate(
                    """async ([adapter, module, requests]) => {
                        const {runBatch} = await import(adapter);
                        const bytes = Uint8Array.from(atob(module), c => c.charCodeAt(0));
                        const utf8 = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});
                        const lines = [];
                        await runBatch(bytes, requests, view => lines.push(utf8.decode(view)));
                        return lines.join("");
                    }""",
                    [adapter, module, encode_requests(requests)],
                )
                return text.encode("utf-8")

            verify(runner=run)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
