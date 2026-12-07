import assert from "node:assert/strict";
import { test } from "node:test";

import { checkListen, isIPv4, previewHost } from "./network.ts";

test("previewHost follows the same rules as the backend", () => {
  assert.equal(previewHost("", "192.168.56.20"), "192.168.56.20");
  assert.equal(previewHost("0.0.0.0", null), "VM-IP");
  assert.equal(previewHost("127.0.0.1", "192.168.56.20"), "localhost");
  assert.equal(previewHost("127.1.2.3", null), "127.1.2.3");
  assert.equal(previewHost(" 10.0.0.5 ", null), "10.0.0.5");
});

test("previewHost falls back when the detected host ip is unusable", () => {
  assert.equal(previewHost("0.0.0.0", "127.0.0.1"), "VM-IP");
  assert.equal(previewHost("0.0.0.0", "0.0.0.0"), "VM-IP");
});

test("previewHost returns null for anything that is not a plain IPv4", () => {
  for (const bad of ["010.0.0.1", "::1", "1.2.3", "256.1.1.1", "1.2.3.4.5", "1.2.3. 4", "+1.2.3.4"]) {
    assert.equal(previewHost(bad, null), null, bad);
  }
});

test("isIPv4 accepts only four decimal parts", () => {
  assert.equal(isIPv4("0.0.0.0"), true);
  assert.equal(isIPv4("255.255.255.255"), true);
  assert.equal(isIPv4("1.2.3"), false);
  assert.equal(isIPv4("1.2.3.04"), false);
});

test("checkListen flags what cannot work", () => {
  assert.equal(checkListen("192.168.56.20", "192.168.56.20"), null);
  assert.equal(checkListen("10.0.0.5", "192.168.56.20"), "otherIp");
  assert.equal(checkListen("10.0.0.5", null), "otherIp");
  assert.equal(checkListen("0.0.0.0", null), null);
  assert.equal(checkListen("127.0.0.1", null), null);
  assert.equal(checkListen("127.1.2.3", "192.168.56.20"), null);
  assert.equal(checkListen("", null), null);
  assert.equal(checkListen("  ", null), null);
  assert.equal(checkListen("010.0.0.1", "192.168.56.20"), "invalid");
  assert.equal(checkListen("::1", null), "invalid");
});
