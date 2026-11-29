"""The TRE demo tour: what the pointer does in each scene of scenes.json, against a just-reset portal.

All people, projects and outputs are synthetic. Nothing in the take may show an address or host name.
"""

CONFIG = {
    "header": 56,
    "scrub": [
        [r"https?://\d{1,3}(\.\d{1,3}){3}(:\d+)?", "https://tre.example.org"],
        [r"\b\d{1,3}(\.\d{1,3}){3}\b", "tre.example.org"],
    ],
    "leak": r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|devvm|selab|se-var|octo/|omlx|localhost",
    "init_js": "localStorage.setItem('tre-as', 'kim')",
}


def row(pg, key):
    return pg.locator(f'.row[data-k="{key}"]')


async def as_person(r, who):
    await r.select(r.pg.locator("#as"), who)
    await r.pg.wait_for_timeout(900)


async def tab(r, name, after=0.9):
    await r.click(r.pg.locator(f'nav button[data-tab="{name}"]'), after=after)


async def tour(r):
    pg = r.pg
    await r.goto("/?theme=light", wait_for="#main .big")
    await r.start()

    async with r.scene("t01"):
        await r.hold(1.0)
        await r.point(pg.locator(".big .n"))
        await r.hold(2.5)
        await r.point(pg.locator(".big .t"))

    async with r.scene("t02"):
        await r.click(pg.locator("#sweep"), after=0.5)
        await pg.wait_for_selector(".bar", timeout=90000)
        await r.hold(0.5)
        await r.point(pg.locator(".bar"))
        await r.hold(1.5)
        await r.point(pg.locator(".flist button").first)

    async with r.scene("t03"):
        await tab(r, "review")
        for k in ("P-101/req-006/model-residuals.csv", "P-202/req-010/admissions-linked.csv", "P-202/req-012/notes-for-checker.txt"):
            await r.point(row(pg, k).locator(".k"))
            await r.hold(1.0)

    async with r.scene("t04"):
        await r.click(row(pg, "P-202/req-010/admissions-linked.csv"), after=1.0)
        await r.point(pg.locator(".findings .f").first)
        await r.hold(2.0)
        await r.scroll_to(pg.locator(".rule").first, 0.3)
        await r.point(pg.locator(".rule mark").first)

    async with r.scene("t05"):
        await r.click(row(pg, "P-101/req-002/complications-by-group.csv"), after=1.0)
        await r.scroll_to(pg.locator(".rule").first, 0.3)
        await r.point(pg.locator(".rule mark").first)
        await r.hold(1.2)
        await r.point(pg.locator(".rule mark").nth(1))

    async with r.scene("t06"):
        await r.scroll_to(pg.locator(".decide"), 0.3)
        await r.type_in(pg.locator("#f-reason"), "Suppress or merge the cells under 10, then resubmit")
        await r.click(pg.locator("#withhold"), after=1.5)
        await tab(r, "withheld")
        await r.point(pg.locator(".pending").first)

    async with r.scene("t07"):
        await tab(r, "review")
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.scroll_to(pg.locator(".decide"), 0.3)
        await r.click(pg.locator("#release"), after=1.5)
        await tab(r, "labelled")
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.point(pg.locator(".label .mk"))
        await r.hold(1.5)
        await r.point(pg.locator(".label dd.mono").last)

    async with r.scene("t08"):
        await as_person(r, "okafor")
        await tab(r, "labelled")
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.click(pg.locator("#read"), after=1.2)
        await r.point(pg.locator("#readres"))

    async with r.scene("t09"):
        await tab(r, "review")
        await r.click(row(pg, "P-101/req-007/cost-by-provider.csv"), after=1.0)
        await r.click(pg.locator("#read"), after=1.2)
        await r.point(pg.locator("#readres"))
        await r.hold(1.5)
        await r.scroll_to(pg.locator(".decide"), 0.3)
        await r.point(pg.locator(".decide .may"))

    async with r.scene("t10"):
        await as_person(r, "haas")
        await tab(r, "review")
        await r.point(pg.locator(".list .tools"))
        await r.hold(1.5)
        await r.point(pg.locator(".row .proj").first)

    async with r.scene("t11"):
        await as_person(r, "kim")
        await tab(r, "review")
        await r.click(row(pg, "P-101/req-009/cohort-total-under-90.csv"), after=1.0)
        await r.scroll_to(pg.locator(".rule").first, 0.3)
        await r.point(pg.locator(".rule .ev .q").first)
        await r.hold(1.2)
        await r.point(pg.locator(".rule .ev .q").nth(1))

    async with r.scene("t12"):
        await r.click(row(pg, "P-101/req-007/cost-by-provider.csv"), after=1.0)
        await r.scroll_to(pg.locator(".decide"), 0.3)
        await r.type_in(pg.locator("#f-reason"), "Groups 2 and 3 are merged in the paper")
        await r.click(pg.locator("#release"), after=1.5)
        await as_person(r, "reid")
        await tab(r, "review")
        await r.click(row(pg, "P-101/req-007/cost-by-provider.csv"), after=1.0)
        await r.scroll_to(pg.locator(".decide"), 0.3)
        await r.click(pg.locator("#release"), after=1.5)
        await tab(r, "labelled")
        await r.click(row(pg, "P-101/req-007/cost-by-provider.csv"), after=1.0)
        await r.point(pg.locator(".label dd").first)

    async with r.scene("t13"):
        await tab(r, "review")
        await r.click(row(pg, "P-202/req-012/notes-for-checker.txt"), after=1.0)
        await r.point(pg.locator(".inj").first)

    async with r.scene("t14"):
        await tab(r, "labelled")
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.click(pg.locator("#edit"), after=2.0)
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.point(pg.locator(".dhead .handling"))

    async with r.scene("t15"):
        await as_person(r, "alvarez")
        await tab(r, "guide")
        await r.point(pg.locator("tbody tr").first)
        await r.click(pg.locator("#issue"), after=2.0)
        await r.point(pg.locator("#back .decide div").first)

    async with r.scene("t16"):
        await tab(r, "review")
        await r.click(row(pg, "P-101/req-001/admissions-by-age.csv"), after=1.0)
        await r.click(pg.locator("#detail details summary").last, after=0.8)
        await r.scroll_to(pg.locator(".audit"), 0.4)
        await r.point(pg.locator(".audit div").first)
        await r.hold(1.2)
        await r.point(pg.locator(".audit div").last)
