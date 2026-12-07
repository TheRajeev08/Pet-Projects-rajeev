// Real browser contract, using only a disposable profile and synthetic, pinned model roots.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createWorkspaceHome } from "./workspace-fixture.mjs";
import { createRefreshCoordinator, pulsePaths, startCanvasServer } from "../server.mjs";

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(check, label, timeout = 15000) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) { if (await check()) return; await pause(25); }
    throw new Error(`Timed out: ${label}`);
}

async function browser(profile) {
    const binary = process.env.CHROME_BIN || (process.platform === "darwin"
        ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "google-chrome");
    const child = spawn(binary, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
        "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-sync", "about:blank"],
    { stdio: ["ignore", "ignore", "pipe"] });
    let launchError, stderr = "";
    child.on("error", err => { launchError = err; });
    child.stderr.on("data", data => { stderr = (stderr + data).slice(-2000); });
    let socket;
    const close = async () => {
        socket?.close();
        if (child.exitCode !== null || !child.pid) return;
        const exited = once(child, "exit");
        child.kill("SIGTERM");
        await Promise.race([exited, pause(3000)]);
        if (child.exitCode === null) { child.kill("SIGKILL"); await exited; }
    };
    try {
        const portFile = path.join(profile, "DevToolsActivePort");
        await until(() => {
            if (launchError) throw launchError;
            if (child.exitCode !== null) throw new Error(`Chrome exited: ${stderr}`);
            return fs.existsSync(portFile);
        }, "Chrome startup");
        const port = fs.readFileSync(portFile, "utf8").split("\n")[0];
        const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
        socket = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
        await once(socket, "open");
        let next = 0;
        const pending = new Map(), errors = [];
        socket.addEventListener("message", event => {
            const msg = JSON.parse(event.data);
            if (msg.id) {
                const task = pending.get(msg.id);
                pending.delete(msg.id);
                if (msg.error) task.reject(new Error(JSON.stringify(msg.error)));
                else task.resolve(msg.result);
            }
            if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
        });
        const call = (method, params = {}) => new Promise((resolve, reject) => {
            const id = ++next;
            pending.set(id, { resolve, reject });
            socket.send(JSON.stringify({ id, method, params }));
        });
        const evaluate = async expression => {
            const result = await call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
            if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
            return result.result.value;
        };
        await call("Page.enable");
        await call("Runtime.enable");
        return { call, evaluate, errors, close };
    } catch (error) { await close(); throw error; }
}

function auditNodes() {
    const d = document.querySelector("iframe")?.contentDocument || document;
    const root = d.querySelector("#app, #main") || d.body;
    const selector = ".kpi,.workspace-metrics > div,.product-card,.metric-strip .metric,.fact,.stat-card,.billing-counts > div,tbody tr,svg circle,svg rect,.bar-row,.ci-dot";
    return [...root.querySelectorAll(selector)].filter(n => n.getBoundingClientRect().width && n.getBoundingClientRect().height).map((node, i) => {
        node.dataset.auditId = String(i);
        const readOnly = node.dataset.noninteractive;
        const target = node.matches("a,button,[data-account],[data-row-href]") || node.closest("a")
            ? node : node.querySelector(".kpi-value a,dd a,.value a,strong a,a,button");
        return { id: i, kind: node.tagName.toLowerCase(), text: node.textContent.trim().slice(0, 60), readOnly,
            clickable: !!target, href: target?.closest("a")?.getAttribute("href") || target?.getAttribute("href") };
    });
}
const scan = `(${auditNodes.toString()})()`;
const fingerprint = `location.href + "|" + (document.querySelector("iframe")?.contentWindow?.location.href || "")`;

