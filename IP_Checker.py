#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
whoer_ip_checker.py
===================

Browser automation that opens https://whoer.net in a Chromium browser,
reads the visitor's public IP address off the page and prints it to the
terminal.

Features
--------
* Playwright-driven Chromium automation.
* Light stealth tweaks so the bot is less likely to be flagged
  (masked navigator.webdriver, realistic user-agent, viewport, locale).
* CAPTCHA handling: when a CAPTCHA is detected the script tries to
  *bypass* it (cool-down reload, fresh session with a rotated fingerprint,
  full browser relaunch, plain-HTTP fallback). It never tries to *solve*
  the CAPTCHA.
* Colourful, timestamped logging of every single action, warning and
  error.

Requirements
------------
    pip install playwright
    playwright install chromium

Usage
-----
    python whoer_ip_checker.py            # visible browser window
    python whoer_ip_checker.py --headless # run without showing the window
"""

import ipaddress
import random
import re
import sys
import urllib.request
from datetime import datetime

# ---------------------------------------------------------------------------
#  Console setup (UTF-8 output + ANSI colors on Windows)
# ---------------------------------------------------------------------------
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if sys.platform == "win32":
    try:
        import ctypes

        _kernel32 = ctypes.windll.kernel32
        _kernel32.SetConsoleMode(_kernel32.GetStdHandle(-11), 7)
    except Exception:
        pass


class Color:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    GREY = "\033[90m"
    WHITE = "\033[97m"


class Logger:
    """Colourful logger - prints every action of the automation."""

    @staticmethod
    def _stamp() -> str:
        return datetime.now().strftime("%H:%M:%S")

    @staticmethod
    def _emit(symbol: str, color: str, message: str) -> None:
        print(f"{Color.GREY}[{Logger._stamp()}]{Color.RESET} "
              f"{color}{symbol} {message}{Color.RESET}")

    @classmethod
    def info(cls, message: str) -> None:
        cls._emit("i", Color.CYAN, message)

    @classmethod
    def action(cls, message: str) -> None:
        cls._emit(">", Color.MAGENTA, message)

    @classmethod
    def success(cls, message: str) -> None:
        cls._emit("+", Color.GREEN, message)

    @classmethod
    def warning(cls, message: str) -> None:
        cls._emit("!", Color.YELLOW, message)

    @classmethod
    def error(cls, message: str) -> None:
        cls._emit("X", Color.RED, message)

# ---------------------------------------------------------------------------
#  Automation constants
# ---------------------------------------------------------------------------
URL = "https://whoer.net/"
MAX_BYPASS_ATTEMPTS = 3
NAV_TIMEOUT_MS = 45_000
IP_REGEX = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
]

VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1536, "height": 864},
    {"width": 1366, "height": 768},
]

# Injected into every page to make the automated browser look less robotic.
STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
window.chrome = window.chrome || { runtime: {} };
"""

CAPTCHA_SELECTORS = [
    "iframe[src*='recaptcha']",
    "iframe[src*='hcaptcha']",
    "iframe[src*='captcha']",
    ".g-recaptcha",
    ".h-captcha",
    "#captcha",
    "[class*='captcha']",
    "[id*='captcha']",
]

CAPTCHA_KEYWORDS = [
    "captcha",
    "i'm not a robot",
    "are you a robot",
    "verify you are human",
    "please confirm you are human",
]

# JS helper: find the element labelled 'Your IP' and read the value next to it.
IP_FROM_ELEMENT_JS = r"""
() => {
    const ipRe = /\b(?:\d{1,3}\.){3}\d{1,3}\b/;
    const nodes = document.querySelectorAll(
        'div, span, p, h1, h2, h3, h4, td, li, strong, b');
    for (const n of nodes) {
        const t = (n.textContent || '').trim();
        if (t.length < 30 && /^(your|the)?\s*(public)?\s*ip(\s+address)?$/i.test(t)) {
            let box = n.closest('.info-block') || n.parentElement;
            for (let i = 0; i < 3 && box; i++) {
                const m = (box.textContent || '').match(ipRe);
                if (m) return m[0];
                box = box.parentElement;
            }
        }
    }
    return null;
}
"""

