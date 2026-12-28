"""Optional headless Chromium control. Exercise the same adapter as Node offline."""

from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import encode_requests, verify
from verify_experiments import verify_experiments
from verify_observations import verify_series
from verify_sweeps import command, verify_examples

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
            page.evaluate(
                """async ([adapter, module]) => {
                    const {openRunner} = await import(adapter);
                    const bytes = Uint8Array.from(atob(module), c => c.charCodeAt(0));
                    globalThis.runner = await openRunner(bytes);
                }""",
                [
                    "data:text/javascript;base64," + encoded("tools/experiment.mjs"),
                    encoded(".work/runner.wasm"),
                ],
            )

            def experiment(request):
                return page.evaluate("r => runner.call(r)", request).encode("utf-8")

            def observed(request):
                # These short controls retain at most five samples per request.
                return page.evaluate(
                    """r => {
                        const samples = [];
                        const reply = runner.call(r, line => samples.push(line));
                        return [samples, reply];
                    }""",
                    request,
                )

            try:
                verify_experiments(experiment, run)
                verify_examples(command, target=experiment)
                with TemporaryDirectory(dir=".work") as work:
                    verify_series(command, Path(work), browser=observed)
            finally:
                page.evaluate("runner.close()")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
