"""For translators: lists every English line the pages show, by visiting them with collecting switched on.

    python scripts/i18n/collect.py http://localhost:8420 [http://127.0.0.1:8421] > lines.json
    python scripts/i18n/collect.py --lang fr http://localhost:8420 > missing.json   (only what fr.json lacks)

Needs Playwright (pip install playwright && playwright install chromium) and a running Bumperline with some channels.
Numbers become {0}, {1}...; the result is the list of keys a catalog (web/i18n/<lang>.json) can translate.
"""
import asyncio
import json
import sys

from playwright.async_api import async_playwright

ADMIN = ["#/channels", "#/guide", "#/bumpers", "#/bumper/new", "#/profiles", "#/appearance", "#/theme/new", "#/connect",
         "#/settings", "#/help"]
CLICKS = ["#slot_add", "#mara_add", "#blk_add", "#blk_import", "#fo_add", ".fo [data-browse]", "#imp_cancel"]


async def grab(page):
    return await page.evaluate("() => [...(window.__i18nMissing || new Map()).entries()]")


async def main(base, panel=None, lang=None):
    found = {}
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 1300, "height": 1000})
        await ctx.add_init_script("try { localStorage.setItem('i18n-collect', '1') } catch (e) {}")
        if lang:
            for url in filter(None, (base, panel)):
                host = url.split("/")[2].split(":")[0]
                await ctx.add_cookies([{"name": "bumperline_lang", "value": lang, "domain": host, "path": "/"}])
        page = await ctx.new_page()

        async def visit(url, clicks=(), keys=(), wait=2500):
            await page.goto(url)
            await page.wait_for_timeout(wait)
            for sel in clicks:
                try:
                    loc = page.locator(sel).first
                    if await loc.count() and await loc.is_visible():
                        await loc.click(timeout=2000)
                        await page.wait_for_timeout(900)
                except Exception:
                    pass
            for k in keys:
                await page.keyboard.press(k)
                await page.wait_for_timeout(900)
            for k, v in await grab(page):
                found.setdefault(k, v)

        for r in ADMIN:
            await visit(f"{base}/{r}", CLICKS)
        chans = json.loads(await (await ctx.request.get(f"{base}/api/channels")).text())
        seen_types = set()
        for c in chans:
            kind = (c.get("type") or "standard", bool((c.get("music") or {}).get("enabled")), bool(c.get("blocks")))
            if kind in seen_types:
                continue
            seen_types.add(kind)
            await page.goto(f"{base}/#/channel/{c['id']}")
            await page.wait_for_timeout(2500)
            for tab in await page.eval_on_selector_all("#chtabs .tab", "els => els.map(e => e.dataset.tab)"):
                try:
                    await page.click(f"#chtabs [data-tab={tab}]", timeout=1500)
                    await page.wait_for_timeout(1200)
                except Exception:
                    continue
                for sel in CLICKS:
                    try:
                        loc = page.locator(sel).first
                        if await loc.count() and await loc.is_visible():
                            await loc.click(timeout=1500)
                            await page.wait_for_timeout(900)
                    except Exception:
                        pass
            for k, v in await grab(page):
                found.setdefault(k, v)
        await visit(f"{base}/tv", clicks=[".ptile[data-id=guest]"], keys=["g", "ArrowDown", "Escape", "i"], wait=4000)
        await visit(f"{base}/remote", wait=3000)
        if panel:
            await visit(panel, wait=6000)
        await b.close()
    json.dump(sorted(found), sys.stdout, indent=0, ensure_ascii=False)


if __name__ == "__main__":
    args, lang = sys.argv[1:], None
    if "--lang" in args:
        i = args.index("--lang")
        lang = args[i + 1]
        del args[i:i + 2]
    asyncio.run(main(args[0].rstrip("/"), args[1] if len(args) > 1 else None, lang))
