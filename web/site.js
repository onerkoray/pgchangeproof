/* Hash routes keep the entire reader and the evidence viewer usable from disk. */
(() => {
  const decision = name => DATA.qualification.find(d => d.case === name);
  const selected = (parent, order) => {
    by(parent).querySelectorAll("button").forEach(b =>
      b.setAttribute("aria-pressed", String(b.dataset.order === order)));
  };
  function save(name, type, content) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([content], {type}));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  by("save-report").onclick = () => {
    const which = document.querySelector('[data-trial][aria-pressed="true"]').dataset.trial;
    save("decision-" + which + ".json", "application/json", JSON.stringify(decision(which), null, 2) + "\n");
  };

  function report(order) {
    const record = decision(order), target = by("report");
    selected("home-order", order);
    target.replaceChildren();
    const fields = ["Database", "Transaction", "Post p95", "Risk score", "Merge gate"];
    const heading = add(target, "div", "report-row captions");
    fields.forEach(f => add(heading, "span", "", f));
    for (const row of record.versions) {
      const item = DATA.catalogue.find(x => x.archive_sha256 === row.digest);
      const tr = add(target, "div", "report-row");
      const db = add(tr, "strong", "db", "PostgreSQL " + row.postgres);
      const icon = document.createElementNS("http://www.w3.org/2000/svg","svg");
      icon.setAttribute("viewBox","0 0 20 20");
      icon.setAttribute("aria-hidden","true");
      const path = document.createElementNS(icon.namespaceURI, "path");
      path.setAttribute("d","M3 5a7 3 0 1 0 14 0 7 3 0 1 0-14 0v10a7 3 0 0 0 14 0V5M3 10a7 3 0 0 0 14 0");
      icon.append(path);
      db.prepend(icon);
      add(tr,"span","tx",row.journal.sqlstate ? "Rolled back · " + row.journal.sqlstate : "Committed");
      add(tr,"span","lat num", item.post_p95_us == null ? "Unavailable" : item.post_p95_us.toLocaleString("en-US") + " µs");
      const risk = add(tr,"div","risk num",row.risk + "/100");
      add(add(risk,"div","track"),"div",row.risk>49?"high":"").style.width = row.risk + "%";
      const pass = row.effective === "pass";
      add(tr,"strong","verdict "+(pass?"pass":"fail"),pass?"Passed":"Blocked");
    }
    by("signed-label").textContent = record.versions.filter(r=>r.signature_verified).length + " verified signatures · Ed25519";
    by("open-report").onclick = () => showDecision(order);
  }
  by("home-order").querySelectorAll("button").forEach(b => b.onclick = () => report(b.dataset.order));
  report("accepted");

  let order = "accepted", step = 0;
  function demo() {
    const record = decision(order), entries = DATA.sql[order];
    const done = step === entries.length, limit = Number(by("limit").value);
    const original = record.verdict === "pass";
    const pass = original && record.versions.every(r => r.risk <= limit);
    selected("demo-order", order);
    by("limit-value").textContent = limit + " / 100";
    by("sql-steps").replaceChildren();
    entries.forEach((sql, i) => {
      const active = step === i, finished = step > i;
      const block = add(by("sql-steps"), "div", "sql-block"+(active?" current":""));
      const bar = add(block,"div","line");
      add(bar,"b","","0"+(i+1)+"  "+(sql.startsWith("UPDATE")?"Fill missing memos":"Require a memo"));
      add(bar,"span",finished?(original?"pass":"fail"):"muted",finished?(original?"Applied":"Failed"):active?"Next":"Pending");
      add(block,"code","",sql+";");
    });
    by("advance").textContent = done ? "Replay again" : "Run next step";
    const badge = by("demo-badge");
    badge.className = "badge "+(done?(pass?"pass":"fail"):"muted");
    badge.textContent = done?(pass?"Pass":"Blocked"):"Step "+step+" of "+entries.length;
    by("demo-results").replaceChildren();
    for (const r of record.versions) {
      const row = add(by("demo-results"),"div","item");
      add(row,"strong","","PostgreSQL "+r.postgres);
      add(row,"span","num",done ? "Risk "+r.risk+" · "+(r.journal.sqlstate || r.journal.outcome) :
        step===0?"Ready":"Awaiting constraint");
    }
    by("demo-feedback").textContent = !done ? (step ? "The update ran. The transaction is still open." :
      "Advance the replay to see how all three databases respond.") :
      !original ? "SQLSTATE 23502. Existing nulls violate the constraint. All three transactions rolled back. Try Backfill first." :
      pass ? "Both steps committed on all three servers. Lower the limit below 25 to block this change." :
      "The transactions committed, but their risk exceeds your limit. Raise the limit to 25 to match the recorded outcome.";
    by("open-decision").onclick = () => showDecision(order);
  }
  by("demo-order").querySelectorAll("button").forEach(b => b.onclick = () => {
    order = b.dataset.order;
    step = 0;
    demo();
  });
  by("advance").onclick = () => { step = (step+1)%(DATA.sql[order].length+1); demo(); };
  by("reset-demo").onclick = () => { step = 0; order = "accepted"; by("limit").value = 49; demo(); };
  by("limit").oninput = demo;
  demo();

  let guide;
  function listGuides() {
    const panel = by("guide-links"), filter = by("doc-query").value.toLowerCase().trim();
    let group = "";
    panel.replaceChildren();
    for (const g of DATA.guides) {
      if (!(g.label+" "+g.source).toLowerCase().includes(filter)) continue;
      if (group !== g.group) add(panel,"div","tag",group = g.group);
      const a = add(panel,"a","",g.label);
      a.href = "#docs/"+g.slug;
      if (guide === g) a.setAttribute("aria-current","page");
      if (filter) {
        const pos = g.source.toLowerCase().indexOf(filter);
        if (pos >= 0) add(a,"small","",g.source.slice(Math.max(0,pos-22),pos+filter.length+26).replace(/[`#*]/g,""));
      }
    }
    if (!group) add(panel,"p","","No matching guides. Try “risk” or “rollback”.");
  }
  by("doc-query").oninput = listGuides;
  by("doc-query").onkeydown = e => {
    if(e.key === "Enter") by("guide-links").querySelector("a")?.click();
    if(e.key === "Escape") { by("doc-query").value = ""; listGuides(); }
  };
  by("save-md").onclick = () => save(guide.file,"text/markdown",guide.source);
  function read(slug, anchor) {
    guide = DATA.guides.find(d => d.slug === slug) || DATA.guides[0];
    listGuides();
    by("guide-group").textContent = guide.group;
    // Only build-time Markdown rendered by site_docs.py can reach this sink.
    by("guide-text").innerHTML = guide.html;
    by("guide-text").querySelectorAll("pre").forEach(pre => {
      const button = add(pre,"button","copy-src","Copy");
      button.onclick = async () => {
        const code = pre.querySelector("code");
        try {
          await navigator.clipboard.writeText(code.textContent);
          button.textContent = "Copied";
        } catch {
          const range = document.createRange();
          range.selectNodeContents(code);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          button.textContent = "Selected";
        }
        setTimeout(()=>button.textContent = "Copy",1800);
      };
    });
    by("next-guide").replaceChildren();
    const next = DATA.guides[DATA.guides.indexOf(guide)+1];
    if(next) add(by("next-guide"),"a","text-link","Next · "+next.label+" →").href = "#docs/"+next.slug;
    by("toc").replaceChildren();
    for(const [id,title,level] of guide.toc) {
      if(level === 2) add(by("toc"),"a","",title).href="#docs/"+guide.slug+"/"+id;
    }
    if (!by("toc").childElementCount) add(by("toc"),"a","",guide.label).href="#docs/"+guide.slug;
    if(guide.toc.some(([id])=>id === anchor)) by(anchor).scrollIntoView();
  }
  const tabs = [...document.querySelectorAll("[data-tab]")];
  for (const tab of tabs) {
    tab.setAttribute("aria-controls", "panel-"+tab.dataset.tab);
    tab.onkeydown = e => {
      const shift = {ArrowRight:1, ArrowLeft:-1}[e.key];
      if(!shift) return;
      e.preventDefault();
      const next = tabs[(tabs.indexOf(tab)+shift+tabs.length)%tabs.length];
      next.focus();
      next.click();
    };
  }
  function route() {
    const [name, sub, anchor] = location.hash.slice(1).split("/");
    const page = ["docs","demo","dashboard"].includes(name)?name:"home";
    for(const link of by("routes").children) {
      const active = link.hash === "#"+page;
      by("page-"+link.hash.slice(1)).hidden = !active;
      if(active) link.setAttribute("aria-current","page");
      else link.removeAttribute("aria-current");
    }
    window.scrollTo(0,0);
    if(page === "dashboard") (tabs.find(t=>t.dataset.tab===sub)||tabs[0]).click();
    by("save-report").hidden = page!=="dashboard" || tabs[0].getAttribute("aria-selected")!=="true";
    if(page === "docs") read(sub,anchor);
    document.title = (page==="docs"?guide.label:by("routes").querySelector("[aria-current]").textContent)+" · PgChangeProof "+DATA.version;
  }
  tabs.forEach(t => t.addEventListener("click",()=>by("save-report").hidden = t!==tabs[0]));
  document.querySelector(".skip").onclick = e => { e.preventDefault(); by("main").focus(); };
  document.addEventListener("keydown", e => {
    if(e.key !== "/" || e.altKey || e.ctrlKey || e.metaKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    e.preventDefault();
    if(by("page-docs").hidden) location.hash = "#docs";
    requestAnimationFrame(()=>by("doc-query").focus());
  });
  window.addEventListener("hashchange",route);
  route();
})();
