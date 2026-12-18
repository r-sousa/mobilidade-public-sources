import test from "node:test";
import assert from "node:assert/strict";
import worker from "./oidc-worker.mjs";
const enc=new TextEncoder();
const repo="r-sousa/mobilidade-public-sources",ref="refs/heads/bicsp-cloudflare-probe-20261218";
const kp=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
const jwk=await crypto.subtle.exportKey("jwk",kp.publicKey);jwk.kid="test";jwk.alg="RS256";jwk.use="sig";
const b64=x=>Buffer.from(x).toString("base64url");
async function token(changes={}){
 const now=Math.floor(Date.now()/1000);
 const p={iss:"https://token.actions.githubusercontent.com",aud:"urn:mn:bicsp:cloudflare:probe:20261218",repository:repo,repository_id:"1378959222",repository_owner_id:"54295669",ref,workflow_ref:repo+"/.github/workflows/mn-bicsp-cloudflare-probe.yml@"+ref,event_name:"push",run_attempt:"1",iat:now,nbf:now,exp:now+300,...changes};
 const msg=b64(JSON.stringify({alg:"RS256",kid:"test"}))+"."+b64(JSON.stringify(p));
 return msg+"."+b64(new Uint8Array(await crypto.subtle.sign("RSASSA-PKCS1-v1_5",kp.privateKey,enc.encode(msg))));
}
const request=t=>new Request("https://example.test/probe",{method:"POST",headers:{Authorization:"Bearer "+t}});
test("deny foreign repository and workflow without subrequest",async()=>{
 const original=globalThis.fetch; globalThis.fetch=()=>{throw new Error("unexpected fetch")};
 try{assert.equal((await worker.fetch(request(await token({repository_id:"999"})))).status,401);
 assert.equal((await worker.fetch(request(await token({workflow_ref:"foreign"})))).status,401);
 assert.equal((await worker.fetch(request(await token({event_name:"pull_request"})))).status,401);}
 finally{globalThis.fetch=original;}
});
test("verify real signature against trusted key and request one fixed official source",async()=>{
 const original=globalThis.fetch;let calls=[];
 globalThis.fetch=async (url,opts)=>{
  calls.push(url);assert.equal(opts.headers?.Authorization,undefined);
  if(url.endsWith("/.well-known/jwks"))return Response.json({keys:[jwk]});
  assert.match(url,/^https:\/\/bicsp\.min-saude\.pt\/pt\/biufs\//);assert.equal(opts.cache,"no-store");
  return new Response('{"d":[]}',{headers:{"Content-Type":"application/json",Date:new Date().toUTCString()}});
 };
 try{const r=await worker.fetch(request(await token()));const d=await r.json();assert.equal(r.status,200);assert.equal(d.result,"candidate");assert.equal(calls.length,2);assert.equal(d.body,undefined);}
 finally{globalThis.fetch=original;}
});
test("deny forged signature without contacting origin",async()=>{
 const original=globalThis.fetch;let calls=0;
 globalThis.fetch=async()=>{calls++;return Response.json({keys:[jwk]});};
 try{let t=await token();t=t.slice(0,t.lastIndexOf(".")+1)+b64(new Uint8Array(256));assert.equal((await worker.fetch(request(t))).status,401);assert.equal(calls,1);}
 finally{globalThis.fetch=original;}
});
