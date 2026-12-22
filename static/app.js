const $ = id => document.getElementById(id);
const stages = ["Receive PDF", "Extract text", "Validate fields", "Match purchase order", "Apply controls", "Record decision"];
const money = v => v == null ? "—" : new Intl.NumberFormat("en-US", {style:"currency",currency:"USD"}).format(v/100);
const esc = v => String(v ?? "—").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const badge = text => '<span class="pill '+esc(text.toLowerCase())+'">'+esc(text)+'</span>';
let selected = null, file = null, busy = false, runs = [];

const descriptions = ["Read the source document", "Identify invoice details", "Check amounts and dates", "Verify vendor and PO", "Check duplicates and balance", "Save the audit trail"];
function preview(name, sample) {
  const area = $("preview");
  area.replaceChildren();
  if (sample && document.querySelector('[data-sample="' + CSS.escape(name) + '"]')) {
    const link = document.createElement("a");
    link.href = "/samples/" + encodeURIComponent(name);
    link.target = "_blank";
    const image = document.createElement("img");
    image.src = "/static/" + name.replace(".pdf", ".png");
    image.alt = "Open " + name;
    link.append(image);
    area.append(link);
  }
  const caption = document.createElement("span");
  caption.textContent = name;
  area.append(caption);
}
function resetStages() {
  document.querySelector(".live").classList.remove("finished");
  $("stages").innerHTML = stages.map((name,i) => '<li class="stage" id="stage'+i+'"><span class="dot">'+(i+1)+'</span><div><strong>'+name+'</strong><small>'+descriptions[i]+'</small></div><span class="state">Pending</span></li>').join("");
}
function updateStage(event) {
  const item = $("stage"+event.index);
  item.className = "stage "+event.state;
  item.querySelector(".dot").textContent = event.state==="done" ? "✓" : event.state==="attention" ? "!" : "·";
  item.querySelector("small").textContent = event.detail;
  item.querySelector(".state").textContent = ({done:"Complete",attention:"Attention",running:"Running"})[event.state];
}
function choose(name, uploaded) {
  if (busy) return;
  selected = uploaded ? null : name;
  file = uploaded || null;
  resetStages();
  preview(name, !uploaded);
  $("details").replaceChildren();
  $("runlabel").textContent = uploaded ? "Uploaded PDF" : "Sample invoice";
  $("runstatus").className = "pill neutral";
  $("runstatus").textContent = "Ready";
  $("decision").className = "decision";
  $("decision").innerHTML = "<h2>Decision pending</h2><p>Process the invoice to see the outcome and supporting evidence.</p>";
  $("selection").textContent = name;
  $("run").disabled = false;
  $("error").textContent = "";
  document.querySelectorAll(".sample").forEach(el => el.classList.toggle("chosen", el.dataset.name === selected));
}
function showResult(result) {
  document.querySelector(".live").classList.add("finished");
  $("runstatus").className = "pill "+result.status.toLowerCase();
  $("runstatus").textContent = result.status;
  $("runlabel").textContent = result.filename+" · Run "+result.id+" · "+result.duration+" s";
  $("decision").className = "decision "+result.status.toLowerCase();
  $("decision").innerHTML = '<span class="muted">Decision output</span><h2>'+esc(result.status)+'</h2><p>'+esc(result.reason)+'</p>';
  const f = result.fields, c = result.comparison;
  let html = '<h3>Extracted invoice</h3><dl class="detail-grid">';
  for (const [label,value] of [["Vendor",f.vendor],["Invoice number",f.invoice],["Invoice date",f.date],["Purchase order",f.po],["Billing",f.billing],["Currency",f.currency],["Subtotal",money(f.subtotal)],["Tax",money(f.tax)],["Invoice total",money(f.total)]]) html += '<div><dt>'+label+'</dt><dd>'+esc(value)+'</dd></div>';
  html += '</dl>';
  if(c) {
    const max = Math.max(c.budget,c.used+(c.invoice || 0),1);
    html += '<h3>PO balance comparison</h3><div class="balance" aria-label="Reserved and incoming invoice amounts"><span style="width:'+Math.max(0,c.used/max*100)+'%"></span><span class="incoming" style="width:'+Math.max(0,(c.invoice||0)/max*100)+'%"></span></div><div class="legend"><span>Reserved '+money(c.used)+'</span><span>Incoming '+money(c.invoice)+'</span><span>PO value '+money(c.budget)+'</span><span>Available '+money(c.remaining)+'</span><span>Tolerance '+money(c.tolerance)+'</span></div>';
  }
  if (result.extraction_evidence?.length) {
    html += '<h3>ML-assisted extraction</h3>' + result.extraction_evidence.map(e =>
      '<div class="check"><span class="pill neutral">ML</span><div><b>'+esc(e.field)+' · '+Math.round(e.confidence*100)+'% label similarity</b><p>'+esc(e.source)+'</p></div></div>').join("");
  }
  if (result.reviews?.length) {
    html += '<h3>Reviewer audit log</h3>'+result.reviews.map(r=>'<div class="check"><div><b>'+esc(r.action === "verify" ? "Fields verified" : r.action === "reject" ? "Rejected" : "Correction requested")+'</b><p>'+esc(r.note)+' · '+esc(new Date(r.at).toLocaleString())+'</p></div></div>').join("");
  }
  if (result.status === "Review") {
    const canVerify = result.comparison && result.extraction_evidence?.length && result.checks.every(c=>c.passed) && result.reason === "ML-assisted fields require human verification before approval.";
    html += '<form id="review-form" class="review-form"><h3>Human review</h3><label>Action<select name="action">'+(canVerify?'<option value="verify">Verify fields and approve</option>':'')+'<option value="correction">Request corrected invoice</option><option value="reject">Reject invoice</option></select></label><label>Reviewer note<textarea name="note" required maxlength="1000" placeholder="Document your decision"></textarea></label><button class="primary" type="submit">Record review</button><p id="review-error" role="alert"></p></form>';
  }
  html += '<h3>Decision evidence</h3>' +result.checks.map(c=>'<div class="check"><span class="'+(c.passed?"pass":"fail")+'">'+(c.passed?"✓":"!")+'</span><div><b>'+esc(c.rule)+'</b><p>'+esc(c.detail)+'</p></div></div>').join("");
  html += '<details><summary>Extracted source text</summary><pre>'+esc(result.text || "No text extracted")+'</pre></details><button class="linkbutton" id="download">Download decision JSON ↓</button>';
  $("details").innerHTML = html;
  $("decision").insertAdjacentHTML("beforeend", '<strong>'+money(f.total)+'</strong>');
  if (!$("preview").querySelector("img")) {
    const source = document.createElement("div");
    source.className = "source";
    source.textContent = result.text || "No readable text";
    $("preview").prepend(source);
  }
  const reviewForm = $("review-form");
  if (reviewForm) reviewForm.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    const submit = reviewForm.querySelector("button");
    submit.disabled = true;
    try {
      const response = await fetch("/api/runs/"+result.id+"/review", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(Object.fromEntries(new FormData(reviewForm)))
      });
      const updated = await response.json();
      if (!response.ok) throw Error(updated.error || "Review could not be saved");
      showResult(updated);
      await refresh();
    } catch(error) {
      $("review-error").textContent = error.message;
    } finally {busy=false;submit.disabled=false;}
  };
  $("download").onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));
    const a = document.createElement("a"); a.href=url; a.download="decision-"+result.id+".json"; a.click(); URL.revokeObjectURL(url);
  };
}
function openRun(result) {
  if(busy) return;
  resetStages();
  preview(result.filename, false);
  result.events.forEach(updateStage);
  showResult(result);
  document.querySelector(".live").scrollIntoView({behavior:"smooth",block:"start"});
}
function renderHistory() {
  const filter = $("filter").value;
  const rows = runs.filter(r => !filter || r.status===filter);
  $("historyrows").innerHTML = rows.length ? rows.map(r=>'<tr><td>'+esc(r.fields.invoice||r.filename)+'<small>'+esc(r.filename)+'</small></td><td>'+esc(r.fields.vendor)+'</td><td>'+esc(r.fields.po)+'</td><td class="number">'+money(r.fields.total)+'</td><td>'+badge(r.status)+'</td><td>'+esc(new Date(r.created).toLocaleString([], {dateStyle:"short",timeStyle:"short"}))+'</td><td><button class="linkbutton" data-id="'+r.id+'">View →</button></td></tr>').join("") : '<tr><td colspan="7" class="muted">No runs in this view. Process an invoice to get started.</td></tr>';
  document.querySelectorAll("[data-id]").forEach(b=>b.onclick=()=>openRun(runs.find(r=>r.id===b.dataset.id)));
}
async function refresh() {
  const [history,orders]=await Promise.all([fetch("/api/runs").then(r=>r.json()),fetch("/api/orders").then(r=>r.json())]);
  runs=history;

  $("count").textContent=runs.length;
  $("approved").textContent=runs.filter(r=>r.status==="Approved").length;
  $("review").textContent=runs.filter(r=>r.status==="Review").length;
  $("value").textContent=money(runs.filter(r=>r.status==="Approved").reduce((s,r)=>s+r.fields.total,0));
  renderHistory();
  $("orderrows").innerHTML=orders.map(o=>'<tr><td>'+esc(o.po_id)+'</td><td>'+esc(o.vendor)+'</td><td>'+esc(o.approved==="true"?"Yes":"No")+'</td><td class="number">'+money(o.amount)+'</td><td class="number">'+money(o.used)+'</td><td class="number">'+money(o.amount-o.used)+'</td></tr>').join("");
}
async function start() {
  if(busy || (!file&&!selected)) return;
  preview(file ? file.name : selected, !file);
  if (innerWidth < 900) document.querySelector(".live").scrollIntoView();
  busy=true; $("run").disabled=true; $("error").textContent=""; $("details").innerHTML=""; resetStages();
  $("runstatus").className="pill running"; $("runstatus").textContent="Running"; $("runlabel").textContent="Processing invoice…";
  $("decision").className="decision"; $("decision").innerHTML='<span class="muted">Decision output</span><h2>Processing</h2><p>Checking invoice against procurement controls.</p>';
  try {
    const form=new FormData(); if(file)form.append("file",file);else form.append("sample",selected);
    const response=await fetch("/api/run",{method:"POST",body:form});
    if(!response.ok) throw Error("Upload failed. Check PDF size and try again.");
    const reader=response.body.getReader(), decoder=new TextDecoder(); let buffer="", finished=false;
    function handle(line) {
      if(!line.trim())return;
      const e=JSON.parse(line);
      if(e.type==="start") $("runlabel").textContent=e.filename+" · Run "+e.id;
      if(e.type==="stage")updateStage(e);
      if(e.type==="result"){showResult(e.run);finished=true;}
    }
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      buffer+=decoder.decode(value,{stream:true});
      const lines=buffer.split("\n"); buffer=lines.pop(); lines.forEach(handle);
    }
    buffer+=decoder.decode(); handle(buffer);
    if(!finished)throw Error("Run interrupted before decision was returned. Check history.");
    await refresh();
  } catch(e) {
    $("error").textContent=e.message; $("runstatus").textContent="Interrupted"; $("runstatus").className="pill rejected";
    $("decision").innerHTML="<h2>Run interrupted</h2><p>Check the run history before retrying.</p>";
  } finally {busy=false;$("run").disabled=false;}
}
$("file").onchange=e=>{if(e.target.files.length)choose(e.target.files[0].name,e.target.files[0]);};
$("drop").ondragover=e=>{e.preventDefault();$("drop").classList.add("drag");};
$("drop").ondragleave=()=>$("drop").classList.remove("drag");
$("drop").ondrop=e=>{e.preventDefault();$("drop").classList.remove("drag");if(e.dataTransfer.files.length)choose(e.dataTransfer.files[0].name,e.dataTransfer.files[0]);};
$("run").onclick=start;
$("reset").onclick=async ()=>{
  if (busy) return;
  busy=true;
  try {
    const response=await fetch("/api/workspace/reset", {method:"POST"});
    if (!response.ok) throw Error("Could not start a new demo session.");
    location.reload();
  } catch(error) { $("error").textContent=error.message;busy=false; }
};
$("new").onclick=()=>{$("file").click();};
$("filter").onchange=renderHistory;
resetStages();
fetch("/api/samples").then(r=>r.json()).then(list=>{
  $("samples").innerHTML=list.map(s=>'<div class="sample" data-name="'+esc(s.file)+'"><button class="linkbutton" data-sample="'+esc(s.file)+'" style="text-align:left;color:inherit;flex:1"><b>'+esc(s.title)+'</b><small>'+esc(s.description)+'</small></button><a href="/samples/'+esc(s.file)+'" target="_blank" aria-label="Open '+esc(s.title)+' PDF">PDF ↗</a></div>').join("");
  if (!file && !selected && !busy && list.length) choose(list[0].file);
  document.querySelectorAll("[data-sample]").forEach(b=>b.onclick=()=>choose(b.dataset.sample));
});
refresh().catch(e=>$("error").textContent="Could not load ledger: "+e.message);

