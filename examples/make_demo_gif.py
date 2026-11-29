"""Regenerate docs/demo.gif: a captioned storyboard of a real Autonoma run on the demo app.

  pip install pillow ./services/agent && playwright install chromium
  python examples/make_demo_gif.py            # writes docs/demo.gif
"""
import asyncio
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "services", "agent"))
os.environ["LLM_PROVIDER"] = "none"

W, H, BAR = 840, 520, 60
BG, FG, ACCENT, GOOD, WARN = (15, 23, 42), (226, 232, 240), (129, 140, 248), (74, 222, 128), (251, 191, 36)


def font(size: int):
    for name in ("arial.ttf", "DejaVuSans.ttf", "Helvetica.ttc", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def frame(shot: str, caption: str, status_ok: bool = True) -> Image.Image:
    canvas = Image.new("RGB", (W, H + BAR), BG)
    img = Image.open(shot).convert("RGB").crop((240, 110, 1040, 690))   # centre on the demo card
    img.thumbnail((W, H))
    canvas.paste(img, ((W - img.width) // 2, 0))
    d = ImageDraw.Draw(canvas)
    d.text((16, H + 18), caption[:78], font=font(20), fill=GOOD if status_ok else WARN)
    return canvas


def summary(verdict: str, passed: bool, findings: list) -> Image.Image:
    canvas = Image.new("RGB", (W, H + BAR), BG)
    d = ImageDraw.Draw(canvas)
    d.text((32, 28), "Autonoma", font=font(34), fill=ACCENT)
    d.text((32, 84), ("PASSED  " if passed else "FAILED  ") + verdict[:60], font=font(24), fill=GOOD if passed else WARN)
    d.text((32, 140), f"{len(findings)} findings detected automatically (no LLM):", font=font(20), fill=FG)
    y = 180
    for f in findings[:8]:
        d.text((48, y), f"[{f.severity}] {f.type}: {f.message}"[:88], font=font(16), fill=WARN if f.severity != "low" else FG)
        y += 30
    d.text((32, H + BAR - 40), "Works with or without an LLM  -  Apache-2.0", font=font(18), fill=ACCENT)
    return canvas


async def run():
    import demo
    from autonoma.loop import AgentLoop
    url = demo.serve()
    out = tempfile.mkdtemp(prefix="autonoma-gif-")
    goal = (f"Go to {url} then type alice in Username and secret in Password, "
            "click Login and verify Welcome alice")
    return await AgentLoop(None, timeout_s=120).run(goal, artifacts_dir=out)


def main() -> int:
    result = asyncio.run(run())
    frames = [frame(s.screenshot, f"{s.idx + 1}. {s.action}  {s.detail}", s.status == "ok")
              for s in result.steps if s.screenshot and os.path.exists(s.screenshot)]
    frames.append(summary(result.verdict, result.passed, result.findings))
    dest = os.path.join(HERE, "..", "docs", "demo.gif")
    durations = [1400] * (len(frames) - 1) + [5000]
    frames[0].save(dest, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True)
    print(f"wrote {os.path.abspath(dest)} ({os.path.getsize(dest) // 1024} KB, {len(frames)} frames)")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
