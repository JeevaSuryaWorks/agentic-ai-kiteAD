"""Local-only trace viewer that never preloads or serves arbitrary files."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent Trace Viewer</title>
<style>
body{font:16px system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#222}
section,article{border:1px solid #ddd;border-radius:8px;padding:1rem;margin:1rem 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f7f8;padding:.8rem}
.error{color:#a00} img{max-width:100%;height:auto}
</style>
<h1>Agent Trace Viewer</h1>
<p>Select a real schema-v1 trace JSON file. The file is read in your browser and is not uploaded.</p>
<input id="file" type="file" accept="application/json,.json"><main id="trace"></main>
<script>
const input=document.querySelector('#file'), main=document.querySelector('#trace');
function node(tag,text){const el=document.createElement(tag);el.textContent=text;return el}
input.addEventListener('change',async()=>{main.replaceChildren();const file=input.files?.[0];if(!file)return;
 if(file.size>10485760){main.append(node('p','Trace exceeds 10 MiB.'));return}
 try{const data=JSON.parse(await file.text());if(data.schema_version!==1||!Array.isArray(data.steps))throw Error('Unsupported or invalid schema-v1 trace');
 const head=document.createElement('section');head.append(node('h2',data.title),node('p',`Scenario: ${data.scenario_id} · ${data.verified?'Verified':'Unverified'}`));main.append(head);
 const plan=document.createElement('section');plan.append(node('h3','Plan'),node('pre',typeof data.plan==='string'?data.plan:JSON.stringify(data.plan,null,2)));main.append(plan);
 data.steps.forEach((step,i)=>{const card=document.createElement('article');card.append(node('h3',`${i+1}. ${typeof step.action==='string'?step.action:JSON.stringify(step.action)}`),node('p',`Expected: ${step.expected_result}`),node('p',`Actual: ${step.actual_result}`));
 if(step.assertion)card.append(node('p',`Assertion: ${step.assertion}`));if(step.dom_snapshot)card.append(node('pre',step.dom_snapshot));
 if(step.screenshot_reference){if(step.screenshot_reference.startsWith('data:image/')){const img=document.createElement('img');img.src=step.screenshot_reference;img.alt='Trace screenshot';card.append(img)}else card.append(node('p',`Screenshot reference: ${step.screenshot_reference}`))}
 main.append(card)});
 const errors=document.createElement('section');errors.append(node('h3','Errors'),node('pre',JSON.stringify(data.errors??[],null,2)));main.append(errors);
 const output=document.createElement('section');output.append(node('h3','Final output'),node('pre',JSON.stringify(data.final_output,null,2)));main.append(output)
 }catch(error){main.append(node('p',String(error)))}
});
</script></html>"""


class _ViewerHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in {"/src/reporting/viewer/", "/health"}:
            self.send_error(404)
            return
        body = b"ok\n" if self.path == "/health" else _HTML.encode("utf-8")
        content_type = "text/plain; charset=utf-8" if self.path == "/health" else "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def serve_viewer(host: str = "127.0.0.1", port: int = 8000) -> None:
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("The trace viewer may only bind to loopback.")
    server = ThreadingHTTPServer((host, port), _ViewerHandler)
    print(f"Trace viewer listening on http://{host}:{port}/src/reporting/viewer/")
    try:
        server.serve_forever()
    finally:
        server.server_close()