# ---------------------------------------------------------------------------
#  Helper functions
# ---------------------------------------------------------------------------
def banner() -> None:
    line = "=" * 62
    print(f"\n{Color.CYAN}{Color.BOLD}{line}{Color.RESET}")
    print(f"{Color.CYAN}{Color.BOLD}   WHOER.NET - PUBLIC IP FINDER "
          f"(browser automation){Color.RESET}")
    print(f"{Color.CYAN}{Color.BOLD}   colourful logs + CAPTCHA bypass "
          f"attempts{Color.RESET}")
    print(f"{Color.CYAN}{Color.BOLD}{line}{Color.RESET}\n")


def is_valid_ip(candidate: str) -> bool:
    """True if the string is a sane IPv4 address."""
    try:
        ipaddress.IPv4Address(candidate)
        return True
    except ValueError:
        return False


def captcha_detected(page):
    """Return a description of the CAPTCHA found on the page, else None."""
    for selector in CAPTCHA_SELECTORS:
        try:
            if page.locator(selector).count() > 0:
                return selector
        except Exception:
            pass
    try:
        body = page.inner_text("body").lower()
        for keyword in CAPTCHA_KEYWORDS:
            if keyword in body:
                return f"text marker '{keyword}'"
    except Exception:
        pass
    return None


def launch_stealth_browser(pw, headless: bool):
    Logger.action("Launching Chromium with anti-detection flags ...")
    return pw.chromium.launch(
        headless=headless,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-dev-shm-usage",
        ],
    )


def new_stealth_context(browser):
    """Create a fresh browser context with a rotated fingerprint."""
    ua = random.choice(USER_AGENTS)
    viewport = random.choice(VIEWPORTS)
    context = browser.new_context(
        user_agent=ua,
        viewport=viewport,
        locale="en-US",
        timezone_id="America/New_York",
    )
    context.add_init_script(STEALTH_JS)
    Logger.info(f"Session fingerprint -> UA '{ua[:42]}...' | "
                f"viewport {viewport['width']}x{viewport['height']}")
    return context


