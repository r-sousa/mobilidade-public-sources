// Fixed-source, metadata-only diagnostic. No production website bindings or arbitrary URL input.
const SOURCE = "https://bicsp.min-saude.pt/pt/biufs/1/811/10038/1170871/_vti_bin/SPMS.BICSP.SharePoint/biufs.svc/addresses/UF/1170871";
const LIMIT = 131072;
const json = (obj, status = 200) => Response.json(obj, {status, headers:{"Cache-Control":"no-store, no-transform","X-Content-Type-Options":"nosniff"}});
async function boundedBody(response) {
  if (!response.body) return new Uint8Array();
  const chunks=[]; let len=0; const reader=response.body.getReader();
  try {
    while(true) {
      const {done,value}=await reader.read();
      if(done)break;
      len+=value.byteLength;
      if(len>LIMIT) { await reader.cancel(); throw new Error("body_limit"); }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const bytes=new Uint8Array(len); let offset=0;
  for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.length;}
  return bytes;
}

const ISSUER="https://token.actions.githubusercontent.com";
const AUD="urn:mn:bicsp:cloudflare:probe:20261218";
const REPO="r-sousa/mobilidade-public-sources";
const REF="refs/heads/bicsp-cloudflare-probe-20261218";
const WORKFLOW=REPO+"/.github/workflows/mn-bicsp-cloudflare-probe.yml@"+REF;
const PINNED_JWK={"e":"AQAB","kid":"38826b17-6a30-5f9b-b169-8beb8202f723","kty":"RSA","n":"5Manmy-zwsk3wEftXNdKFZec4rSWENW4jTGevlvAcU9z3bgLBogQVvqYLtu9baVm2B3rfe5onadobq8po5UakJ0YsTiiEfXWdST7YI2Sdkvv-hOYMcZKYZ4dFvuSO1vQ2DgEkw_OZNiYI1S518MWEcNxnPU5u67zkawAGsLlmXNbOylgVfBRJrG8gj6scr-sBs4LaCa3kg5IuaCHe1pB-nSYHovGV_z0egE83C098FfwO1dNZBWeo4Obhb5Z-ZYFLJcZfngMY0zJnCVNmpHQWOgxfGikh3cwi4MYrFrbB4NTlxbrQ3bL-rGKR5X318veyDlo8Dyz2KWMobT4wB9U1Q"};
const DEADLINE=Date.parse("2026-12-18T18:45:00Z");
function decode(segment) {
  if(!/^[A-Za-z0-9_-]+$/.test(segment))throw new Error("invalid_base64");
  return Uint8Array.from(atob(segment.replace(/-/g,"+").replace(/_/g,"/").padEnd(Math.ceil(segment.length/4)*4,"=")),c=>c.charCodeAt(0));
}
function obj(segment){return JSON.parse(new TextDecoder().decode(decode(segment)));}
async function checkIdentity(req) {
 const auth=req.headers.get("Authorization");
 if(!auth || auth.length>16000 || !auth.startsWith("Bearer "))return "missing_bearer";
 try {
 const parts=auth.slice(7).split(".");
 if(parts.length!==3)return "jwt_format";
 const [head,payload,signature]=parts;
 const h=obj(head), p=obj(payload), now=Date.now()/1000;
 if(h.alg!=="RS256" || typeof h.kid!=="string")return "jose_header";
 if(p.iss!==ISSUER || p.aud!==AUD)return "issuer_audience";
 if(p.repository!==REPO || String(p.repository_id)!=="1378959222" || String(p.repository_owner_id)!=="54295669")return "repository_identity";
 if(p.ref!==REF || p.workflow_ref!==WORKFLOW || p.event_name!=="push" || String(p.run_attempt)!=="1")return "workflow_identity";
 if(!Number.isFinite(p.exp) || !Number.isFinite(p.nbf) || !Number.isFinite(p.iat) || p.exp<=now || p.nbf>now+5 || p.iat>now+5 || p.iat<now-900 || p.exp-p.iat>900)return "token_time";
 const jwk=h.kid===PINNED_JWK.kid ? PINNED_JWK : null;
 if(!jwk)return "pinned_key_not_found";
 const key=await crypto.subtle.importKey("jwk",jwk,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
 return await crypto.subtle.verify("RSASSA-PKCS1-v1_5",key,decode(signature),new TextEncoder().encode(head+"."+payload)) ? "verified" : "signature_invalid";
 }catch(e){return "verification_"+(e?.name||"error");}
}
export default { async fetch(req) {
  const u=new URL(req.url);
  if(u.pathname!=="/probe" || u.search || req.method!=="POST" || Date.now()>DEADLINE)return json({error:"not_found"},404);
  const stage=await checkIdentity(req); if(stage!=="verified")return json({error:"unauthorized",diagnostic_stage:stage},401);
  const started=new Date().toISOString();
  try {
    const upstream=await fetch(SOURCE,{method:"GET",redirect:"manual",cache:"no-store",
      headers:{"Accept":"application/json","Cache-Control":"no-cache, no-store","User-Agent":"Mobilidade-Norte-BICSP-connectivity-diagnostic/1.0"},
      signal:AbortSignal.timeout(25000)});
    const heads={};
    for(const k of ["date","content-type","age","retry-after","cache-control","cf-cache-status"]) heads[k]=upstream.headers.get(k);
    const meta={source_url:SOURCE,started_at:started,retrieved_at:new Date().toISOString(),upstream_http_status:upstream.status,headers:heads};
    if(upstream.status!==200 || !/^application\/json\b/i.test(heads["content-type"]||"")){
      if(upstream.body)await upstream.body.cancel();
      return json({...meta,result:"origin_not_validated"});
    }
    const data=await boundedBody(upstream);
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",data)),b=>b.toString(16).padStart(2,"0")).join("");
    return json({...meta,result:"candidate",bytes:data.length,source_sha256:sha});
  } catch(e) { return json({source_url:SOURCE,started_at:started,retrieved_at:new Date().toISOString(),result:"transport_error",error_type:e?.name||"Error",error_message:String(e?.message||"").slice(0,200)},502); }
}};