test("synthetic clickability crawl, shareable filters and one-page seller export at 390px / 1440px", { timeout: 900000 }, async t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "pulse-clickability-"));
    let chrome, server;
    t.after(async () => { await chrome?.close(); await server?.close(); fs.rmSync(dir, { recursive: true, force: true }); });
    const home = path.join(dir, "home");
    // Cover populated, stale, zero, long-name and missing records without a live-data fallback.
    createWorkspaceHome(home, { indices: [0, 1, 7, 49, 58, 63] });
    const paths = pulsePaths(home);
    server = await startCanvasServer({ paths, refresh: createRefreshCoordinator({ modelPath: paths.model,
        launch: async () => { throw new Error("Live refresh prohibited in synthetic audit"); } }) });
    chrome = await browser(path.join(dir, "chrome"));
    const ready = async () => until(() => chrome.evaluate(`(() => {
        const d = document.querySelector("iframe")?.contentDocument || document;
        return !!d?.querySelector("h1,h2") && !d.querySelector(".loading") &&
            !document.querySelector("[data-source-results]")?.textContent.includes("Loading source rows") &&
            !document.body.textContent.includes("Loading seller brief");
    })()`), "rendered synthetic route");
    const go = async route => {
        await chrome.call("Page.navigate", { url: server.url + route });
        await until(() => chrome.evaluate(`location.hash.split("?")[0] === ${JSON.stringify(route.split("?")[0])} && document.readyState === "complete"`), route);
        try { await ready(); }
        catch (error) {
            throw new Error(`${route}: ${error.message}; ${JSON.stringify(chrome.errors)}; ` +
                await chrome.evaluate(`(document.querySelector("iframe")?.contentDocument || document).body.innerText.slice(0, 1500)`));
        }
        await chrome.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
    };
    const routes = ["#/overview", "#/signals", "#/top50", "#/recommendations", "#/consumption", "#/impact", "#/ghe", "#/ghas", "#/pipeline",
        "#/data", "#/data?feed=seller.invoices&aid=synthetic-0", "#/copilot", "#/copilot/desk",
        ...["summary", "copilot", "commercial", "products", "security", "success", "activity", "contacts", "stack"]
            .map(tab => `#/account360/${tab}/account/synthetic-0`)].filter(route => !process.env.PULSE_AUDIT_ROUTE || route === process.env.PULSE_AUDIT_ROUTE);
    for (const width of [1440, 390]) {
        await chrome.call("Emulation.setDeviceMetricsOverride", { width, height: 1000, deviceScaleFactor: 1, mobile: false });
        let clicked = 0, readOnly = 0;
        for (const route of routes) {
            await go(route);
            const dimensions = await chrome.evaluate(`({ viewport: innerWidth, scroll: document.documentElement.scrollWidth,
                embedded: document.querySelector("iframe") ? { viewport: document.querySelector("iframe").contentWindow.innerWidth,
                scroll: document.querySelector("iframe").contentDocument.documentElement.scrollWidth } : null })`);
            assert.ok(dimensions.scroll <= dimensions.viewport + 1, `${width} ${route}: document overflow ${JSON.stringify(dimensions)} ` +
                (dimensions.scroll > dimensions.viewport + 1 ? JSON.stringify(await chrome.evaluate(`([...document.querySelectorAll("body *")]
                    .filter(e => e.getBoundingClientRect().right > innerWidth + 1 || e.scrollWidth > e.clientWidth + 1).slice(0, 12).map(e => [e.tagName,e.className,e.getBoundingClientRect().width,e.scrollWidth,e.clientWidth]))`)) : ""));
            if (dimensions.embedded) assert.ok(dimensions.embedded.scroll <= dimensions.embedded.viewport + 1,
                `${width} ${route}: iframe overflow ${JSON.stringify(dimensions)} ` + (dimensions.embedded.scroll > dimensions.embedded.viewport + 1
                    ? JSON.stringify(await chrome.evaluate(`(() => { const d = document.querySelector("iframe").contentDocument; return [...d.querySelectorAll("*")]
                        .filter(e => e.getBoundingClientRect().right > d.defaultView.innerWidth + 1).slice(0, 12).map(e => [e.tagName,e.className,e.getBoundingClientRect().width]); })()`)) : ""));
            const nodes = await chrome.evaluate(scan);
            for (const node of nodes) {
                assert.ok(node.readOnly || node.clickable, `${width} ${route}: inert ${JSON.stringify(node)}`);
                if (node.readOnly) { readOnly++; continue; }
                await chrome.evaluate(scan);
                const before = await chrome.evaluate(fingerprint);
                await chrome.evaluate(`(() => {
                    const d = document.querySelector("iframe")?.contentDocument || document;
                    const node = d.querySelector('[data-audit-id="${node.id}"]');
                    if (!node) throw new Error("Audit target disappeared");
                    const target = node.matches("a,button,[data-account],[data-row-href]") || node.closest("a") ? node
                        : node.querySelector(".kpi-value a,dd a,.value a,strong a,a,button");
                    target.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: d.defaultView }));
                })()`);
                await pause(40);
                const after = await chrome.evaluate(fingerprint);
                assert.ok(before !== after || (node.href && new URL(node.href, server.url + route).href === before.split("|")[0]),
                    `${width} ${route}: click had no drill-down ${JSON.stringify(node)}`);
                clicked++;
                // A fresh route prevents hidden state from making a later click pass accidentally.
                await go(route);
            }
            assert.deepEqual(chrome.errors, [], `${width} ${route}: browser exceptions`);
        }
        t.diagnostic(`${width}px: ${routes.length} routes; ${clicked} actual metric/row/point clicks; ${readOnly} explicitly read-only observations`);
    }
    await go("#/signals");
    const selection = await chrome.evaluate(`(() => {
        const el = document.querySelector('[data-signal-filter="priority"]');
        el.value = "Notify"; el.dispatchEvent(new Event("change", { bubbles: true })); return location.hash;
    })()`);
    assert.match(selection, /signal.priority=Notify/);
    await chrome.call("Page.reload");
    await ready();
    assert.equal(await chrome.evaluate(`document.querySelector('[data-signal-filter="priority"]').value`), "Notify");
    await go("#/copilot/desk?desk.q=Synthetic");
    assert.equal(await chrome.evaluate(`document.querySelector("iframe").contentWindow.location.hash.includes("q=Synthetic")`), true);
    await go("#/data?feed=attributes&field=renewing_90");
    assert.ok(await chrome.evaluate(`document.querySelector("[data-source-results]").textContent.includes("Stored") || !!document.querySelector(".evidence-row")`));
    await chrome.call("Page.navigate", { url: server.url + "meeting-prep?account=synthetic-0" });
    await ready();
    const pdf = await chrome.call("Page.printToPDF", { printBackground: true, preferCSSPageSize: true });
    const pages = Buffer.from(pdf.data, "base64").toString("latin1").match(/\/Type\s*\/Page\b/g) || [];
    assert.equal(pages.length, 1, "meeting-prep export must fit one A4 page");
    assert.deepEqual(chrome.errors, []);
});
