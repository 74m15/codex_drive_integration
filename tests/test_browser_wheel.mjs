import assert from "node:assert/strict";
import {test} from "node:test";

import {installWheel} from "../pacfs/browser/wheel.mjs";

const wheelURL = "https://example.test/dist/pacfs-0.1.0-py3-none-any.whl";

test("rejects a successful HTML response before loading micropip", async ({mock}) => {
  mock.method(globalThis, "fetch", async () =>
    new Response("<!doctype html>", {headers: {"Content-Type": "text/html"}}));
  await assert.rejects(installWheel({}, wheelURL),
    /returned HTML instead of the wheel at \/dist\/pacfs-0\.1\.0-py3-none-any\.whl/);
});

test("identifies a missing wheel by URL and HTTP status", async ({mock}) => {
  mock.method(globalThis, "fetch", async () => new Response("Not found", {status: 404}));
  await assert.rejects(installWheel({}, wheelURL), /Could not download the wheel .*\(HTTP 404\)/);
});
