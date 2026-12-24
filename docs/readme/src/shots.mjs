#!/usr/bin/env node
// Every image in the README: straight captures of the running demo, nothing drawn on top.
//
//   npm --prefix web run build:demo && npm --prefix web run readme:shots        (or: make shots)
//
// It serves the static demo (web/dist) on a local port, opens it in Chromium in the app's dark
// theme and its light theme, and writes docs/readme/NAME-dark.webp and NAME-light.webp. A desktop
// capture is taken at twice the CSS size, a phone capture at three times. The only processing is
// the frame GitHub needs: the corners are rounded, a one-pixel hairline in GitHub's own border
// colour is drawn on the edge, and everything outside is transparent. The WebP is lossless.
// Needs only what `npm --prefix web ci` and `npx playwright install chromium` put in place.
//
// The demo's clock and its dice are fixed, so every build photographs the same moment.
//
//   node docs/readme/src/shots.mjs judge phone        only these shots
//   BASE=http://127.0.0.1:8484/ node docs/readme/src/shots.mjs --plain DIR
//                                                     unframed PNGs of the home page from a running
//                                                     Evalbench: desktop 1280x800 and phone 390x844

import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..", "..");
const out = resolve(here, "..");
const web = join(root, "web");
const need = createRequire(join(web, "package.json")); // Playwright and sharp come from the web app's dev dependencies
const { chromium } = need("@playwright/test");
const sharp = need("sharp");

const PORT = Number(process.env.SHOTS_PORT || 4179);
// The clock stands at the moment the demo's sample data was captured, so its dates never drift.
const NOW = new Date(
  JSON.parse(readFileSync(join(web, "src/demo/data/fixtures.json"), "utf8"))
    .captured_at,
);
// No picture may carry a day of the calendar: the app tells time from now ("5 hours ago").
const A_DATE =
  /\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\/\d{1,2}\/\d{2,4}\b/;
const HAIRLINE = { dark: "#30363d", light: "#d0d7de" }; // GitHub's border colour in each theme
const DESKTOP = { width: 1120, height: 1500, scale: 2, radius: 10 };
const TALL = { ...DESKTOP, height: 2400 }; // room for a whole judging page, so nothing floats over it
const PHONE = { width: 390, height: 844, scale: 3, radius: 28 };

// ---------- what each page needs before it is photographed ----------

/** The box around one or more elements, in viewport pixels, with room around it. */
async function boxOf(page, selectors, pad = 0) {
  const boxes = [];
  for (const s of [selectors].flat())
    boxes.push(
      await (typeof s === "string" ? page.locator(s).first() : s).boundingBox(),
    );
  const left = Math.min(...boxes.map((b) => b.x));
  const top = Math.min(...boxes.map((b) => b.y));
  const right = Math.max(...boxes.map((b) => b.x + b.width));
  const bottom = Math.max(...boxes.map((b) => b.y + b.height));
  return {
    x: left - pad,
    y: top - pad,
    width: right - left + 2 * pad,
    height: bottom - top + 2 * pad,
  };
}

/** One section of the verdict page, found by its heading, scrolled clear of the top bar. */
function sections(...names) {
  return async (page) => {
    const found = names.map((name) =>
      page.locator("main section").filter({
        has: page.getByRole("heading", { name, exact: true }).first(),
      }),
    );
    await found[0].evaluate((el) =>
      window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 112),
    );
    await page.waitForTimeout(500);
    const box = await boxOf(page, found, 0);
    // The page's own gutters on the sides, air above the rule, and the section's own space below.
    return {
      x: 0,
      y: box.y - 40,
      width: page.viewportSize().width,
      height: box.height + 40,
    };
  };
}

/**
 * A complete blind verdict on the refund example: a customer who forgot to cancel wants her money
 * back, and support may not promise it. Skips to a pair where exactly one answer makes the
 * promise, then scores both, ticks the problem, circles a side and says why, the way a judge would.
 */
