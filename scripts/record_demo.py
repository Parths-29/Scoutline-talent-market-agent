"""Record the real Scoutline browser flow for an interview demo."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CAPTIONS = [
    ("landing", "A hiring request, in plain words."),
    ("clarification", "The agent asks what Engineer means."),
    ("answer", "I clarify the role, city, currency, and level."),
    ("approval", "I approve the search plan before anything is fetched."),
    ("progress", "The approved search is gathering real postings."),
    ("brief", "Python computes every number. The model explains them."),
    ("evidence", "Every insight links to real postings behind it."),
    ("salary", "Disclosed pay stays separate from estimates."),
    ("notes", "Assumptions and run notes stay visible."),
    ("download", "The finished brief is available as Markdown."),
    ("workflow", "Clarify, plan, fetch, analyse, then inspect the brief."),
    ("api", "FastAPI serves the React interface and its API."),
    ("graph", "LangGraph checkpoints approvals in SQLite by thread ID."),
    ("numbers", "Python computes metrics; the model writes the narrative."),
    ("evidence_flow", "Evidence IDs connect each insight to source postings."),
]
CAPTION_DURATIONS = {
    "landing": 4.0,
    "clarification": 4.0,
    "answer": 3.2,
    "approval": 4.0,
    "progress": 8.0,
    "brief": 5.0,
    "evidence": 3.2,
    "salary": 3.2,
    "notes": 3.2,
    "download": 3.2,
    "workflow": 4.0,
    "api": 4.0,
    "graph": 4.0,
    "numbers": 4.0,
    "evidence_flow": 4.0,
}

SELECTORS = {
    "request": 'textarea[placeholder="e.g. Data Analyst, Bangalore"]',
    "submit": 'button:has-text("Scout this market")',
    "clarify": 'button:has-text("Continue with answers")',
    "plan": 'button[aria-label^="Remove "]',
    "approve": 'button:has-text("Approve with my edits")',
    "brief": 'main.brief-page',
    "evidence": 'button:has-text("View evidence")',
    "drawer": '[role="dialog"][aria-labelledby="evidence-title"]',
    "download": 'a:has-text("Download Markdown"), button:has-text("Download Markdown")',
    "how_it_works": 'button:has-text("How it works")',
}


def validate_dry() -> list[str]:
    """Check captions, scene coverage, and accessible selectors without a browser."""
    errors: list[str] = []
    names = [name for name, _ in CAPTIONS]
    if len(names) != len(set(names)):
        errors.append("caption scene names must be unique")
    for name, caption in CAPTIONS:
        if len(caption.split()) > 12:
            errors.append(f"caption exceeds 12 words: {name}")
        duration = CAPTION_DURATIONS.get(name, 0)
        if not 0 < duration <= 10:
            errors.append(f"caption timing must be between 0 and 10 seconds: {name}")
    if set(CAPTION_DURATIONS) != set(names):
        errors.append("caption timing entries must match the named scenes")
    source = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "frontend/src").rglob("*.tsx"))
    for name, selector in SELECTORS.items():
        hints = re.findall(r'"([^"]{4,})"|\'([^\']{4,})\'', selector)
        for pair in hints:
            hint = next((part for part in pair if part), "")
            if hint and hint not in source:
                errors.append(f"selector text for {name} not found in frontend source: {hint}")
    required = {
        "landing", "clarification", "answer", "approval", "progress", "brief", "evidence",
        "salary", "notes", "download", "workflow", "api", "graph", "numbers", "evidence_flow",
    }
    if set(names) != required:
        errors.append("caption scene list does not match the required demo scenes")
    return errors


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run_preflight(env: dict[str, str]) -> bool:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "preflight.py")],
        cwd=ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    primary_ok = any(line.startswith("PASS  Gemini primary call:") for line in result.stdout.splitlines())
    if not primary_ok:
        print("Primary model preflight failed; no live recording was started.")
        for line in result.stdout.splitlines():
            if line.startswith(("PASS  Gemini primary call:", "FAIL  Gemini primary call:")):
                print(line)
        return False
    return True


def server_healthy(base_url: str, timeout: float = 60) -> bool:
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=2) as response:
                if response.status == 200:
                    return True
        except (OSError, urllib.error.URLError):
            time.sleep(0.5)
    return False


async def record(args: argparse.Namespace) -> int:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print('Playwright is missing. Install with: python -m pip install -e ".[demo]"')
        return 2

    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    demo_dir = ROOT / "data" / "demo"
    downloads = demo_dir / "downloads"
    demo_dir.mkdir(parents=True, exist_ok=True)
    downloads.mkdir(parents=True, exist_ok=True)
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    db_path = demo_dir / f"checkpoints-{now}.db"
    env = os.environ.copy()
    env.update({
        "AUTH_MODE": "off",
        "CHECKPOINT_BACKEND": "sqlite",
        "CHECKPOINT_DB_PATH": str(db_path),
        "ENV": "development",
        "COOKIE_SECURE": "false",
        "DEMO_REPLAY": "true" if args.replay else "false",
    })
    env.pop("MONGODB_URI", None)
    env.pop("MONGODB_DB", None)
    if not args.replay and not run_preflight(env):
        return 2
    if args.replay:
        print("Replay recording selected: the video description must say this is a replay.")

    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        built = subprocess.run(["npm", "run", "build"], cwd=ROOT / "frontend", env=env, check=False)  # noqa: ASYNC221
        if built.returncode:
            print("Frontend build failed; recording was not started.")
            return built.returncode

    server = subprocess.Popen(  # noqa: ASYNC220
        [sys.executable, "-m", "uvicorn", "scoutline.app:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    video_path: Path | None = None
    marker_data: dict[str, Any] = {"request": args.request, "replay": args.replay, "markers": {}}
    captions_path = demo_dir / "captions.srt"
    caption_lines: list[str] = []
    start_clock = time.monotonic()

    def marker(name: str) -> None:
        marker_data["markers"][name] = round(time.monotonic() - start_clock, 3)

    async def add_caption(index: int, name: str, duration: float | None = None) -> None:
        duration = duration or CAPTION_DURATIONS[name]
        caption = dict(CAPTIONS)[name]
        if name == "landing":
            if args.replay:
                caption = "Saved replay; no live search or provider calls."
            elif args.run_label:
                caption = args.run_label
        begin_ms = max(0, int((time.monotonic() - start_clock) * 1000))
        end_ms = begin_ms + int(duration * 1000)
        caption_lines.extend([str(index), f"{srt_time(begin_ms)} --> {srt_time(end_ms)}", caption, ""])
        await page.evaluate("([text, ms]) => window.scoutlineCaption(text, ms)", [caption, int(duration * 1000)])

    try:
        if not server_healthy(base_url):
            print("FastAPI did not become healthy within 60 seconds.")
            return 2
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=args.headless, channel=args.channel)
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                record_video_dir=str(demo_dir),
                record_video_size={"width": 1440, "height": 900},
                accept_downloads=True,
            )
            page = await context.new_page()
            start_clock = time.monotonic()
            await page.add_init_script(CURSOR_SCRIPT)
            page.set_default_timeout(180_000)
            if args.replay:
                async def use_saved_replay(route: Any) -> None:
                    response = await route.fetch(url=f"{base_url}/api/replay", method="POST")
                    await route.fulfill(response=response)

                await page.route("**/api/runs", use_saved_replay, times=1)
            await page.goto(base_url, wait_until="networkidle")
            await inject_caption(page)
            await add_caption(1, "landing", 4)
            await page.wait_for_timeout(900)
            await slow_scroll(page, 420)
            await page.wait_for_timeout(500)
            await slow_scroll(page, -420)
            await page.wait_for_timeout(1300)

            request = args.request
            field = page.locator(SELECTORS["request"]).first
            if args.currency and not args.replay:
                await page.get_by_role("button", name="Options").first.click()
                await page.get_by_label("Currency").first.select_option(label=args.currency)
            await field.click()
            await human_type(page, field, request)
            await smooth_click(page, page.locator(SELECTORS["submit"]).first)
            await page.get_by_role("heading", name="A quick question before I search").wait_for()
            marker("clarification_pause")
            await add_caption(2, "clarification", 4)
            if args.replay:
                await page.wait_for_timeout(4000)
                await page.locator(".clarify-question input").first.fill("Saved replay walkthrough")
                await add_caption(3, "answer")
            else:
                await page.wait_for_timeout(4000)
                answers = ["Software engineer", "Austin area, USD, mid-level"]
                question_inputs = page.locator(".clarify-question input")
                for index, answer in enumerate(answers):
                    await question_inputs.nth(index).click()
                    await human_type(page, question_inputs.nth(index), answer)
                await add_caption(3, "answer")
            await smooth_click(page, page.get_by_role("button", name="Continue with answers"))
            await page.get_by_role("heading", name="A search plan, shaped around your request.").wait_for()
            marker("plan_approval_pause")
            await add_caption(4, "approval", 4)
            await page.wait_for_timeout(4000)
            remove_buttons = page.locator('button[aria-label^="Remove "]')
            if await remove_buttons.count() > 2:
                await smooth_click(page, remove_buttons.last)
            else:
                title_input = page.get_by_role("textbox", name="Add a title variant")
                await title_input.click()
                await human_type(page, title_input, "Data Analyst II" if args.replay else "Product Engineer")
                await title_input.press("Enter")
            await smooth_click(page, page.get_by_role("button", name="Approve with my edits"))
            marker("progress_start")
            await add_caption(5, "progress", 8)
            await page.locator(".run-stepper").wait_for(state="visible", timeout=20_000)
            try:
                await page.locator("main.brief-page").wait_for(state="visible", timeout=180_000)
            except Exception as exc:
                raise RuntimeError(f"Brief did not appear within three minutes: {exc}") from exc
            marker("brief_appeared")
            marker_data["markers"]["progress_wait_seconds"] = round(marker_data["markers"]["brief_appeared"] - marker_data["markers"]["progress_start"], 3)
            await add_caption(6, "brief", 5)
            await page.locator(".brief-header h1").wait_for(state="visible")
            await page.wait_for_timeout(2500)
            await smooth_scroll_to(page, "h2#summary-heading")
            await page.wait_for_timeout(1200)
            kpi = page.locator(".kpi-card, .glare-card").first
            if await kpi.count():
                box = await kpi.bounding_box()
                if box:
                    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=18)
                    await page.wait_for_timeout(900)

            await smooth_scroll_to(page, ".skills-section")
            wedge = page.locator(".skill-wheel [aria-label^='View evidence for'], .wheel-key button").first
            if await wedge.count():
                await add_caption(7, "evidence")
                await smooth_click(page, wedge)
                await page.locator(SELECTORS["drawer"]).wait_for(state="visible")
                await page.wait_for_timeout(1200)
                await page.locator(".evidence-item").nth(4).wait_for(state="visible", timeout=20_000)
                await page.locator(".evidence-list").evaluate("el => el.scrollTop = Math.min(500, el.scrollHeight)")
                await page.wait_for_timeout(1700)
                await smooth_click(page, page.get_by_role("button", name="Close evidence"))
            await smooth_scroll_to(page, "#salary-heading")
            await add_caption(8, "salary")
            await page.wait_for_timeout(1500)
            view_evidence = page.get_by_role("button", name="View evidence").first
            if await view_evidence.count():
                await smooth_scroll_to(page, "#insights-heading")
                await smooth_click(page, view_evidence)
                await page.locator(SELECTORS["drawer"]).wait_for(state="visible")
                await page.wait_for_timeout(1300)
                await smooth_click(page, page.get_by_role("button", name="Close evidence"))
            await smooth_scroll_to(page, "text=Run notes & assumptions")
            await add_caption(9, "notes")
            run_notes = page.get_by_text("Run notes & assumptions", exact=True)
            await run_notes.click()
            await page.wait_for_timeout(900)
            await add_caption(10, "download")
            async with page.expect_download(timeout=20_000) as download_info:
                await page.get_by_role("link", name="Download Markdown").click()
            download = await download_info.value
            await download.save_as(downloads / (download.suggested_filename or "market-brief.md"))
            await smooth_click(page, page.get_by_role("button", name="How it works"))
            await page.get_by_role("heading", name="How Scoutline works").wait_for(state="visible")
            await add_caption(11, "workflow")
            await page.wait_for_timeout(2600)
            await add_caption(12, "api")
            await page.wait_for_timeout(2600)
            await add_caption(13, "graph")
            await page.wait_for_timeout(2600)
            await add_caption(14, "numbers")
            await page.wait_for_timeout(2600)
            await add_caption(15, "evidence_flow")
            await page.wait_for_timeout(2600)
            await smooth_click(page, page.get_by_role("button", name="Close how it works"))
            await smooth_scroll_to(page, ".brief-header")
            await page.wait_for_timeout(3000)
            await page.screenshot(path=str(demo_dir / "final-frame.png"), full_page=False)
            await context.close()
            video_path = await page.video.path()
            await browser.close()
    except Exception as exc:  # noqa: BLE001 - preserve a diagnostic capture for recording failures.
        safe_error = str(exc).encode("ascii", "replace").decode("ascii")
        print(f"Demo recording failed: {type(exc).__name__}: {safe_error}")
        try:
            if "page" in locals() and not page.is_closed():
                await page.screenshot(path=str(demo_dir / "failure.png"), full_page=True)
        except Exception:  # noqa: BLE001, S110
            pass
        try:
            if "context" in locals():
                await context.close()
                if "page" in locals():
                    video_path = await page.video.path()
        except Exception:  # noqa: BLE001, S110
            pass
        if video_path and video_path.exists():
            failed = demo_dir / f"failed_{now}.webm"
            shutil.move(str(video_path), failed)
            print(f"Partial video saved as {failed}")
        return 1
    finally:
        captions_path.write_text("\n".join(caption_lines), encoding="utf-8")
        (demo_dir / "markers.json").write_text(__import__("json").dumps(marker_data, indent=2), encoding="utf-8")
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    if video_path and video_path.exists():
        final = demo_dir / f"agent_run_{now}.webm"
        shutil.move(str(video_path), final)
        print(f"Video: {final}")
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            mp4 = final.with_suffix(".mp4")
            subprocess.run([ffmpeg, "-y", "-i", str(final), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)], check=False)  # noqa: ASYNC221
            fast = demo_dir / "agent_run_fast.mp4"
            start = marker_data["markers"].get("progress_start", 0)
            end = marker_data["markers"].get("brief_appeared", start)
            _make_fast_video(ffmpeg, final, fast, start, end)
        else:
            print("ffmpeg is missing; install it with: winget install Gyan.FFmpeg")
    return 0


def _make_fast_video(ffmpeg: str, source: Path, target: Path, start: float, end: float) -> None:
    if end <= start:
        return
    # Setpts speeds only the marked wait by 6x; overlay label is limited to that interval.
    filter_graph = (
        f"[0:v]trim=0:{start},setpts=PTS-STARTPTS[a];"
        f"[0:v]trim={start}:{end},setpts=(PTS-STARTPTS)/6,"
        f"drawtext=text='wait sped up 6x':fontcolor=white:fontsize=26:box=1:boxcolor=0x101A2BCC:x=(w-text_w)/2:y=h-80[b];"
        f"[0:v]trim=start={end},setpts=PTS-STARTPTS[c];"
        f"[a][b][c]concat=n=3:v=1:a=0[outv]"
    )
    subprocess.run([ffmpeg, "-y", "-i", str(source), "-filter_complex", filter_graph, "-map", "[outv]", "-an", str(target)], check=False)


async def human_type(page: Any, locator: Any, text: str) -> None:
    import random

    for character in text:
        await locator.press_sequentially(character, delay=max(25, int(45 + random.uniform(-12, 18))))


async def smooth_click(page: Any, locator: Any) -> None:
    box = await locator.bounding_box()
    if box:
        await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=18)
    await page.wait_for_timeout(250)
    await locator.click()


async def smooth_scroll_to(page: Any, selector: str) -> None:
    locator = page.locator(selector).first
    if await locator.count():
        await locator.scroll_into_view_if_needed()
        await page.wait_for_timeout(450)


async def slow_scroll(page: Any, distance: int, steps: int = 12) -> None:
    per_step = int(distance / steps)
    for _ in range(steps):
        await page.mouse.wheel(0, per_step)
        await page.wait_for_timeout(120)


async def inject_caption(page: Any) -> None:
    await page.evaluate("""() => {
      const style = document.createElement('style');
      style.textContent = '.demo-caption{position:fixed;z-index:2147483000;left:50%;bottom:28px;transform:translateX(-50%);padding:12px 20px;border:1px solid rgba(250,242,218,.55);border-radius:999px;background:rgba(16,26,43,.88);backdrop-filter:blur(14px);color:#fff7e6;font:600 16px/1.2 system-ui;opacity:0;transition:opacity .25s;pointer-events:none}.demo-caption.show{opacity:1}.demo-cursor{position:fixed;z-index:2147483001;left:0;top:0;width:14px;height:14px;border:3px solid #fff4d6;border-radius:50%;background:#16263d;box-shadow:0 1px 6px #0008;pointer-events:none;transform:translate(-50%,-50%)}.demo-ripple{position:fixed;z-index:2147483000;width:24px;height:24px;border:2px solid #fff0c2;border-radius:50%;transform:translate(-50%,-50%) scale(.2);opacity:.8;animation:demo-ripple .55s ease-out forwards;pointer-events:none}@keyframes demo-ripple{to{transform:translate(-50%,-50%) scale(2.5);opacity:0}}'; document.head.append(style);
      const caption=document.createElement('div');caption.className='demo-caption';caption.setAttribute('aria-hidden','true');document.body.append(caption);window.scoutlineCaption=(text,ms=3200)=>{caption.textContent=text;caption.classList.add('show');clearTimeout(window.scoutlineCaptionTimer);window.scoutlineCaptionTimer=setTimeout(()=>caption.classList.remove('show'),ms)};
      const cursor=document.createElement('div');cursor.className='demo-cursor';document.body.append(cursor);document.addEventListener('pointermove',e=>{cursor.style.left=e.clientX+'px';cursor.style.top=e.clientY+'px'});document.addEventListener('pointerdown',e=>{const ripple=document.createElement('i');ripple.className='demo-ripple';ripple.style.left=e.clientX+'px';ripple.style.top=e.clientY+'px';document.body.append(ripple);setTimeout(()=>ripple.remove(),600)});
    }""")


def srt_time(milliseconds: int) -> str:
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


CURSOR_SCRIPT = """() => { window.addEventListener('DOMContentLoaded', () => {}); }"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", default="Engineer, Texas", help="Natural-language request to submit")
    parser.add_argument("--currency", choices=("USD", "INR", "GBP", "EUR", "CAD"), help="Set the requested output currency in the form")
    parser.add_argument("--run-label", help="Optional opening caption, such as model availability context")
    parser.add_argument("--replay", action="store_true", help="Use the saved replay instead of live providers")
    parser.add_argument("--dry", action="store_true", help="Validate scenes/selectors/captions without launching a browser")
    parser.add_argument("--headless", action="store_true", help="Run Chromium headlessly (visible by default)")
    parser.add_argument("--channel", choices=("chrome",), help="Use installed Google Chrome instead of bundled Chromium")
    args = parser.parse_args()
    if args.dry:
        errors = validate_dry()
        for error in errors:
            print(f"FAIL  {error}")
        if not errors:
            print(f"PASS  {len(CAPTIONS)} scenes, selectors, and caption lengths validated")
        return 1 if errors else 0
    return asyncio.run(record(args))


if __name__ == "__main__":
    raise SystemExit(main())
