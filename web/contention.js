(() => {
  const get = id => by("mix-"+id);
  const review = DATA.contention;
  const rows = review.results;
  const fmt = n => n.toLocaleString("en-US");
  const ms = us => (us/1000).toFixed(3)+" ms";
  const seconds = us => (us/1000000).toFixed(2)+" s";
  let clients = 64, active = 0;
  function fill() {
    const writers = clients*Number(get("write").value)/100, rank = get("rank").value;
    const matches = rows.map(r => r.groups.find(g => g.clients===clients && g.writers===writers));
    const high = Math.max(...matches.flatMap(g => [g.read[rank],g.write[rank]]));
    for (const b of document.querySelectorAll("[data-clients]"))
      b.setAttribute("aria-pressed",String(+b.dataset.clients===clients));
    get("title").textContent=(clients-writers)+" readers · "+writers+" writers";
    const chart = get("chart");
    chart.replaceChildren();
    matches.forEach((g,i) => {
      const button = add(chart,"button","mix-trace");
      button.setAttribute("aria-pressed",String(active===i));
      const label = add(button,"span","trace-label");
      add(label,"b","","PostgreSQL "+rows[i].postgres);
      add(label,"small","",fmt(g.qps)+" ops/s");
      const pair = add(button,"span","trace-pair");
      for (const k of ["read","write"]) {
        const v = g[k][rank], line = add(pair,"span","trace-line");
        add(line,"span","",k==="read"?"Read":"Write");
        add(add(line,"span","trace-track"),"i","").style.width=100*v/high+"%";
        add(line,"span","num",ms(v));
      }
      button.onclick=()=>{active=i;fill();chart.children[i].focus({preventScroll:true});};
    });
    const row=rows[active], group=matches[active], hold=row.long;
    get("server").textContent="PostgreSQL "+row.postgres+" · All mixes";
    const stat=get("stat"), locks=get("locks"), details=get("details");
    stat.replaceChildren();locks.replaceChildren();details.replaceChildren();
    for(const [title,value] of [["Reads",fmt(row.reads)],["Committed updates",fmt(row.writes)],
       ["Keys reconciled",fmt(row.verified_keys)],["Final counter sum",fmt(row.final_sum)],
       ["Table and index",fmt(Math.round(row.table_bytes/1048576))+" MiB"]]){
      const line=add(stat,"div","item");
      add(line,"span","muted",title);add(line,"span","num",value);
    }
    add(locks,"p","",row.deadlocks.length+" cycles · One victim per cycle (40P01). All ordered retries committed. Resolution times were "+row.deadlocks.map(d=>ms(d.resolution_us)).join(", ")+".");
    add(locks,"p","","Two repeatable-read transactions held locks for "+hold.age_us.map(seconds).join(" and ")+". The writers waited "+hold.wait_us.map(seconds).join(" and ")+".");
    add(locks,"p","","Write and DDL probes timed out ("+hold.timeout_sqlstate+") after "+ms(hold.write_timeout_us)+" and "+ms(hold.ddl_timeout_us)+". Both snapshots stayed stable. Final counters after commit, rollback and waiter completion were "+hold.final.join(", ")+".");
    group.rounds.forEach((r,i)=>add(details,"p","","Round "+(i+1)+" · "+fmt(r.qps)+" ops/s · "+ms(r.overlap_us)+" common overlap · "+ms(r.read[rank])+" read · "+ms(r.write[rank])+" write"));
    add(details,"code","","Verified at build time · "+review.signer+"\nSHA-256 · "+row.sha256);
  }
  for(const b of document.querySelectorAll("[data-clients]")) b.onclick=()=>{clients=+b.dataset.clients;fill();};
  get("write").onchange=get("rank").onchange=fill;
  get("download").onclick=()=>{
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(review,null,2)+"\n"],{type:"application/json"}));
    link.download="contention-review.json";link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  fill();
})();
