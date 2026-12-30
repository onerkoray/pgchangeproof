/* History is a separate review surface. It never replaces CLI qualification data. */
(() => {
  const el = name => by("hist-" + name);
  const peak = r => Math.max(...r.risks);
  const states = {pass:"Passed",fail:"Failed",inconclusive:"Inconclusive"};
  const events = {lab:"Lab",pull_request:"Pull request",merge_group:"Merge queue",workflow_dispatch:"Manual"};
  const title = r => r.version ? "v"+r.version+" · "+r.scenario : events[r.event]+" · #"+r.run+"."+r.attempt;
  const perPage = 8;
  let rows = [], filtered = [], selected, page = 0, generation = 0;
  function selectRow(row) {
    selected = row;
    page = Math.floor(filtered.indexOf(row)/perPage);
    renderPage();
  }
  function renderDetail() {
    const box = el("detail");
    box.replaceChildren();
    box.hidden = !selected;
    if(!selected) return;
    const r = selected;
    const before = rows.slice(0,rows.indexOf(r)).reverse().find(x=>x.project===r.project);
    const bar = add(box,"div","line");
    add(bar,"h3","",r.project);
    add(bar,"span","badge "+r.verdict,states[r.verdict]);
    add(box,"p","",title(r));
    const diff = before ? peak(r)-peak(before) : 0;
    add(box,"div","hist-score",peak(r)+" / 100");
    add(box,"p","",before ? "Peak risk "+(diff>0?"+":"")+diff+" vs. prior project run" : "First entry for this project");
    if(before) add(box,"small","",(before.migration===r.migration?"Same input":"Input changed")+" · "+
      (before.policy===r.policy?"Same policy":"Policy changed"));
    r.risks.forEach((risk,i)=>{
      const line = add(box,"div","item");
      add(line,"span","","PostgreSQL "+(16+i));
      add(line,"span","num",risk+" · "+states[r.states[i]]);
    });
    const hashes = add(box,"details","");
    add(hashes,"summary","","Inspect digests");
    for(const [label,value] of [["Input",r.migration],["Policy",r.policy],["Decision",r.decision]]) {
      if(value) add(hashes,"code","",label+" · "+value);
    }
    if(r.archives) r.archives.forEach((value,i)=>add(hashes,"code","","PG"+(16+i)+" · "+value));
  }
  function renderPage() {
    const list = el("rows");
    list.replaceChildren();
    for(const r of filtered.slice(page*perPage,(page+1)*perPage)) {
      const button = add(list,"button","hist-row");
      button.setAttribute("aria-pressed",String(selected===r));
      const info = add(button,"span","");
      add(info,"b","",r.project);
      add(info,"small","",title(r));
      add(button,"span","num","Risk "+peak(r));
      add(button,"span","badge "+r.verdict,states[r.verdict]);
      button.onclick = () => { selectRow(r); list.querySelector('[aria-pressed=true]').focus({preventScroll:true}); };
    }
    if(!filtered.length) add(list,"p","","No decisions match these filters.");
    el("pager").hidden = filtered.length <= perPage;
    el("number").textContent = (page+1)+" / "+Math.ceil(filtered.length/perPage);
    el("prev").disabled = page===0;
    el("next").disabled = (page+1)*perPage>=filtered.length;
    renderDetail();
  }
  function render() {
    filtered = rows.filter(r=>["project","gate","event"].every(key=>!el(key).value ||
      el(key).value===r[key==="gate"?"verdict":key])).reverse();
    const grouped = new Map();
    for(const row of filtered) {
      if(!grouped.has(row.project)) grouped.set(row.project,[]);
      grouped.get(row.project).push(row);
    }
    const stats = el("stats");
    stats.replaceChildren();
    for(const [name,value] of [["Projects",grouped.size],["Decisions",filtered.length],
      ["Passed",filtered.filter(r=>r.verdict==="pass").length],
      ["Peak risk",filtered.length?Math.max(...filtered.map(peak)):"—"]]) {
      const box = add(stats,"div","kpi");
      add(box,"span","",name);
      add(box,"strong","",String(value));
    }
    const series=el("series");
    series.replaceChildren();
    for(const [name,group] of grouped) {
      const lane=add(series,"div","hist-lane");
      const legend=add(lane,"div","");
      add(legend,"b","",name);
      add(legend,"small","",group.length+" decisions");
      const chart=add(lane,"div","hist-chart");
      for(const r of group.slice(0,16).reverse()) {
        const column=add(chart,"button","hist-col");
        column.title = name+" · "+title(r)+" · "+states[r.verdict]+" · Risk "+peak(r);
        column.setAttribute("aria-label",column.title);
        add(column,"span","",String(peak(r)));
        add(column,"i","").style.height = (3+peak(r)*0.52)+"px";
        column.onclick=()=>{ selectRow(r); el("detail").scrollIntoView({block:"nearest"}); };
      }
    }
    page=0;
    selected=filtered[0];
    renderPage();
  }
  function reset() {
    for(const key of ["project","gate","event"]) el(key).value="";
    render();
  }
  function load(data,identity) {
    rows = data;
    const menu = el("project");
    menu.replaceChildren(new Option("All projects",""));
    for(const name of [...new Set(rows.map(r=>r.project))].sort()) menu.add(new Option(name,name));
    by("history-source").textContent = identity?"Collector · "+identity:"Signed lab evidence";
    by("history-caption").textContent = identity?
      "Collector signature verified. Runs appear in snapshot order. Verify freshness and origin independently." :
      "Two example projects group real Docker recordings by workload. Lab entries follow release and scenario order.";
    reset();
  }
  el("prev").onclick=()=>selectRow(filtered[(page-1)*perPage]);
  el("next").onclick=()=>selectRow(filtered[(page+1)*perPage]);
  for(const key of ["project","gate","event"]) el(key).onchange=render;
  el("reset").onclick=reset;
  function check(test) { if(!test) throw new Error("Invalid history"); }
  function validate(doc,raw) {
    check(doc.schema==="pgchangeproof.history/1" && Object.keys(doc).sort().join()==="records,schema");
    check(Array.isArray(doc.records) && doc.records.length && doc.records.length<=1000);
    const ids = new Set(), aliases = new Map(), origins = new Map(), latest = new Map();
    const fields = "attempt,decision,event,migration,origin,policy,project,risks,run,states,verdict";
    for(const r of doc.records) {
      check(Object.keys(r).join()===fields);
      for(const field of fields.split(",")) if(!["risks","states"].includes(field)) check(typeof r[field]==="string");
      check(/^[a-z][a-z0-9-]{0,31}$/.test(r.project) && /^[1-9][0-9]{0,19}$/.test(r.run) && /^[1-9][0-9]{0,8}$/.test(r.attempt));
      check(["pull_request","merge_group","workflow_dispatch"].includes(r.event));
      check(["origin","migration","policy","decision"].every(k=>/^[0-9a-f]{64}$/.test(r[k])));
      check(Array.isArray(r.risks) && r.risks.length===3 && r.risks.every(n=>Number.isInteger(n)&&n>=0&&n<=100));
      check(Array.isArray(r.states) && r.states.length===3 && [r.verdict,...r.states].every(s=>
        typeof s==="string" && Object.hasOwn(states,s)));
      check(r.verdict!=="pass" || r.states.every(s=>s==="pass"));
      check(!ids.has(r.decision) && (!aliases.has(r.project) || aliases.get(r.project)===r.origin));
      check(!origins.has(r.origin) || origins.get(r.origin)===r.project);
      const order = BigInt(r.run)*1000000000n+BigInt(r.attempt);
      check(order>(latest.get(r.project)||0n));
      latest.set(r.project,order); ids.add(r.decision);
      aliases.set(r.project,r.origin); origins.set(r.origin,r.project);
    }
    check(JSON.stringify({records:doc.records,schema:doc.schema})+"\n"===raw);
    return doc.records;
  }
  el("verify").onclick = async () => {
    const id=++generation;
    el("message").textContent="Checking collector signature…";
    try {
      const [file,signature,pub] = ["json","sig","key"].map(n=>el(n).files[0]);
      check(file.size<=1048576 && signature.size<=8192 && pub.size<=8192);
      const [bytes,s,k] = await Promise.all([file.arrayBuffer(),signature.text(),pub.text()]);
      const raw = new Uint8Array(bytes), sig=JSON.parse(s), key=JSON.parse(k);
      check(key.schema==="pgchangeproof.public-key/1" && sig.schema==="pgchangeproof.signature/1");
      check(sig.subject==="artifact" && sig.file_name==="history.json" && key.algorithm==="ed25519" && sig.algorithm==="ed25519");
      const publicBytes = b64ToBytes(key.public_b64), hash=await sha256Hex(raw);
      check(publicBytes.length===32 && (await sha256Hex(publicBytes)).slice(0,16)===key.key_id);
      check(sig.file_sha256===hash && sig.key_id===key.key_id);
      const msg=new TextEncoder().encode("pgchangeproof.sig.v1\nartifact\nhistory.json\n"+hash+"\n"+key.key_id+"\n");
      const trusted=await crypto.subtle.importKey("raw",publicBytes,{name:"Ed25519"},false,["verify"]);
      check(await crypto.subtle.verify("Ed25519",trusted,b64ToBytes(sig.signature_b64),msg));
      const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
      const records=validate(JSON.parse(text),text);
      if(id!==generation) return;
      load(records,key.key_id);
      el("message").textContent="Verified "+records.length+" decisions · SHA-256 "+hash;
    } catch {
      if(id===generation) el("message").textContent="Could not verify this snapshot. Check all three files and Ed25519 support. Current data unchanged.";
    }
  };
  for(const id of ["json","sig","key"]) el(id).onchange=()=>{ generation++; el("message").textContent=""; };
  el("lab").onclick=()=>{
    generation++;
    for(const id of ["json","sig","key"]) el(id).value="";
    el("message").textContent="";
    load(DATA.history);
  };
  load(DATA.history);
})();
