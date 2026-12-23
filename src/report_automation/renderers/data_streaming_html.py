"""Self-contained HTML rendering of a DataStreamingReport (DICK'S Sporting Goods palette).

Tables use inline styles so the copied content pastes into email with the same look.
Action/Impact/Next-step cells are editable; entries persist in the browser (localStorage) per report day.
"""

from html import escape
import json

from report_automation.draft_server import PORT as DRAFT_PORT
from report_automation.paths import OUTPUT_DIR
from report_automation.reports.data_streaming import DataStreamingReport

GREEN = "#006554"
DARK = "#1a1a1a"
LIGHT = "#e8f3ef"
RED = "#ffc7ce"
YELLOW = "#ffeb9c"
BORDER = "#9aa5a0"

TABLE = f"border-collapse:collapse;width:100%;font-family:Calibri,Arial,sans-serif;font-size:13px;color:{DARK};"
TH = f"background:{GREEN};color:#ffffff;border:1px solid {BORDER};padding:6px 8px;text-align:center;font-weight:bold;"
H2 = f"font-family:Calibri,Arial,sans-serif;color:{GREEN};font-size:16px;margin:22px 0 6px;border-bottom:2px solid {GREEN};padding-bottom:3px;"


def _td(content, *, align="left", bg=None, bold=False, extra=""):
    style = f"border:1px solid {BORDER};padding:6px 8px;text-align:{align};vertical-align:top;"
    if bg:
        style += f"background:{bg};"
    if bold:
        style += "font-weight:bold;"
    return f'<td style="{style}{extra}">{content}</td>'


def _edit(key, text=""):
    return _td(escape(text), extra="min-width:150px;").replace("<td ", f'<td class="edit" data-key="{key}" ', 1)


def _table(headers, rows):
    head = "".join(f'<th style="{TH}">{escape(h)}</th>' for h in headers)
    return f'<table style="{TABLE}"><tr>{head}</tr>{"".join(rows)}</table>'


def _count(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.2f}K"
    return str(int(n))


def _alerts(report):
    if not report.alerts:
        return f'<p style="font-family:Calibri,Arial,sans-serif;font-size:13px;margin:6px 0;">No alerts fired.</p>'
    rows = [
        "<tr>" + _td(i, align="center") + _td(escape(a.alert_name)) + _td(escape(a.application), bold=True)
        + _td(a.count, align="center") + _edit(f"alert-{i}-action", a.action_taken) + _edit(f"alert-{i}-next", a.next_steps) + "</tr>"
        for i, a in enumerate(report.alerts, 1)
    ]
    return _table(["S.No", "Alert Name", "Application", "# of Alerts fired", "Action Taken", "Next Steps"], rows)


def _errors(report):
    if not report.top_errors:
        return f'<p style="font-family:Calibri,Arial,sans-serif;font-size:13px;margin:6px 0;">No ERROR logs in the window.</p>'
    rows = [
        "<tr>" + _td(i, align="center") + _td(escape(e.description)) + _td(escape(e.application), bold=True)
        + _td(e.occurrences, align="center") + _edit(f"error-{i}-impact", e.impact) + _edit(f"error-{i}-action", e.action_taken) + "</tr>"
        for i, e in enumerate(report.top_errors, 1)
    ]
    return _table(["S.No", "Error Description", "Application", "Occurrences", "Impact", "Action Taken / Resolution"], rows)


