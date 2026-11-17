"""A small review page: recent stories, what was extracted, approve / reject / edit."""

from __future__ import annotations

import html
import threading
import time

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from .poller import Poller

STYLE = """
:root { --bg:#f7f7f5; --panel:#fff; --text:#1c1c1a; --muted:#6b6b66; --border:#e4e4df; --accent:#2f6fed; --ok:#0f8a5f; --warn:#b45309; }
@media (prefers-color-scheme: dark) { :root { --bg:#121211; --panel:#1b1b1a; --text:#ececea; --muted:#9a9a94; --border:#2c2c2a; --accent:#7aa2ff; --ok:#4cc79a; --warn:#f0a75a; } }
body { margin:0; background:var(--bg); color:var(--text); font:14px/1.45 system-ui, sans-serif; }
main { max-width:1000px; margin:0 auto; padding:16px; }
.muted { color:var(--muted); }
.story { display:flex; gap:16px; background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:12px; margin:10px 0; }
.story img { width:160px; border-radius:8px; flex-shrink:0; align-self:flex-start; }
.jobs { flex:1; min-width:0; }
form.job { display:grid; grid-template-columns:1fr 1fr; gap:6px; border-top:1px solid var(--border); padding:8px 0; }
form.job input, form.job select { font:inherit; color:inherit; background:var(--bg); border:1px solid var(--border); border-radius:6px; padding:4px 6px; min-width:0; }
.wide { grid-column:1 / -1; }
.btns { display:flex; gap:6px; grid-column:1 / -1; }
button { font:inherit; cursor:pointer; border:1px solid var(--border); background:var(--panel); color:inherit; border-radius:6px; padding:4px 10px; }
.s-published { color:var(--ok); } .s-pending { color:var(--warn); } .s-rejected { color:var(--muted); text-decoration:line-through; }
.err { color:var(--warn); }
@media (max-width:640px) { .story { flex-direction:column; } .story img { width:100%; } form.job { grid-template-columns:1fr; } }
"""


def create_app(poller: Poller) -> FastAPI:
    app = FastAPI(title="Intern Radar admin")
    store, cfg = poller.store, poller.cfg

    def republish() -> None:
        threading.Thread(target=poller.publish, args=([],), daemon=True).start()

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        e = html.escape
        last = time.strftime("%H:%M:%S", time.localtime(poller.last_poll)) if poller.last_poll else "never"
        parts = [f"<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
                 f"<title>Radar admin</title><style>{STYLE}</style><main>"
                 f"<h1>Intern Radar · @{e(cfg.ig_target)}</h1>"
                 f"<p class=muted>Last poll {last}. "
                 f"<form method=post action=/poll style=display:inline><button>Poll now</button></form> "
                 f"<form method=post action=/publish style=display:inline><button>Republish feed</button></form></p>"]
        if poller.last_error:
            parts.append(f"<p class=err>{e(poller.last_error)}</p>")
        for s in store.stories(60):
            img = f"<img src='/media/{e(s['media'][0])}' loading=lazy>" if s["media"] else ""
            when = time.strftime("%b %d %H:%M", time.localtime(s["taken_at"]))
            links = " ".join(f"<a href='{e(l)}' target=_blank>link</a>" for l in s["links"])
            parts.append(f"<section class=story>{img}<div class=jobs>"
                         f"<div><b>{when}</b> · <span class=muted>{e(s['status'])}</span> {links}"
                         f"<form method=post action='/stories/{s['pk']}/extract' style=display:inline> "
                         f"<button>Re-extract</button></form></div>")
            if s["error"]:
                parts.append(f"<p class=err>{e(s['error'])}</p>")
            if s["notes"]:
                parts.append(f"<p class=muted>{e(s['notes'])}</p>")
            for j in store.jobs_for(s["pk"]):
                opts = "".join(f"<option {'selected' if j['type'] == t else ''}>{t}</option>"
                               for t in ("internship", "new_grad"))
                parts.append(
                    f"<form class=job method=post action='/jobs/{e(j['id'])}'>"
                    f"<input name=company value='{e(j['company'])}'>"
                    f"<input name=title value='{e(j['title'])}'>"
                    f"<input class=wide name=url placeholder='apply URL' value='{e(j['url'])}'>"
                    f"<input name=locations placeholder='locations; separated' value='{e('; '.join(j['locations']))}'>"
                    f"<select name=type>{opts}</select>"
                    f"<div class=btns><span class='s-{j['status']}'>{j['status']}</span>"
                    f"<span class=muted>{j['confidence']:.0%}{' · dup of ' + e(j['match_id']) if j['match_id'] else ''}</span>"
                    f"<button name=status value=published>Approve</button>"
                    f"<button name=status value=rejected>Reject</button>"
                    f"<button name=status value=''>Save</button></div></form>"
                )
            parts.append("</div></section>")
        return "".join(parts)

    @app.post("/jobs/{job_id}")
    def edit_job(job_id: str, company: str = Form(...), title: str = Form(...), url: str = Form(""),
                 locations: str = Form(""), type: str = Form("internship"), status: str = Form("")):
        job = store.job(job_id)
        if not job:
            raise HTTPException(404)
        fields = dict(company=company.strip(), title=title.strip(), url=url.strip(), type=type,
                      locations=[l.strip() for l in locations.split(";") if l.strip()])
        if status in ("published", "rejected"):
            fields["status"] = status
        store.update_job(job_id, **fields)
        if job["status"] == "published" or status == "published":
            republish()
        return RedirectResponse("/", status_code=303)

    @app.post("/stories/{pk}/extract")
    def reextract(pk: str):
        if not store.story(pk):
            raise HTTPException(404)

        def run():
            if poller.extract_story(pk):
                poller.publish([])

        threading.Thread(target=run, daemon=True).start()
        return RedirectResponse("/", status_code=303)

    @app.post("/poll")
    def poll_now():
        poller.wake.set()
        return RedirectResponse("/", status_code=303)

    @app.post("/publish")
    def publish_now():
        republish()
        return RedirectResponse("/", status_code=303)

    @app.get("/media/{name}")
    def media(name: str):
        path = (cfg.media_dir / name).resolve()
        if path.parent != cfg.media_dir.resolve() or not path.exists():
            raise HTTPException(404)
        return FileResponse(path)

    return app
