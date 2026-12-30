"""Compile the repository's trusted Markdown subset into offline reader entries."""
from html import escape
import re

GROUPS = {
    "Essentials": {"START": "First migration", "CLI": "CLI reference", "WEB": "Offline workspace", "HISTORY": "Project history"},
    "Rehearsals": {"MIGRATIONS": "Migration steps", "WORKLOAD": "Workloads", "ANALYSIS": "Risk & drift",
                   "CALIBRATION": "Performance calibration", "STRESS": "Concurrency lab", "CONTENTION": "Mixed workloads", "ENDURANCE": "Durability and WAL",
                   "RECOVERY": "Replication and recovery", "HA": "High availability", "PARTITION": "Network partitions", "FAILOVER": "Compound failover"},
    "Delivery": {"EVIDENCE": "Evidence format", "CI": "GitHub Actions", "RELEASE": "Release signing",
                 "SECURITY": "Security", "OPERATIONS": "Operations", "SUPPORT": "Support matrix", "INCIDENT": "Incident response", "READINESS": "Release readiness", "VALIDATION-2.4.0": "Validation"},
}
SLUGS = {name: name.lower().split("-")[0] for group in GROUPS.values() for name in group}


def inline(text):
    def token(match):
        code, bold, label, target = match.groups()
        if code is not None:
            return "<code>" + code + "</code>"
        if bold is not None:
            return "<strong>" + bold + "</strong>"
        slug = SLUGS.get(target.removesuffix(".md"))
        if slug:
            target = "#docs/" + slug
        if target in ("#demo", "#dashboard/verifier") or slug:
            return f'<a href="{target}">{label}</a>'
        return label
    return re.sub(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)]+)\)", token, escape(text))


def render(source):
    parts, toc, paragraph, code, rows = [], [], [], None, []

    def flush():
        if paragraph:
            parts.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()
        if rows:
            parts.append('<div class="docTable"><table>')
            for i, row in enumerate(rows):
                if i == 1 and re.fullmatch(r"[|: -]+", row):
                    continue
                tag = "th" if i == 0 else "td"
                parts.append("<tr>" + "".join(f"<{tag}>{inline(c.strip())}</{tag}>"
                              for c in row.strip("|").split("|")) + "</tr>")
            parts.append("</table></div>")
            rows.clear()

    for line in source.splitlines():
        if line.startswith("```"):
            flush()
            if code is None:
                code = []
            else:
                parts.append("<pre><code>" + escape("\n".join(code)) + "</code></pre>")
                code = None
        elif code is not None:
            code.append(line)
        elif line.startswith("|"):
            rows.append(line)
        elif line.startswith("#"):
            flush()
            prefix, _, title = line.partition(" ")
            level = min(4, len(prefix))
            anchor = "section-" + str(len(toc))
            toc.append([anchor, title.replace("`", ""), level])
            parts.append(f'<h{level} id="{anchor}">{inline(title)}</h{level}>')
        elif not line.strip():
            flush()
        elif re.match(r"^[-*] |^\d+\. ", line):
            flush()
            parts.append('<p class="point">' + inline(re.sub(r"^[-*] ", "• ", line)) + "</p>")
        else:
            paragraph.append(line.strip())
    flush()
    assert code is None and toc
    return "".join(parts), toc


def guides(root):
    results = []
    for group, pages in GROUPS.items():
        for name, label in pages.items():
            path = root / "docs" / (name + ".md")
            source = path.read_text(encoding="utf-8")
            html, toc = render(source)
            results.append(dict(slug=SLUGS[name], file=path.name, label=label, group=group,
                                html=html, toc=toc, source=source))
    return results