def _metrics(report):
    rows = []
    for n, m in enumerate(report.metrics):
        band = LIGHT if n % 2 == 0 else "#ffffff"
        hot = lambda v: RED if (v or 0) > report.threshold else band  # noqa: E731
        lag = f"{_count(m.max_lag)}({m.max_lag_time})" if m.max_lag else "0"
        rows.append(
            "<tr>"
            + _td(escape(m.application), bold=True, bg=band)
            + _td(m.restarts, align="center", bg=YELLOW if m.restarts else band)
            + _td(lag, align="center", bg=band)
            + _td(m.dlq_events, align="center", bg=YELLOW if m.dlq_events else band)
            + _td(f"{m.avg_cpu:.2f}%" if m.avg_cpu else "0", align="center", bg=hot(m.avg_cpu))
            + _td(f"{m.avg_memory:.2f}%" if m.avg_memory else "0", align="center", bg=hot(m.avg_memory))
            + _td(m.errors, align="center", bg=YELLOW if m.errors else band)
            + "</tr>"
        )
    return _table(
        ["Application", "Pod restarts", "Max Lag observed at a specific time", "DLQ events", "Avg CPU%", "Avg Memory%", "Error counts"],
        rows,
    )


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
 body{{margin:0;background:#f3f5f4;font-family:Calibri,Arial,sans-serif;}}
 header{{background:#006554;color:#fff;padding:14px 28px;display:flex;align-items:center;justify-content:space-between;border-bottom:5px solid #1a1a1a;}}
 header h1{{margin:0;font-size:20px;letter-spacing:.5px;}}
 button{{background:#fff;color:#006554;border:2px solid #fff;font-weight:bold;padding:8px 18px;border-radius:4px;cursor:pointer;font-size:14px;}}
 button:hover{{background:#1a1a1a;color:#fff;border-color:#1a1a1a;}}
 main{{max-width:1150px;margin:22px auto;background:#fff;padding:22px 30px;box-shadow:0 1px 6px rgba(0,0,0,.15);}}
 td.edit{{background:#fffdf0;outline:none;}}
 td.edit:focus{{background:#fff7c2;box-shadow:inset 0 0 0 2px #006554;}}
 td.edit:empty::before{{content:"click to type";color:#aaa;font-style:italic;}}
 button:disabled{{opacity:.6;cursor:not-allowed;background:#fff;color:#006554;border-color:#fff;}}
 .loader{{position:fixed;left:0;right:0;height:5px;background:#cfe3de;overflow:hidden;display:none;z-index:10;}}
 .loader.on{{display:block;}}
 .loader::after{{content:"";position:absolute;top:0;bottom:0;width:35%;background:#006554;animation:slide 1s infinite ease-in-out;}}
 @keyframes slide{{0%{{left:-35%;}}100%{{left:100%;}}}}
 #loader-top{{top:0;}} #loader-bottom{{bottom:0;}}
 #toast{{position:fixed;bottom:24px;right:24px;background:#1a1a1a;color:#fff;padding:10px 18px;border-radius:4px;opacity:0;transition:opacity .3s;}}
</style></head><body>
<div class="loader" id="loader-top"></div><div class="loader" id="loader-bottom"></div>
<header><h1>&nbsp;|&nbsp; SDDS Data Streaming Health</h1><span><button id="send">Send mail</button> <button id="mail">Email draft</button> <button id="copy">Copy for email</button></span></header>
<main><div id="report">
{body}
</div></main><div id="toast">Copied</div>
<script>
const DAY="{iso}";
document.querySelectorAll("td.edit").forEach(td=>{{
  td.contentEditable="true";
  const k="sdds-"+DAY+"-"+td.dataset.key;
  const saved=localStorage.getItem(k);
  if(saved&&saved.trim())td.innerText=saved;
  td.addEventListener("input",()=>localStorage.setItem(k,td.innerText));
}});
const MAIL={mail_json}, SUBJECT={subject_json};
function reportHtml(){{
  const c=document.getElementById("report").cloneNode(true);
  c.querySelectorAll("td.edit").forEach(td=>{{td.removeAttribute("contenteditable");td.removeAttribute("class");td.removeAttribute("data-key");}});
  return '<div style="font-family:Calibri,Arial,sans-serif;">'+c.innerHTML+'</div>';
}}
// Downloads an unsent .eml; Outlook opens it as a draft with recipients, subject and the formatted report (incl. typed notes).
function setSending(on){{
  const b=document.getElementById("send");
  b.disabled=on;
  b.textContent=on?"Sending...":"Send mail";
  document.querySelectorAll(".loader").forEach(l=>l.classList.toggle("on",on));
}}
document.getElementById("send").onclick=async()=>{{
  if(!confirm("Send this report to "+MAIL.to.join(", ")+(MAIL.cc.length?" (cc "+MAIL.cc.join(", ")+")":"")+"?"))return;
  setSending(true);
  try{{
    const r=await fetch("http://127.0.0.1:{port}/send",{{method:"POST",body:JSON.stringify({{html:reportHtml()}})}});
    toast(r.ok?"Mail sent":"Send failed: "+await r.text());
  }}catch(e){{toast("Sending needs the report window (terminal) to be running");}}
  finally{{setSending(false);}}
}};
document.getElementById("mail").onclick=async()=>{{
  try{{
    const r=await fetch("http://127.0.0.1:{port}/draft",{{method:"POST",body:JSON.stringify({{html:reportHtml()}})}});
    if(r.ok){{toast("Draft opened in your mail app");return;}}
  }}catch(e){{}}
  const b64=btoa(unescape(encodeURIComponent(reportHtml()))).replace(/(.{{76}})/g,"$1\\r\\n");
  const headers=["X-Unsent: 1",MAIL.from?"From: "+MAIL.from:"","To: "+MAIL.to,MAIL.cc.length?"Cc: "+MAIL.cc:"","Subject: "+SUBJECT,
    "MIME-Version: 1.0","Content-Type: text/html; charset=utf-8","Content-Transfer-Encoding: base64"].filter(l=>l);
  const eml=headers.join("\\r\\n")+"\\r\\n\\r\\n"+b64;
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([eml],{{type:"message/rfc822"}}));
  a.download="data_streaming_report_{{iso}}.eml".replace("{{iso}}",DAY);a.click();
  toast("Draft downloaded - open it to send from Outlook");
}};
function toast(t){{const e=document.getElementById("toast");e.textContent=t;e.style.opacity=1;setTimeout(()=>e.style.opacity=0,1800);}}
document.getElementById("copy").onclick=async()=>{{
  const html=reportHtml();
  try{{
    await navigator.clipboard.write([new ClipboardItem({{
      "text/html":new Blob([html],{{type:"text/html"}}),
      "text/plain":new Blob([document.getElementById("report").innerText],{{type:"text/plain"}})}})]);
  }}catch(e){{
    const holder=document.createElement("div");holder.innerHTML=html;holder.style.position="fixed";holder.style.left="-9999px";
    document.body.appendChild(holder);const r=document.createRange();r.selectNodeContents(holder);
    const s=getSelection();s.removeAllRanges();s.addRange(r);document.execCommand("copy");s.removeAllRanges();holder.remove();
  }}
  toast("Copied - paste into your email");
}};
</script></body></html>
"""


BODY = """<p style="font-family:Calibri,Arial,sans-serif;font-size:14px;margin:0 0 4px;">Hi Team,</p>
<p style="font-family:Calibri,Arial,sans-serif;font-size:14px;margin:0 0 8px;">Please find the <b>SDDS Application Health Metrics for {day}</b>
 <span style="color:#666;">({window})</span></p>
<h2 style="{h2}">Alert Details</h2>{alerts}
<h2 style="{h2}">Top Error Details</h2>{errors}
<h2 style="{h2}">Metrics for {day}</h2>{metrics}
{warnings}"""


def render_body(report: DataStreamingReport):
    """The report content with inline styles only; used for the page, the clipboard and email."""
    day = f"{report.report_day:%B} {report.report_day.day}, {report.report_day.year}"
    window = f"{report.window_start:%m/%d %H:%M} to {report.window_end:%m/%d %H:%M} {report.window_start:%Z}"
    warnings = ""
    if report.warnings:
        items = "".join(f"<li>{escape(w)}</li>" for w in report.warnings)
        warnings = f'<div style="font-family:Calibri,Arial,sans-serif;font-size:12px;color:#9c0006;margin-top:16px;">Warnings:<ul>{items}</ul></div>'
    return BODY.format(day=day, window=window, h2=H2, alerts=_alerts(report), errors=_errors(report),
                       metrics=_metrics(report), warnings=warnings)


def render(report: DataStreamingReport, mail=None):
    mail = mail or {}
    return PAGE.format(
        title=f"Data Streaming Report - {report.report_day}", body=render_body(report), iso=report.report_day.isoformat(),
        mail_json=json.dumps({k: mail.get(k, "") for k in ("from", "to", "cc")}),
        subject_json=json.dumps(mail_subject(report, mail)), port=DRAFT_PORT,
    )


def mail_subject(report, mail):
    template = (mail or {}).get("subject") or "Data Streaming Health metrics - {date}"
    return template.format(date=f"{report.report_day:%m/%d}", long_date=f"{report.report_day:%B} {report.report_day.day}")


def save(report: DataStreamingReport, mail=None):
    """Writes output/data_streaming_report_<YYYY-MM-DD>.html; the same day overwrites its file."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / f"data_streaming_report_{report.report_day.isoformat()}.html"
    path.write_text(render(report, mail), "utf-8")
    return path
