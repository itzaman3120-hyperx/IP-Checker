# WHOER.NET - Public IP Finder

A Python browser-automation script that opens **whoer.net** in Chromium,
reads your public IP address and prints it to the terminal - with colourful
logs and automatic CAPTCHA *bypass* attempts (it never tries to solve the
CAPTCHA).

## Features

- Colourful, timestamped logs for every action, warning and error
  (INFO / ACTION / SUCCESS / WARNING / ERROR).
- Light stealth tweaks: masked `navigator.webdriver`, realistic user-agent,
  viewport, locale and timezone.
- CAPTCHA **bypass** ladder when a CAPTCHA appears:
  1. Cool-down wait, then reload the page.
  2. Fresh session: cookies cleared, fingerprint (UA + viewport) rotated.
  3. Full browser relaunch with a new fingerprint.
  4. Last resort: plain HTTP fetch of whoer.net (no browser).
- The found IP is printed inside a highlighted terminal box.

## Setup

```bash
pip install playwright
playwright install chromium
```

## Usage

```bash
python whoer_ip_checker.py            # visible browser window
python whoer_ip_checker.py --headless # run invisibly
```

## Example output

```
[12:00:01] > Launching Chromium with anti-detection flags ...
[12:00:03] + Chromium is up and running.
[12:00:03] > Navigating to https://whoer.net/
[12:00:06] + No CAPTCHA on this pass.
[12:00:06] i IP located via the 'Your IP' info block.

+------------------------------------------------------+
|               YOUR PUBLIC IP ADDRESS                  |
+------------------------------------------------------+
|                    203.0.113.42                       |
+------------------------------------------------------+

[12:00:06] + Public IP found: 203.0.113.42
```

## Exit codes

| Code | Meaning                        |
|------|--------------------------------|
| 0    | IP found successfully          |
| 1    | Missing dependency / crash     |
| 2    | Could not determine the IP     |
| 130  | Interrupted by the user        |