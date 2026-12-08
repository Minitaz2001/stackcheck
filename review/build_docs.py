"""Bundle stackcheck markdown into one HTML page (review/docs.html)."""
import json, pathlib, re
ROOT = pathlib.Path(__file__).resolve().parents[1]
GROUPS = [
  ("tool", ["README.md", "build/examples/EXAMPLES.md"]),
  ("results", ["build/THEOREMS.md", "build/BLIND_DIFF.md", "build/MUTATION.md", "build/laya/README.md"]),
  ("decisions", ["build/DISAGREEMENTS.md", "handoff/v0.1/ambiguity_log.md"]),
  ("briefs", ["build/BRIEF_P4.md", "build/BRIEF_P3.md", "build/BRIEF_P2.md", "build/BRIEF_P1.md", "build/blind/NOTES.gemini.md"]),
  ("handoff", ["BACKLOG.md", "handoff/v0.1/HANDOFF.md", "handoff/v0.1/schema/rule_dsl.md"]),
]
docs = []
for g, paths in GROUPS:
    for p in paths:
        text = (ROOT / p).read_text(encoding="utf-8")
        slug = re.sub(r"[^a-z0-9]+", "-", p.lower().removesuffix(".md")).strip("-")
        m = re.search(r"^#\s+(.+)$", text, re.M)
        docs.append({"g": g, "path": p, "slug": slug, "title": m.group(1).strip() if m else p, "md": text})
payload = json.dumps(docs, ensure_ascii=False).replace("</", "<\/")
tpl = (ROOT / "review/docs_template.html").read_text(encoding="utf-8")
(ROOT / "review/docs.html").write_text(tpl.replace("/*DOCS*/[]", payload), encoding="utf-8")
print(len(docs), "docs,", len(payload), "bytes")
