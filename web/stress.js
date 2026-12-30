(() => {
  const get = id => by("stress-"+id);
  const rows = DATA.stress.results;
  const states = {regression:"Regression",unstable:"Unstable",within_tolerance:"Within tolerance"};
  const phases = {index_loss:"Index removed",control:"No change",restored:"Index restored"};
  const metricNames = {p95_us:"p95 latency",p99_us:"p99 latency",p50_us:"Median latency",qps:"Throughput"};
  let readers=64, active=0;
  const renderValue = (n,k) => k==="qps"?n.toLocaleString("en-US")+" q/s":(n/1000).toFixed(2)+" ms";
  const showNum = (n,scale,unit) => (n>0?"+":"")+(n/scale).toFixed(2)+unit;
  function fill() {
    const phase=get("phase").value, metric=get("metric").value;
    const matches = rows.map(r=>r.tiers.find(t=>t.clients===readers));
    const top = Math.max(1,...matches.flatMap(t=>[t.windows.baseline[metric],t.windows[phase][metric]]));
    get("title").textContent=metricNames[metric]+" · "+phases[phase].toLowerCase();
    get("count").textContent=matches[0].queries_per_phase.toLocaleString("en-US")+" queries per phase per server";
    document.querySelectorAll("[data-readers]").forEach(b=>b.setAttribute("aria-pressed",String(+b.dataset.readers===readers)));
    const chart=get("chart");
    chart.replaceChildren();
    matches.forEach((t,i)=>{
      const button=add(chart,"button","stress-trace");
      button.setAttribute("aria-pressed",String(active===i));
      const label=add(button,"span","trace-label");
      add(label,"b","","PostgreSQL "+rows[i].postgres);
      const state=t.comparisons[phase].state;
      add(label,"span","badge "+({regression:"fail",unstable:"inconclusive",within_tolerance:"pass"})[state],states[state]);
      const pair=add(button,"span","trace-pair");
      for(const key of ["baseline",phase]){
        const line=add(pair,"span","trace-line");
        const value=t.windows[key][metric];
        add(line,"span","",key==="baseline"?"Baseline":phases[key]);
        add(add(line,"span","trace-track"),"i","").style.width=100*value/top+"%";
        add(line,"span","num",renderValue(value,metric));
      }
      button.onclick=()=>{active=i;fill();chart.children[i].focus({preventScroll:true});};
    });
    const t=matches[active], c=t.comparisons[phase], detail=get("detail"), notes=get("advice");
    detail.replaceChildren();notes.replaceChildren();
    get("server").textContent="PostgreSQL "+rows[active].postgres+" · "+readers+" readers";
    const stat=(label,value)=>{
      const row=add(detail,"div","item");
      add(row,"span","muted",label);
      add(row,"span","num",value);
    };
    stat("Paired p95 change",showNum(c.latency_us.median,1000," ms"));
    stat("Paired throughput change",showNum(-c.throughput_drop_bps.median,100,"%"));
    stat("p95 over threshold",c.latency_us.exceeded+" / 5");
    stat("Throughput below budget",c.throughput_drop_bps.exceeded+" / 5");
    stat("p95 threshold",renderValue(c.latency_us.threshold,"p95_us"));
    stat("Drop threshold",(c.throughput_drop_bps.threshold/100).toFixed(2)+"%");
    const drill=add(detail,"div","stress-lock");
    add(drill,"strong","","Separate lock drill");
    add(drill,"p","",t.blocked+" of "+t.clients+" readers waited. End-to-end p95 was "+renderValue(t.lock_p95_us,"p95_us")+" with a deliberate 120 ms hold.");
    const hints=t.advice.filter(a=>a.code==="LOCK_DRILL" || a.code==="REPEAT_NOISY_RUN" ||
      (phase==="index_loss"&&a.code!=="RECOVERY_RECHECK") || (phase==="restored"&&a.code==="RECOVERY_RECHECK"));
    for(const rec of hints){
      const card=add(notes,"div","stress-rec");
      add(card,"b","",rec.reason);
      add(card,"p","",rec.action);
    }
    if(!hints.length) add(notes,"p","","No additional action triggered in this comparison.");
    const proof=get("proof");
    proof.replaceChildren();
    add(proof,"p","","Paired p95 differences in µs · "+c.latency_us.pairs.join(" / "));
    add(proof,"p","","Probe blocks before removal, after removal and after restoration · "+t.plan_blocks.join(" / "));
    add(proof,"p","","Rows filtered by the same probe · "+t.filtered.join(" / "));
    add(proof,"code","","Verified at build time · "+DATA.stress.signer+"\nSHA-256 · "+rows[active].sha256);
  }
  get("download").onclick=()=>{
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(DATA.stress,null,2)+"\n"],{type:"application/json"}));
    link.download="stress-review.json";link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  for(const b of document.querySelectorAll("[data-readers]")) b.onclick=()=>{readers=+b.dataset.readers;fill();};
  get("phase").onchange=get("metric").onchange=fill;
  fill();
})();
