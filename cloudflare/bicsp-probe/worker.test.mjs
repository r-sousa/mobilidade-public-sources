import test from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.mjs";
const token="test-only-not-a-real-secret-123456";
const env={MN_BICSP_PROBE_TOKEN:token};
const url="https://example.test/probe";
const req=(headers={},suffix="")=>new Request(url+suffix,{method:"POST",headers});
test("rejects absent, wrong, and unset auth before contacting source", async()=>{
  const orig=globalThis.fetch; globalThis.fetch=()=>{throw new Error("unexpected fetch")};
  try{
    assert.equal((await worker.fetch(req(),env)).status,401);
    assert.equal((await worker.fetch(req({Authorization:"Bearer wrong"}),env)).status,401);
    assert.equal((await worker.fetch(req({Authorization:"Bearer "+token}),{})).status,401);
    assert.equal((await worker.fetch(req({Authorization:"Bearer "+token},"?url=https://other.example"),env)).status,404);
  }finally{globalThis.fetch=orig;}
});
test("authenticated fixed target returns metadata and hash, not the original body",async()=>{
  const orig=globalThis.fetch; let calls=0;
  globalThis.fetch=async (target,options)=>{
    calls++;assert.match(target,/^https:\/\/bicsp\.min-saude\.pt\/pt\/biufs\//);
    assert.equal(options.cache,"no-store");assert.equal(options.redirect,"manual");
    assert.equal(options.headers.Authorization,undefined);assert.equal(options.headers.Cookie,undefined);
    return new Response('{"d":[]}',{headers:{"Content-Type":"application/json","Date":new Date().toUTCString()}});
  };
  try{
    const r=await worker.fetch(req({Authorization:"Bearer "+token}),env);
    const d=await r.json();assert.equal(calls,1);assert.equal(d.result,"candidate");
    assert.equal(d.upstream_http_status,200);assert.match(d.source_sha256,/^[a-f0-9]{64}$/);assert.equal(d.body,undefined);
  }finally{globalThis.fetch=orig;}
});
test("one origin error is reported without retry",async()=>{
  const orig=globalThis.fetch;let calls=0;
  globalThis.fetch=async()=>{calls++;return new Response("denied",{status:403});};
  try{const r=await worker.fetch(req({Authorization:"Bearer "+token}),env);const d=await r.json();assert.equal(calls,1);assert.equal(d.upstream_http_status,403);assert.equal(d.result,"origin_not_validated");}finally{globalThis.fetch=orig;}
});