def load_whoer(page) -> None:
    Logger.action(f"Navigating to {URL}")
    page.goto(URL, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    Logger.info("Waiting for the page to fully render ...")
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:
        Logger.info("Network still busy - giving it a few extra seconds ...")
        page.wait_for_timeout(3_000)


def extract_ip(page):
    """Pull the public IPv4 address off the whoer.net page."""
    # 1) element-proximity: the value shown next to the 'Your IP' label
    try:
        ip = page.evaluate(IP_FROM_ELEMENT_JS)
        if ip and is_valid_ip(ip):
            Logger.info("IP located via the 'Your IP' info block.")
            return ip
    except Exception as exc:
        Logger.warning(f"Element-based extraction failed ({exc}).")

    # 2) fallback: first valid IPv4 found anywhere in the rendered text
    try:
        text = page.inner_text("body")
    except Exception:
        text = page.content()
    for candidate in IP_REGEX.findall(text):
        if is_valid_ip(candidate):
            Logger.info("IP located via page-wide regex scan.")
            return candidate
    return None

def fetch_ip_via_http():
    """Last-resort bypass: read whoer.net without a real browser."""
    Logger.action("Falling back to a plain HTTP request (no browser) ...")
    request = urllib.request.Request(URL, headers={
        "User-Agent": USER_AGENTS[0],
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        html = response.read().decode("utf-8", errors="ignore")
    text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ",
                  html, flags=re.S | re.I)
    for candidate in IP_REGEX.findall(text):
        if is_valid_ip(candidate):
            return candidate
    return None


def print_ip_result(ip: str) -> None:
    """Print the found IP inside a highlighted box on the terminal."""
    width = 54
    label = " YOUR PUBLIC IP ADDRESS "
    pad = width - len(label)
    left, right = pad // 2, pad - pad // 2
    print()
    print(f"{Color.GREEN}+{'-' * width}+{Color.RESET}")
    print(f"{Color.GREEN}|{Color.RESET}" + " " * left
          + f"{Color.BOLD}{Color.WHITE}{label}{Color.RESET}" + " " * right
          + f"{Color.GREEN}|{Color.RESET}")
    print(f"{Color.GREEN}+{'-' * width}+{Color.RESET}")
    print(f"{Color.GREEN}|{Color.RESET}{Color.BOLD}{Color.WHITE}"
          f"{ip.center(width)}{Color.RESET}{Color.GREEN}|{Color.RESET}")
    print(f"{Color.GREEN}+{'-' * width}+{Color.RESET}\n")


# ---------------------------------------------------------------------------
#  Main automation pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    banner()
    headless = "--headless" in sys.argv

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        Logger.error("The 'playwright' package is not installed.")
        Logger.info("Install it with:  pip install playwright")
        Logger.info("Then run:         playwright install chromium")
        sys.exit(1)

    Logger.info("Starting the automation pipeline ...")

    try:
        with sync_playwright() as pw:
            browser = launch_stealth_browser(pw, headless)
            Logger.success("Chromium is up and running.")

            context = new_stealth_context(browser)
            page = context.new_page()
            ip = None

            # CAPTCHA bypass ladder - the CAPTCHA is never solved, only
            # bypassed by escalating through fresher sessions.
            for attempt in range(1, MAX_BYPASS_ATTEMPTS + 1):
                load_whoer(page)

                captcha = captcha_detected(page)
                if not captcha:
                    Logger.success("No CAPTCHA on this pass.")
                    break

                Logger.warning(f"CAPTCHA detected ({captcha}) - "
                               f"bypass attempt {attempt}/{MAX_BYPASS_ATTEMPTS}")

                if attempt == 1:
                    Logger.action("Bypass #1: cool-down wait, then reload")
                    page.wait_for_timeout(8_000)
                    page.reload(wait_until="domcontentloaded")
                    try:
                        page.wait_for_load_state("networkidle", timeout=15_000)
                    except Exception:
                        pass
                elif attempt == 2:
                    Logger.action("Bypass #2: fresh session - cookies cleared, "
                                  "fingerprint rotated")
                    context = new_stealth_context(browser)
                    page = context.new_page()
                else:
                    Logger.action("Bypass #3: relaunching the whole browser "
                                  "with a new fingerprint")
                    browser.close()
                    browser = launch_stealth_browser(pw, headless)
                    context = new_stealth_context(browser)
                    page = context.new_page()
            else:
                Logger.warning("CAPTCHA survived every bypass attempt - "
                               "switching to the last-resort fallback.")

            if ip is None:
                try:
                    ip = extract_ip(page)
                except Exception as exc:
                    Logger.warning(
                        f"Could not read the IP from the browser: {exc}")

            if not ip:
                try:
                    ip = fetch_ip_via_http()
                except Exception as exc:
                    Logger.error(f"HTTP fallback failed: {exc}")

            try:
                browser.close()
                Logger.info("Browser closed cleanly.")
            except Exception:
                pass

    except KeyboardInterrupt:
        Logger.warning("Interrupted by user - exiting.")
        sys.exit(130)
    except Exception as exc:
        Logger.error(f"Unexpected error: {exc.__class__.__name__}: {exc}")
        Logger.info("If the browser binary is missing, run:  "
                    "playwright install chromium")
        sys.exit(1)

    if ip:
        print_ip_result(ip)
        Logger.success(f"Public IP found: {ip}")
    else:
        Logger.error("Could not determine the public IP address.")
        sys.exit(2)


if __name__ == "__main__":
    main()