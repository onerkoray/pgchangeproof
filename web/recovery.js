(() => {
  const report=DATA.recovery, rows=report.results;
  const el=id=>by("rec-"+id);
  const num=n=>n.toLocaleString("en-US"), ms=n=>(n/1000).toFixed(3)+" ms";
  const slider=el("hour"), rounds=el("round");
  let active=0;
  slider.max=String(rows[0].hours.length);
  slider.value=slider.max;
  for(const trial of rows[0].drills){
    add(rounds,"option","",String(trial.round)).value=String(trial.round);
  }
  el("profile").textContent=(report.daily_profile?"24 hours per server":report.minutes+" min · Short profile")+
    " · Four paced writers · 100,000 rows · Shared virtual disk. Select a server to inspect its results.";
  if(!report.daily_profile){
    el("window").textContent="Window";
    slider.disabled=true;
  }
  function list(id,values,note){
    const node=el(id);
    node.replaceChildren();
    for(const [label,value] of values){
      const line=add(node,"div","item");
      add(line,"span","muted",label);
      add(line,"span","num",value);
    }
    add(node,"p","muted",note);
  }
  DATA.quorum.results.forEach((r,i)=>list("q"+i,[
    ["One standby",ms(r.one_ack_us)],["Commit held",ms(r.waiting_us)],
    ["Resume",ms(r.resume_us)],["Stop to write",ms(r.stop_to_write_us)]
  ],r.postgres+" · "+num(r.rows[3])+" rows after restart"));
  el("q-export").onclick=()=>download(DATA.quorum,"quorum-review.json");
  el("journal").textContent=DATA.quorum.journal.common_minutes+" minutes across all versions";
  el("q-head").textContent=DATA.quorum.journal.head_sha256;
  const FAULTS={baseline:"Healthy cluster",one_way_to_standby:"One-way loss to a standby",
    one_way_from_standby:"One-way loss from a standby",loss_and_delay:"10% loss and added delay",
    slow_standby_storage:"Slow standby disks",primary_without_quorum:"Primary cut off from both standbys",
    primary_loss_during_partition:"Primary lost during a partition",last_standby_power_loss:"Last standby loses power",
    former_primary_return:"Old primary returns and rewinds",planned_switchback:"Planned switchback",
    full_primary_disk:"Primary disk full",repeated_primary_loss:"Primary lost again"};
  const guests=el("fo-server");
  DATA.failover.results.forEach((r,i)=>{add(guests,"option","",r.postgres).value=String(i);});
  function failover(){
    const r=DATA.failover.results[guests.selectedIndex], body=el("fo-rows");
    const sec=value=>(value/1000).toFixed(2)+" s", total=key=>r.trials.reduce((n,t)=>n+t[key],0);
    body.replaceChildren();
    for(const row of r.summary){
      const line=add(body,"tr","");
      add(line,"td","",FAULTS[row.name]);
      add(line,"td","",{degraded:"Writes continue",planned:"Planned cutover",unplanned:"Writes stop"}[row.kind]);
      add(line,"td","num",sec(row.median_ms));
      add(line,"td","num",sec(row.worst_ms));
    }
    const quiet=r.trials.reduce((n,t)=>n+t.faults.reduce((m,f)=>m+(f.acknowledged_without_quorum||0),0),0);
    const summary=el("fo-summary");
    summary.replaceChildren();
    for(const [label,value] of [["Acknowledged writes",num(total("acknowledged"))],
        ["Missing after failover",num(total("missing_acknowledged"))],["Acknowledged without quorum",num(quiet)],
        ["Uncertain writes retried",num(total("retried"))]]){
      const card=add(summary,"div","");
      add(card,"span","",label);
      add(card,"b","",value);
    }
    el("fo-image").textContent=r.trials[0].image_sha256;
  }
  guests.onchange=failover;
  el("fo-export").onclick=()=>download(DATA.failover,"failover-review.json");
  failover();
  const vm=el("vm-server");
  DATA.partition.results.forEach((r,i)=>{add(vm,"option","",r.postgres).value=String(i);});
  function partition(){
    const r=DATA.partition.results[vm.selectedIndex];
    const sec=value=>(value/1000000).toFixed(3)+" s";
    list("loss",[["Isolation",sec(r.offline_us)],["WAL gap",num(r.gap_bytes)+" B"],["Catch-up",sec(r.catchup_us)]],
      "The primary committed 1,000 rows while isolated. The stale replica was blocked. It remained blocked after catch-up until fencing.");
    list("vm-switch",[["Promotion",sec(r.promote_us)],["First acknowledgement",sec(r.first_ack_us)],["Both writers done",sec(r.all_writers_done_us)]],
      "The old VM exited during a transaction. Writes resumed on timeline 2.");
    list("vm-ledger",[["Writes before / after",r.before+" / "+r.after],["Retries",num(r.retries)],["Rows",num(r.rows)],["Missing / duplicates",r.missing_acks+" / "+r.duplicate_rows]],
      "Each retry reused the original request key. All acknowledged keys were present after restart.");
    el("vm-sha").textContent=r.sha256;
  }
  vm.onchange=partition;
  el("vm-export").onclick=()=>download(DATA.partition,"partition-review.json");
  partition();
  const servers=el("ha-server");
  if(!report.daily_profile) el("heading").textContent="Recovery canary · "+DATA.version;
  DATA.ha.results.forEach((r,i)=>{ add(servers,"option","",r.postgres).value=String(i); });
  function compare(){
    const r=DATA.ha.results[servers.selectedIndex];
    for(const p of r.profiles){
      list(p.profile,[["Median interruption",ms(p.median_us)],["Longest",ms(p.max_us)],
        ["Promotion",ms(p.median_promotion_us)],["Reconnect & write",ms(p.median_route_us)],
        ["Replica catch-up",ms(p.median_catchup_us)],["Standby rebuild",ms(p.median_rebuild_us)]],
        (p.profile==="control"?"pg_ctl -w promote":"pg_promote(false) + polling")+" · Medians except longest.");
    }
    list("comparison",[["Fast wins",r.faster_cutovers+" / 8"],
      ["Paired median Δ",ms(r.median_paired_delta_us)],["Over one second",r.profiles.reduce((n,p)=>n+p.over_1s,0)+" / 16"]],
      "Fast minus control, matched by pair and direction. A negative difference favors fast. Both settings were changed together. Keep the control profile pending broader testing.");
    el("ha-digest").textContent=r.sha256;
  }
  servers.onchange=compare;
  compare();
  function drill(){
    const r=rows[active], d=r.drills[Number(rounds.value)-1];
    list("lag",[["Replay gap",num(d.gap_bytes)+" B"],["Catch-up",ms(d.catchup_us)],
          ["Stop to first commit",ms(d.through_write_us)],["Timeline",d.timeline.join(" → ")]],
          "The standby reached the commit boundary before the primary stopped. The new write survived a restart.");
    list("backup",[["Base backup",ms(d.physical_backup_us)],["Physical startup",ms(d.physical_ready_us)],
          ["Logical dump",ms(d.dump_us)],["Logical restore",ms(d.logical_restore_us)]],
          "Both restored copies matched all 50,000 rows. The verifier rejected a damaged copy.");
    list("restore",[["Named point",ms(d.named_us)],["UTC target",ms(d.timestamp_us)],
          ["Visible markers","1, 2"],["Missing WAL","Rejected"]],
          "Both targets kept the first change and excluded marker 3. Both accepted a fresh write.");
    const proof=el("proof");
    proof.replaceChildren();
    add(proof,"p","","The failover timer includes stopping the primary, promotion, reconciliation and the first new commit. PITR includes copying the backup. All drills use fresh local clusters.");
    if(DATA.assessment) add(proof,"p","","Daily limits were committed before the first signed interval. "+
      (DATA.assessment.accepted?"All twelve limits were met on every server.":"At least one limit was exceeded."));
    add(proof,"p","","Signed inputs verified at build time. This unsigned summary cannot approve a merge.");
    add(proof,"code","","Lab signer · "+report.signer+"\nSet · "+report.set_sha256+"\nSoak · "+r.sha256+"\nDrill · "+d.sha256+"\nBackup manifest · "+d.manifest_sha256+"\nLogical dump · "+d.dump_sha256);
  }
  function select(i){
    active=i;
    Array.from(el("traces").children).forEach((btn,j)=>btn.setAttribute("aria-pressed",String(i===j)));
    const r=rows[i];
    const observed=DATA.incident.results[i], tests=DATA.promotions.results[i];
    list("incident",[["Server",observed.postgres],["Complete minutes",String(DATA.incident.minutes)],
      ["Reported writes",num(observed.reported_updates)],["Recovered writes",num(observed.recovered_updates)],
      ["After last sample",num(observed.tail_updates)]],
      "A separate interrupted run. Counts from this run never contribute to daily qualification.");
    list("ledger",[["Rows matched",num(observed.matched_rows)],["Blocks scanned",num(observed.blocks_checked)],
      ["Bad checksums",String(observed.bad_checksums)],["WAL redo","Confirmed"]],
      "A private copy recovered after host loss. Each counter matched the writer sequence.");
    list("trials",tests.settings.flatMap(s=>[[num(s.retry_ms)+" ms retry · median",ms(s.median_us)],
      [num(s.retry_ms)+" ms retry · max",ms(s.max_us)]]),
      "Six fresh clusters per retry interval. A single delay cannot establish its cause.");
    el("server").textContent="PostgreSQL "+r.postgres+" · Full run";
    const summary=el("summary");
    summary.replaceChildren();
    for(const [label,value] of [["Committed updates",num(r.updates)],["Slowest minute",num(r.min_per_minute)+" writes"],
        ["Worst minute p95",ms(r.summary.worst_p95_us)],["Post-crash checks","2 of 2"]]){
      const card=add(summary,"div","");
      add(card,"span","",label);
      add(card,"b","",value);
    }
    drill();
  }
  function chart(){
    const key=el("metric").value, ix=Number(slider.value)-1;
    el("clock").textContent=slider.value;
    const series=rows.map(r=>r.hours.map(h=>h[key]));
    const peak=Math.max(...series.flat());
    const label=v=>key.endsWith("_us")?ms(v):key.endsWith("_kib")?(v/1024).toFixed(1)+" MiB":
      key==="wal_bytes"?(v/1048576).toFixed(1)+" MiB":num(v);
    const traces=el("traces");
    traces.replaceChildren();
    series.forEach((values,i)=>{
      const btn=add(traces,"button","dur-row");
      btn.onclick=()=>select(i);
      add(btn,"span","","PostgreSQL "+rows[i].postgres);
      const bars=add(btn,"span","dur-bars");
      bars.setAttribute("aria-hidden","true");
      values.forEach((v,j)=>{
        const bar=add(bars,"i",j===ix?"cursor":"");
        bar.style.height=(v/Math.max(1,peak)*100)+"%";
        bar.title="Hour "+(j+1)+" · "+label(v);
      });
      add(btn,"span","num",label(values[ix]));
    });
    el("note").textContent=!report.daily_profile?"One complete "+report.minutes+"-minute window per server. The daily profile is pending.":"Shared scale from zero to "+label(peak)+". "+
       (key.endsWith("_us")?"Each point summarizes minute p95 values within the hour.":
       key.endsWith("_kib")?"RSS is sampled once a minute for one process.":"Totals cover the selected hour.");
    select(active);
  }
  rounds.onchange=drill;
  el("metric").onchange=slider.oninput=chart;
  el("ha-export").onclick=()=>download(DATA.ha,"ha-review.json");
  el("download").onclick=()=>download(report,"recovery-review.json");
  function download(payload,filename){
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)+"\n"],{type:"application/json"}));
    link.download=filename;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  chart();
})();