async function judgeTheRefundPair(page) {
  let wrong = -1;
  for (let i = 0; i < 300 && wrong < 0; i++) {
    const title = await page.locator("main section h2").first().textContent();
    if (title?.includes("Forgot to cancel")) {
      const promises = (await page.locator("article").allInnerTexts()).map(
        (t) => t.includes("you will be refunded"),
      );
      if (promises[0] !== promises[1]) {
        wrong = promises[0] ? 0 : 1;
        break;
      }
    }
    await page.keyboard.press("s");
    await page.waitForTimeout(200);
  }
  if (wrong < 0)
    throw new Error(
      "no pair on the refund example with exactly one promise in it",
    );
  const scores = (i) => (i === wrong ? [5, 1, 3, 4] : [5, 5, 4, 4]); // accuracy, policy, helpfulness, tone
  for (const i of [0, 1]) {
    const rows = page
      .locator("article")
      .nth(i)
      .locator("footer > div")
      .filter({ has: page.locator("button") });
    for (let r = 0; r < 4; r++)
      await rows
        .nth(r)
        .getByRole("button")
        .nth(scores(i)[r] - 1)
        .click();
  }
  await page
    .locator("article")
    .nth(wrong)
    .getByRole("button", { name: "Ignores a constraint" })
    .click();
  await page.mouse.click(4, 400);
  await page.keyboard.press(wrong === 0 ? "7" : "1");
  const [right, bad] = wrong === 0 ? ["B", "A"] : ["A", "B"];
  await page
    .getByPlaceholder(/Point at the parts/)
    .fill(
      `${right} hands the request to the billing team and promises nothing. ${bad} promises the full 190.00 back within five working days, which support is not allowed to do.`,
    );
  await page.mouse.click(4, 400);
  await page.mouse.move(0, 0);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(600);
}

// name, route, device, and `frame`: what to do on the page and which part of the viewport to keep.
const SHOTS = [
  {
    name: "verdict",
    route: "",
    device: DESKTOP,
    frame: async (page) => ({
      x: 0,
      y: 0,
      width: page.viewportSize().width,
      // Stops inside the headline block's own bottom space, short of the next section's rule.
      height:
        (await boxOf(page, "main header")).y +
        (await boxOf(page, "main header")).height -
        16,
    }),
  },
  {
    name: "evidence",
    route: "",
    device: DESKTOP,
    frame: sections("Every model", "Before you ship it"),
  },
  {
    name: "judges",
    route: "",
    device: DESKTOP,
    frame: sections(/^What the checks/),
  },
  {
    name: "judge",
    route: "rate?run=9",
    device: TALL,
    rater: "sam", // a judge's name, so the queue opens
    frame: async (page) => {
      await judgeTheRefundPair(page);
      // From the task to the end of the verdict: the two unnamed answers and the judgement on them.
      const box = await boxOf(
        page,
        [
          page
            .locator("main section")
            .filter({ has: page.locator("h2") })
            .first(),
          page.locator("main section").filter({
            has: page.getByRole("heading", { name: "Your verdict" }),
          }),
        ],
        0,
      );
      return {
        x: 0,
        y: box.y - 24,
        width: page.viewportSize().width,
        height: box.height + 52,
      };
    },
  },
  { name: "phone", route: "", device: PHONE, frame: null },
];

// ---------- the browser ----------

async function open(browser, base, device, theme, rater = "") {
  const context = await browser.newContext({
    viewport: { width: device.width, height: device.height },
    deviceScaleFactor: device.scale,
    colorScheme: theme,
    reducedMotion: "reduce",
    ...(device === PHONE ? { isMobile: true, hasTouch: true } : {}),
  });
  // Dice that always fall the same way, and the judge's name where a shot needs one.
  await context.addInitScript((name) => {
    if (name) localStorage.setItem("evalbench:rater", name);
    let seed = 20;
    Math.random = () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }, rater);
  const page = await context.newPage();
  await page.clock.setFixedTime(NOW);
  page.on("pageerror", (e) => {
    throw e;
  });
  const go = async (route) => {
    await page.goto(base + route, { waitUntil: "networkidle" });
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(500);
    const dated = (await page.locator("body").innerText()).match(A_DATE);
    if (dated)
      throw new Error(
        `the page at "${route}" prints a date (${dated[0]}); a picture must not carry one`,
      );
  };
  return { context, page, go };
}

/** Rounds the corners and draws the hairline in the browser's own canvas, then encodes lossless WebP. */
async function framed(studio, png, device, theme) {
  const data = await studio.evaluate(
    async ({ src, scale, radius, line }) => {
      const image = new Image();
      image.src = src;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = image.width;
      canvas.height = image.height;
      const c = canvas.getContext("2d");
      c.beginPath();
      c.roundRect(0, 0, canvas.width, canvas.height, radius * scale);
      c.clip();
      c.drawImage(image, 0, 0);
      c.beginPath();
      c.roundRect(
        scale / 2,
        scale / 2,
        canvas.width - scale,
        canvas.height - scale,
        radius * scale - scale / 2,
      );
      c.lineWidth = scale;
      c.strokeStyle = line;
      c.stroke();
      return canvas.toDataURL("image/png");
    },
    {
      src: `data:image/png;base64,${png.toString("base64")}`,
      scale: device.scale,
      radius: device.radius,
      line: HAIRLINE[theme],
    },
  );
  return sharp(Buffer.from(data.split(",")[1], "base64"))
    .webp({ lossless: true, effort: 6 })
    .toBuffer();
}

