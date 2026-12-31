import { spawn } from "node:child_process";
import { mkdtemp, rm, mkdir } from "node:fs/promises";
import { once } from "node:events";
import { chromium } from "../src/demo/app/playground/node_modules/playwright/index.mjs";
import { createServer } from "node:http";
import { WebSocketServer } from "../src/demo/app/playground/node_modules/ws/wrapper.mjs";
import { strict as assert } from "node:assert";
import { writeFile } from "node:fs/promises";
import { setTimeout as wait } from "node:timers/promises";
const report = {
  fixture: true,
  injectedAudioSuspend: "minimize after 3200 ms",
  connections: 0,
  frames: [],
  events: [],
  errors: [],
};
const server = createServer((req, res) => {
  res.setHeader("content-type", "application/json");
  res.end(JSON.stringify({ status: "ready", frames: 0, data: [] }));
});
const ws = new WebSocketServer({ server });
ws.on("connection", (socket) => {
  report.connections++;
  socket.on("message", (data) => {
    const m = JSON.parse(data);
    if (m.type === "session.init")
      socket.send(
        JSON.stringify({
          type: "session.created",
          session_id: "local-fake",
          session_config: {},
        }),
      );
    if (m.type === "input.append") {
      const f = Buffer.from(m.input.video_frames?.[0] || "", "base64");
      const a = Buffer.from(
        m.input.audio_base64 || m.input.audio || "",
        "base64",
      );
      report.frames.push({
        time: Date.now(),
        audio: a.length,
        fmt: f[0],
        size: f[0] === 137 ? [f.readUInt32BE(16), f.readUInt32BE(20)] : null,
      });
      socket.send(
        JSON.stringify({
          type: "response.unit.committed",
          input_id: m.input.input_id,
          unit_index: report.frames.length - 1,
        }),
      );
    }
    if (m.type === "session.close") socket.close(1000);
  });
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const reserve = createServer();
reserve.listen(0, "127.0.0.1");
await once(reserve, "listening");
const port = reserve.address().port;
reserve.close();
await once(reserve, "close");
const web = spawn(
  process.execPath,
  ["serve.mjs", String(port), String(server.address().port)],
  {
    cwd: new URL(".", import.meta.url),
    env: {
      ...process.env,
      OMNI_WEB_PORT: String(port),
      OMNI_GATEWAY_PORT: String(server.address().port),
    },
  },
);
const baseline = process.argv.includes("--baseline");
const path = (name) =>
  new URL("../.runtime/validation/" + name, import.meta.url).pathname;
await mkdir(path(""), { recursive: true });
await mkdir(new URL("validation/", import.meta.url), {recursive:true});
const dir = await mkdtemp(path("test-profile-"));
const proc = spawn(
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  [
    "--headless=new",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-sync",
    "--mute-audio",
    "--disable-extensions",
    "--use-fake-ui-for-media-stream",
    "--use-fake-device-for-media-stream",
    "--remote-debugging-port=0",
    "--user-data-dir=" + dir,
    "about:blank",
  ],
  { stdio: ["ignore", "ignore", "pipe"] },
);
try {
  const url = await new Promise((r, j) => {
    proc.stderr.on("data", (s) => {
      const m = String(s).match(/ws:\/\/127[^\s]*/);
      if (m) r(m[0]);
    });
    proc.on("exit", j);
  });
  const b = await chromium.connectOverCDP(url, { noDefaults: true });
  const c = b.contexts()[0];
  const p = c.pages()[0];
  p.setDefaultTimeout(5500);
  p.on("pageerror", (e) => report.errors.push(e.message));
  await p.setViewportSize({ width: 1440, height: 900 });
  const button = (name) => p.getByRole("button", { name, exact: true }).first();
  const d = await c.newCDPSession(p);
  await p.addInitScript(() => {
    window.contexts = [];
    window.life = [];
    for (const k of ["visibilitychange", "freeze", "resume", "pagehide"])
      window.addEventListener(
        k,
        () => life.push(k + " " + document.visibilityState),
        true,
      );
    window.AudioContext = class extends AudioContext {
      constructor(...args) {
        super(...args);
        contexts.push(this);
      }
    };
    const calls = (globalThis.testMedia = {
      started: 0,
      stopped: 0,
      gains: [],
      screen: 0,
      tracks: [],
    });
    const proto = AudioBufferSourceNode.prototype;
    const start = proto.start,
      stop = proto.stop;
    proto.start = function (...args) {
      if (this.buffer?.duration > 0.5) calls.started++;
      return start.apply(this, args);
    };
    proto.stop = function (...args) {
      if (this.buffer?.duration > 0.5) calls.stopped++;
      return stop.apply(this, args);
    };
    const target = AudioParam.prototype.setTargetAtTime;
    AudioParam.prototype.setTargetAtTime = function (v, ...args) {
      calls.gains.push(v);
      return target.call(this, v, ...args);
    };
    const devices = navigator.mediaDevices;
    if (!devices) return;
    const get = devices.getUserMedia.bind(devices);
    devices.getUserMedia = async (constraints) => {
      const stream = await get(constraints);
      calls.tracks.push(...stream.getTracks());
      return stream;
    };
    // Never call the operating system's screen picker in the test.
    devices.getDisplayMedia = async () => {
      calls.screen++;
      const canvas = document.createElement("canvas");
      canvas.width = 1280;
      canvas.height = 720;
      const g = canvas.getContext("2d");
      const draw = () => {
        g.fillStyle = "#2c6068";
        g.fillRect(0, 0, 1280, 720);
        g.fillStyle = "#f4fcfc";
        g.font = "48px sans-serif";
        g.fillText("本机共享屏幕测试", 480, 360);
        g.fillRect(Math.floor(performance.now() / 10) % 1100, 420, 160, 4);
      };
      draw();
      setInterval(draw, 34);
      const stream = canvas.captureStream(30);
      calls.tracks.push(...stream.getTracks());
      return stream;
    };
  });

  await p.goto("http://127.0.0.1:" + port + "/");
  if (await button("切换浅色").isVisible()) await button("切换浅色").click();
  await button("选择画面来源").click();
  await p.getByRole("menuitemradio", { name: "共享屏幕" }).click();
  await p.locator(".cb-video.on").waitFor();
  await p.locator(".desk-start-button").click();
  for (let i = 0; i < 50 && !report.frames.length; i++) await wait(200);
  assert(report.frames.length > 0);
  const snap = async (name) => p.screenshot({ path: path(name + ".png") });
  const q = await c.newPage();
  const { windowId } = await d.send("Browser.getWindowForTarget");
  const move = (state) =>
    d.send("Browser.setWindowBounds", {
      windowId,
      bounds: { windowState: state },
    });
  for (const mode of ["tab", "minimize"]) {
    const n = report.frames.length;
    if (mode === "tab") await q.bringToFront();
    else await move("minimized");
    await p.waitForFunction(() => document.hidden, null, { polling: 100 });
    await wait(3200);
    const delta = report.frames.length - n;
    if (mode === "minimize")
      await p.evaluate(() =>
        Promise.all(
          contexts.filter((x) => x.state === "running").map((x) => x.suspend()),
        ),
      );
    if (mode === "tab") await p.bringToFront();
    else await move("normal");
    await wait(1650);
    const states = await p.evaluate(() => contexts.map((x) => x.state));
    report.events.push({
      mode,
      backgroundFrames: delta,
      states,
      after: report.frames.length - n - delta,
    });
    console.log(report.events.at(-1));
    assert(delta >= 2);
    if (!baseline) {
      assert(!states.includes("suspended"));
      assert(report.frames.length > n + delta);
    }
  }
  report.life = await p.evaluate(() => life);
  if (!baseline) {
    await button("框选精读").click();
    const r = await p.locator(".picker-map").boundingBox();
    await p.mouse.move(r.x + r.width * 0.75, r.y + r.height * 0.75);
    await p.mouse.down();
    await p.mouse.move(r.x + r.width * 0.25, r.y + r.height * 0.25, {
      steps: 6,
    });
    await p.mouse.up();
    await snap("focus-picker");
    await button("开始精读").click();
    await wait(1450);
    await snap("focus-live");
    const f = report.frames.at(-1);
    assert(
      f.size && Math.abs(f.size[0] - 640) < 5 && Math.abs(f.size[1] - 360) < 5,
    );
    await button("重选区域").click();
    await p.keyboard.press("Escape");
    await button("恢复全屏").click();
    await wait(1450);
    assert.equal(report.frames.at(-1).fmt, 255);
    await button("切换深色").click();
    await button("框选精读").click();
    await snap("focus-dark");
    await p.keyboard.press("Escape");
    await button("实时性能").click();
    await p.locator(".call-events summary").click();
    await snap("focus-events");
    assert.match(await p.locator(".call-events").innerText(), /已恢复/);
    await p.keyboard.press("Escape");
    await d.send("DOM.enable");
    await d.send("CSS.enable");
    const { root } = await d.send("DOM.getDocument");
    const { nodeId } = await d.send("DOM.querySelector", {
      nodeId: root.nodeId,
      selector: ".screen-focus button",
    });
    report.fonts = (
      await d.send("CSS.getPlatformFontsForNode", { nodeId })
    ).fonts;
  }
  assert.equal(report.connections, 1);
  assert(report.frames.every((f) => f.audio === 64000));
  assert.deepEqual(report.errors, []);
  await button("挂断通话").click();
  await wait(300);
  report.ok = true;
  await b.close();
} finally {
  web.kill();
  for (const sock of ws.clients) sock.terminate();
  ws.close();
  server.closeAllConnections();
  server.close();
  await writeFile(
    new URL(
      "validation/background-" + (baseline ? "before" : "after") + ".json",
      import.meta.url,
    ),
    JSON.stringify(report, null, 2),
  );
  if (proc.exitCode == null) {
    proc.kill();
    await once(proc, "exit");
  }
  await rm(dir, { recursive: true, force: true, maxRetries: 3 });
}
