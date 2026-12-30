(() => {
  const report=DATA.endurance, rows=report.results;
  const get=id=>by("dur-"+id);
  const count=n=>n.toLocaleString("en-US");
  const ms=n=>(n/1000).toFixed(3)+" ms";
  const mib=n=>(n/1048576).toFixed(1)+" MiB";
  const clock=s=>Math.floor(s/60)+":"+String(s%60).padStart(2,"0");
  let active=0;
  function detail(){
    const row=rows[active], delta=row.delta, disk=row.disk;
    get("server").textContent="PostgreSQL "+row.postgres+" · Full run";
    const summary=get("summary");
    summary.replaceChildren();
    for(const [label,v] of [["Committed updates",count(row.transactions)],["Overall p95",ms(row.latency.p95_us)],
      ["WAL generated",mib(delta.wal_bytes)],["Peak WAL files",mib(row.space.peak_logical_bytes)]]){
      const cell=add(summary,"div","");
      add(cell,"span","",label);add(cell,"b","",v);
    }
    function list(id,values){
      const el=get(id);
      el.replaceChildren();
      for(const [label,value] of values){
        const item=add(el,"div","item");
        add(item,"span","muted",label);
        add(item,"span","num",value);
      }
      return el;
    }
    const activity=list("activity",[["WAL syncs",count(delta.wal_syncs)],["Full-page images",count(delta.wal_fpi)],
      ["Checkpoints",count(delta.completed)],["Autovacuum runs",count(delta.autovacuum)],["Forced checkpoint",ms(row.forced_checkpoint_us)]]);
    add(activity,"p","muted","Counters include final verification and the forced checkpoint. The timeline ends with the last write window.");
    const storage=list("disk",[["Write + sync",disk.write_mib_s+" MiB/s"],["Direct read",disk.read_mib_s+" MiB/s"],
      ["8 KiB sync p95",ms(disk.sync.p95_us)],["Database block reads",count(delta.block_reads)],["Table with index",mib(row.final_bytes)]]);
    add(storage,"p","muted","The 16 MiB readback matched. These short probes include software overhead and shared disk activity.");
    const cycles=list("cycles",row.recovery.map(c=>["Restart "+c.cycle+" to ready",ms(c.ready_us)]));
    add(cycles,"p","","WAL redo was observed on both restarts. All "+count(row.rows)+" counters matched each time. Both committed markers survived and neither pending transaction became visible.");
    add(cycles,"p","muted","Readiness includes the connection and settings checks. Data reconciliation follows.");
    const proof=get("proof");
    proof.replaceChildren();
    add(proof,"p","","Signed inputs verified at build time. The exported JSON is an unsigned summary. Native results cannot approve a merge.");
    add(proof,"p","","Median window p95 in the first and last five minutes · "+ms(row.trend.first_p95_us)+" and "+ms(row.trend.last_p95_us)+". The host also ran qualification jobs early in the experiment.");
    add(proof,"code","","Lab signer · "+report.signer+"\nSet · "+report.set_sha256+"\nWorkload · "+row.sha256+"\nWAL observation · "+row.space.sha256);
  }
  function render(){
    const metric=get("metric").value, space=metric==="space", slider=get("time");
    const series=rows.map(r=>space?r.space.logical_bytes:r.windows.map(w=>
      metric==="latency"?w.latency.p95_us:metric==="tail"?w.latency.p99_us:w[metric]));
    slider.max=String(series[0].length);
    const ix=Number(slider.value)-1;
    const stamp=clock(space?15*ix:30*(ix+1));
    get("clock").textContent=stamp;
    slider.setAttribute("aria-valuetext",stamp);
    const format=v=>["tail","latency"].includes(metric)?ms(v):space||metric==="wal_bytes"?mib(v):metric==="tps"?v.toFixed(1)+" /s":count(v);
    const peak=Math.max(...series.flat());
    const graph=get("traces");
    graph.replaceChildren();
    series.forEach((vs,i)=>{
      const b=add(graph,"button","dur-row");
      b.setAttribute("aria-pressed",String(i===active));
      add(b,"span","","PostgreSQL "+rows[i].postgres);
      const bars=add(b,"span","dur-bars");
      bars.setAttribute("aria-hidden","true");
      vs.forEach((v,j)=>{
        const bar=add(bars,"i",j===ix?"cursor":"");
        bar.style.height=(peak?100*v/peak:0)+"%";
        bar.title=clock(space?15*j:30*(j+1))+" · "+format(v);
      });
      add(b,"span","num",format(vs[ix]));
      b.onclick=()=>{active=i;render();detail();graph.children[i].focus({preventScroll:true});};
    });
    get("note").textContent=(space?"101 samples at 15-second intervals on a separate 25-minute clock. Bars show logical WAL file size, including recycled segments.":"60 windows of 30 seconds. Statistics can lag the commits they describe.")+
      " Shared scale from zero to "+format(peak)+". Select a server for details.";
  }
  get("time").oninput=render;
  get("metric").onchange=()=>{
    const slider=get("time");
    const end=Number(slider.value)===Number(slider.max);
    slider.max=get("metric").value==="space"?"101":"60";
    if(end) slider.value=slider.max;
    render();
  };
  get("download").onclick=()=>{
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)+"\n"],{type:"application/json"}));
    link.download="endurance-review.json";link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  render();detail();
})();