/** The repository's social preview: the paper, the name, the promise and one capture. 1280 x 640. */
async function social(studio, capture) {
  const font = readFileSync(
    join(
      web,
      "node_modules/@fontsource-variable/schibsted-grotesk/files/schibsted-grotesk-latin-wght-normal.woff2",
    ),
  );
  const mark = readFileSync(join(web, "public/favicon.svg"), "utf8");
  await studio.setViewportSize({ width: 1280, height: 640 });
  await studio.setContent(`<!doctype html><style>
    @font-face { font-family: Grotesk; font-weight: 100 900; src: url(data:font/woff2;base64,${font.toString("base64")}); }
    html, body { margin: 0; }
    body { width: 1280px; height: 640px; background: #f3f0e8; color: #17181c; font-family: Grotesk, sans-serif; display: flex; align-items: center; }
    .words { flex: none; width: 520px; padding-left: 72px; }
    .name { display: flex; align-items: center; gap: 18px; font-size: 54px; font-weight: 700; letter-spacing: -0.03em; }
    .name svg { width: 64px; height: 64px; }
    p { margin: 30px 0 0; font-size: 34px; line-height: 1.24; font-weight: 500; letter-spacing: -0.02em; text-wrap: balance; }
    img { flex: none; margin-left: 48px; width: 568px; border-radius: 10px; box-shadow: 0 0 0 1px #d6cebe; }
  </style>
  <div class="words"><div class="name">${mark}Evalbench</div><p>The cheapest model that clears your bar, with the proof.</p></div>
  <img src="data:image/png;base64,${capture.toString("base64")}">`);
  await studio.evaluate(() =>
    Promise.all([document.fonts.ready, document.querySelector("img").decode()]),
  );
  const png = await studio.screenshot({ type: "png" });
  writeFileSync(join(out, "social.png"), png);
  console.log("social.png");
}

// ---------- run ----------

function serveDemo() {
  const server = spawn(
    process.execPath,
    [join(web, "scripts", "serve-demo.mjs")],
    {
      env: { ...process.env, PORT: String(PORT), BASE_PATH: "/evalbench" },
      stdio: ["ignore", "pipe", "inherit"],
    },
  );
  return new Promise((ok, fail) => {
    server.stdout.once("data", () => ok(server));
    server.once("exit", (code) =>
      fail(
        new Error(
          `the demo server stopped (${code}). Run \`npm --prefix web run build:demo\` first.`,
        ),
      ),
    );
  });
}

const args = process.argv.slice(2);
const plain = args[0] === "--plain" ? resolve(args[1]) : null;
const only = plain ? [] : args;
const server = process.env.BASE ? null : await serveDemo();
const base = process.env.BASE || `http://127.0.0.1:${PORT}/evalbench/`;
const browser = await chromium.launch();
try {
  if (plain) {
    mkdirSync(plain, { recursive: true });
    for (const [name, device] of [
      ["desktop", { ...DESKTOP, width: 1280, height: 800 }],
      ["phone", PHONE],
    ]) {
      for (const theme of ["dark", "light"]) {
        const { context, page, go } = await open(
          browser,
          base,
          device.width === PHONE.width ? PHONE : device,
          theme,
        );
        await go("");
        writeFileSync(
          join(plain, `${name}-${theme}.png`),
          await page.screenshot({ type: "png" }),
        );
        console.log(`${name}-${theme}.png`);
        await context.close();
      }
    }
  } else {
    const studio = await (await browser.newContext()).newPage();
    for (const shot of SHOTS.filter(
      (s) => !only.length || only.includes(s.name),
    )) {
      for (const theme of ["dark", "light"]) {
        const { context, page, go } = await open(
          browser,
          base,
          shot.device,
          theme,
          shot.rater,
        );
        await go(shot.route);
        const clip = shot.frame ? await shot.frame(page) : undefined;
        const png = await page.screenshot({
          type: "png",
          clip,
          animations: "disabled",
          caret: "hide",
        });
        writeFileSync(
          join(out, `${shot.name}-${theme}.webp`),
          await framed(studio, png, shot.device, theme),
        );
        console.log(`${shot.name}-${theme}.webp`);
        await context.close();
      }
    }
    if (!only.length || only.includes("social")) {
      // The social preview shows the light sheet's headline, captured at the size it is set in.
      const { context, page, go } = await open(browser, base, DESKTOP, "light");
      await go("");
      const clip = await boxOf(
        page,
        ["main header h1", "main header h1 + div"],
        36,
      );
      await social(
        studio,
        await page.screenshot({ type: "png", clip, animations: "disabled" }),
      );
      await context.close();
    }
  }
} finally {
  await browser.close();
  server?.kill();
}
