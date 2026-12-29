"use strict";
const $=id=>document.getElementById(id);
const state={run:null,selected:null,config:{gemini_configured:false},busy:false};
const money=n=>n==null?"—":new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2}).format(n/100);
const label=s=>String(s).replaceAll("_"," ").toLowerCase().replace(/\b\w/g,x=>x.toUpperCase());
function el(tag,text,cls){const e=document.createElement(tag);if(text!=null)e.textContent=String(text);if(cls)e.className=cls;return e}
function badge(text,cls){return el("span",text,"badge "+cls)}
function message(text,error=false){$("message").textContent=text;$("message").className=text?"message"+(error?" error":""):"message hidden";}
async function api(path,opts={}){const r=await fetch(path,opts);let d;try{d=await r.json()}catch{throw new Error("Unexpected server response")};if(!r.ok){let msg=d.detail||"Request failed";if(Array.isArray(msg))msg=msg.map(x=>x.msg).join("; ");throw new Error(msg)}return d}
function json(data){return {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}}
async function work(action,onSuccess){if(state.busy)return;state.busy=true;message("Working…");document.querySelectorAll("button").forEach(b=>b.disabled=true);try{const result=await action();onSuccess(result);message("");}catch(err){message(err.message,true)}finally{state.busy=false;document.querySelectorAll("button").forEach(b=>b.disabled=false);renderDetail()}}
function selectRun(run){state.run=run;state.selected=run.findings.find(f=>f.code==="DUPLICATE_CAPTURE")?.id||run.findings[0]?.id||null;try{sessionStorage.setItem("reconpilot_run",run.run_id)}catch{}render()}
const loadDemo=()=>work(()=>api("/api/demo",{method:"POST"}),selectRun);
$("demo").onclick=loadDemo;$("emptyDemo").onclick=loadDemo;
$("uploadForm").onsubmit=e=>{e.preventDefault();const form=new FormData(e.target);work(()=>api("/api/reconcile",{method:"POST",body:form}),selectRun)};
["severity","status","search"].forEach(id=>$(id).addEventListener("input",renderList));
$("deleteRun").onclick=()=>{if(!state.run||!confirm("Delete this local reconciliation run and audit log?"))return;work(()=>api("/api/runs/"+state.run.run_id,{method:"DELETE"}),()=>{state.run=null;state.selected=null;sessionStorage.removeItem("reconpilot_run");render()})};
function render(){const run=state.run;$("empty").classList.toggle("hidden",!!run);$("workspace").classList.toggle("hidden",!run);if(!run)return;
const s=run.summary;$("stats").replaceChildren();
for(const [title,val,sub,attention] of [["Captured volume",money(s.captured_paise),s.payments+" payment rows",false],["Orders matched",s.order_amount_matched+"/"+s.orders,"By captured amount only",false],["Detected exceptions",s.exception_count,"Rows / rules; not unique orders",true],["High severity",s.high_count,"Review first",true],["Approved plans",run.findings.filter(f=>f.status==="APPROVED").length,"Local review only",false]]){
 const card=el("div",null,"stat"+(attention?" attention":""));card.append(el("small",title),el("b",val),el("em",sub));$("stats").append(card)}
$("runInfo").textContent=(run.synthetic?"Bundled synthetic dataset":"Local uploaded dataset")+" · Cutoff "+run.as_of.replace("T"," ").slice(0,16)+" UTC · "+s.settlements_not_due+" settlement(s) not yet due · "+s.refunds+" refund rows";
$("export").href="/api/runs/"+run.run_id+"/export";renderList();renderAudit()}
function renderList(){if(!state.run)return;const sev=$("severity").value, status=$("status").value, q=$("search").value.toLowerCase();
const findings=state.run.findings.filter(f=>(!sev||f.severity===sev)&&(!status||f.status===status)&&(!q||[f.entity,f.code,label(f.code)].some(x=>x.toLowerCase().includes(q))));
$("count").textContent=findings.length+" shown";$("cases").replaceChildren();
if(!findings.some(f=>f.id===state.selected))state.selected=findings[0]?.id||null;
for(const f of findings){const b=el("button",null,"case"+(f.id===state.selected?" selected":""));b.setAttribute("aria-pressed",String(f.id===state.selected));b.append(badge(f.severity,f.severity),document.createTextNode(" "),badge(label(f.status),f.status.toLowerCase()),el("strong",label(f.code)),el("small",f.entity+" · "+money(f.delta_paise)));b.onclick=()=>{state.selected=f.id;renderList()};$("cases").append(b)}
if(!findings.length)$("cases").append(el("p","No exceptions match the filter.","fine"));renderDetail()}
function renderDetail(){const target=$("detail");if(!state.run)return;const f=state.run.findings.find(f=>f.id===state.selected);target.replaceChildren();
if(!f){target.append(el("p","No case selected. Try another filter."));return}
target.append(badge(f.severity,f.severity),document.createTextNode(" "),badge(label(f.status),f.status.toLowerCase()),el("h2",label(f.code)),el("p",f.entity+" · "+f.detail),el("h3","Financial evidence — "+f.metric));
const metrics=el("div",null,"metrics");for(const [title,val] of [["Expected",f.expected_paise],["Observed",f.observed_paise],["Difference",f.delta_paise]]){const m=el("div",null,"metric");m.append(el("small",title),el("b",money(val)));metrics.append(m)}target.append(metrics,el("p","Figures are computed in integer paise; overlapping exceptions must not be added as a total loss.","fine"),el("h3","Source records"));
const evidence=el("div",null,"evidence");for(const record of f.evidence){const card=el("div",null,"record");card.append(el("b",record._ref));const dl=el("dl");for(const [k,v] of Object.entries(record)){if(k==="_ref")continue;const pair=el("div");pair.append(el("dt",label(k.replace("_paise",""))),el("dd",k.endsWith("_paise")?money(v):v));dl.append(pair)}card.append(dl);evidence.append(card)}target.append(evidence);
if(f.status!=="APPROVED"){const controls=el("div",null,"row");const rule=el("button","Investigate (rules)","secondary");rule.disabled=state.busy;rule.onclick=()=>doInvestigate(f,false);controls.append(rule);
if(state.run.synthetic){const ai=el("button",state.config.gemini_configured?"✦ Investigate with Gemini":state.config.public_demo?"Gemini disabled on public demo":"✦ Gemini key not configured","primary");ai.disabled=state.busy||!state.config.gemini_configured;ai.onclick=()=>doInvestigate(f,true);controls.append(ai)}target.append(controls)}
if(f.proposal){const p=f.proposal,box=el("section",null,"proposal");box.append(el("h3","Proposed investigation · "+(p.mode==="GEMINI"?"Gemini":"Rule based")),el("p",p.notice,"fine"),el("strong","Possible cause (hypothesis)"),el("p",p.hypothesis),el("strong","Proposed next action"),el("p",label(p.next_action)),el("strong","What is still missing"),el("p",p.missing_evidence),el("p","References: "+p.citations.join(" · "),"fine"));const trace=el("div",null,"trace");p.trace.forEach((step,i)=>{const t=el("div",null,"step"),content=el("div");content.append(el("b",step.step),el("small",step.detail));t.append(el("span",i+1),content);trace.append(t)});box.append(trace);
if(f.status==="PROPOSED"){const form=el("form",null,"review"),note=el("textarea");note.placeholder="Why approve or reject this proposed investigation?";note.required=true;note.minLength=3;note.maxLength=500;note.setAttribute("aria-label","Review rationale");const row=el("div",null,"row");for(const [choice,caption,cls] of [["APPROVED","Approve local plan","success"],["REJECTED","Reject","danger"]]){const btn=el("button",caption,cls);btn.type="submit";btn.value=choice;btn.disabled=state.busy;row.append(btn)}form.append(el("strong","Human review (no external action)"),note,row);form.onsubmit=e=>{e.preventDefault();const decision=e.submitter?.value;if(!decision||note.value.trim().length<3)return;work(()=>api(casePath(f)+"/review",json({decision,note:note.value,expected_version:f.version})),r=>{state.run=r;render()})};box.append(form)}
else if(f.review_note)box.append(el("p","Reviewer: "+f.review_note));target.append(box)}
}
function casePath(f){return "/api/runs/"+state.run.run_id+"/cases/"+f.id}
function doInvestigate(f,use_ai){work(()=>api(casePath(f)+"/investigate",json({use_ai,expected_version:f.version})),r=>{state.run=r;render()})}
function renderAudit(){$("audit").replaceChildren();for(const a of state.run.audit){const line=el("div",null,"auditline");line.append(el("time",a.at.replace("T"," ").slice(0,19)+" UTC"),el("b",label(a.event)),el("span",a.detail+(a.case_id?" · "+a.case_id:"")));$("audit").append(line)}}
(async()=>{try{state.config=await api("/api/config");if(state.config.public_demo){$("importDetails").classList.add("hidden");$("publicNotice").classList.remove("hidden")}const prior=sessionStorage.getItem("reconpilot_run");if(prior){try{selectRun(await api("/api/runs/"+prior))}catch{sessionStorage.removeItem("reconpilot_run")}}}catch(err){message(err.message,true)}})();
