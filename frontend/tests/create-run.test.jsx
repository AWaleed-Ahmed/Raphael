import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import { bindCreateRun, createRunModal } from "../src/create-run.js";

function open(options) {
  const { window } = new JSDOM(`<div id="modal-root">${createRunModal(options)}</div>`);
  const root = window.document.querySelector("#modal-root");
  const sent = [];
  bindCreateRun(root, (body) => sent.push(body));
  const fill = (selector, value) => {
    const input = root.querySelector(selector);
    input.value = value;
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
  };
  return { root, sent, fill, submit: root.querySelector("[data-submit-run]") };
}

test("live mode opens empty with placeholders and no sample target", () => {
  const { root, sent, submit } = open();
  for (const selector of ["#new-repo", "#new-sha"]) {
    assert.equal(root.querySelector(selector).value, "");
    assert.ok(root.querySelector(selector).placeholder);
  }
  assert.doesNotMatch(root.innerHTML, /acme-platform|a5d9c13b/);
  assert.equal(submit.disabled, true);
  submit.click();
  assert.deepEqual(sent, []);
});

test("live mode submits only once the repository and commit are both filled in", () => {
  const { sent, fill, submit } = open();
  fill("#new-repo", "octo/shop");
  assert.equal(submit.disabled, true);
  fill("#new-sha", "   ");
  assert.equal(submit.disabled, true);
  fill("#new-sha", " 0123abc ");
  assert.equal(submit.disabled, false);
  fill("#new-repo", "octo");
  assert.equal(submit.disabled, true);
  submit.click();
  assert.deepEqual(sent, []);
  fill("#new-repo", "octo/shop");
  submit.click();
  assert.deepEqual(sent, [{ repository: { owner: "octo", name: "shop" }, commit_sha: "0123abc", target_environment: "staging" }]);
});

test("demo mode keeps the sample target ready to submit", () => {
  const { sent, submit } = open({ demo: true });
  submit.click();
  assert.deepEqual(sent, [{ repository: { owner: "acme-platform", name: "checkout" }, commit_sha: "a5d9c13b2e4f8a77", target_environment: "staging" }]);
});
