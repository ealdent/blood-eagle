// Exercise each self-contained page with JavaScript disabled in Chromium.
import assert from "node:assert/strict"

export async function appearance(page, name, scene, widths = [1360, 768, 375, 320]) {
  assert.equal(await page.locator("script, iframe, link[rel=stylesheet]").count(), 0)
  assert.equal(await page.locator(".be-brand .be-eagle").count(), 1)
  assert.equal(await page.locator("svg:not([aria-hidden=true])").count(), 0)
  assert.equal(await page.locator(scene).count(), 1)
  for (const [colorScheme, background] of [["light", "rgb(248, 244, 233)"], ["dark", "rgb(25, 27, 28)"]]) {
    await page.emulateMedia({colorScheme})
    for (const width of widths) {
      await page.setViewportSize({width, height: 850})
      const label = [name, colorScheme, width].join("-")
      assert.equal(await page.locator("body").evaluate(n => getComputedStyle(n).backgroundColor), background, label)
      const box = await page.locator(scene).boundingBox()
      assert.ok(box && box.width >= 120 && box.height >= 60, label + " scene " + JSON.stringify(box))
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), label + " page")
      for (const region of await page.locator(".scroll").all()) {
        assert.ok(await region.evaluate(n => n.scrollWidth <= n.clientWidth), label + " table")
      }
      if (process.env.MONITOR_SCREENSHOTS) {
        await page.screenshot({path: process.env.MONITOR_SCREENSHOTS + "/" + label + ".png", fullPage:true})
      }
    }
  }
}
