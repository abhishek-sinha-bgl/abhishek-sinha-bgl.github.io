#!/usr/bin/env python3
"""Read-only verification of personal-site draft; original content stays on its canonical host."""
import json, re, hashlib, os, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from pathlib import Path
from html.parser import HTMLParser
from playwright.sync_api import sync_playwright
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from threading import Thread
from functools import partial

ROOT=Path(__file__).resolve().parents[1]
SITE="https://abhishek-sinha-bgl.github.io"
EPI="https://epistamate.com"
AUTHOR=SITE+"/about.html#person"
SYNDICATED="articles/enterprise-ai-strategy-evidence-decisions.html"
EXPECTED_EPI=EPI+"/insights/articles/enterprise-ai-strategy-evidence-decisions.html"
QA=ROOT/"qa"; QA.mkdir(exist_ok=True)
OUT=QA/"screenshots"; OUT.mkdir(exist_ok=True)
failures=[]; observations=[]; external=set(); local_count=0
class HTML(HTMLParser):
 def __init__(self,p,source=None):
  super().__init__(convert_charrefs=True);self.ids=set();self.links=[];self.canon=[];self.jsonld=[];self.in_json=False;self.buf="";self.feed(p.read_text(encoding="utf-8") if source is None else source)
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if a.get("id"): self.ids.add(a["id"])
  if a.get("name") and tag=="a": self.ids.add(a["name"])
  for k in ("href","src"):
   if a.get(k):self.links.append((tag,k,a[k]))
  if tag=="link" and a.get("rel")=="canonical":self.canon.append(a.get("href",""))
  if tag=="script" and a.get("type")=="application/ld+json":self.in_json=True;self.buf=""
 def handle_endtag(self,tag):
  if tag=="script" and self.in_json:
   try:self.jsonld.append(json.loads(self.buf))
   except Exception as e:failures.append({"invalid_jsonld":str(e)})
   self.in_json=False
 def handle_data(self,data):
  if self.in_json:self.buf+=data
pages={str(p.relative_to(ROOT)):HTML(p) for p in list(ROOT.glob("*.html"))+list((ROOT/"articles").glob("*.html")) if not p.name.startswith("google")}
for name,d in pages.items():
 p=ROOT/name
 expected=EXPECTED_EPI if name==SYNDICATED else SITE+("/" if name=="index.html" else "/"+name)
 if d.canon!=[expected]:failures.append({"canonical":name,"actual":d.canon,"expected":expected})
 if name.startswith("articles/"):
  for j in d.jsonld:
   a=j.get("author",{})
   if isinstance(a,dict) and a.get("name")=="Abhishek Sinha" and a.get("@id")!=AUTHOR:failures.append({"author_identity":name})
 if "https://epistamate.com/blog" in p.read_text():failures.append({"legacy_reference":name})
 if not any(v.endswith("research.html") for tag,k,v in d.links if tag=="a" and k=="href"):failures.append({"research_navigation":name})
 for tag,k,v in d.links:
  if v.startswith(("mailto:","tel:","javascript:","data:")):continue
  q=urllib.parse.urlsplit(v)
  if q.netloc and q.netloc!="abhishek-sinha-bgl.github.io":
   if q.netloc=="epistamate.com" and tag in ("a","link"):external.add(v.split("#")[0])
   continue
  if q.scheme and q.netloc!="abhishek-sinha-bgl.github.io":continue
  rel=urllib.parse.unquote(q.path)
  if rel:
   target=(ROOT/rel.lstrip("/")) if rel.startswith("/") or q.netloc else p.parent/rel
  else:target=p
  target=target.resolve()
  if target.is_dir():target/= "index.html"
  if not target.is_file():failures.append({"missing_local":name,"link":v});continue
  local_count+=1
  if q.fragment and target.suffix.lower()==".html":
   key=str(target.relative_to(ROOT))
   if key in pages and urllib.parse.unquote(q.fragment) not in pages[key].ids:failures.append({"missing_fragment":name,"link":v})
# Exact publication identity and author-page vs full-publication separation.
research=pages["research.html"]; home=pages["index.html"]; about=pages["about.html"]
pubs=["reimagining-job-roles-and-families","governed-research-state","dcbr-engine","regwatch"]
expected_pubs={EPI+"/insights/research/"+x+"/" for x in pubs}
research_hrefs={v for t,k,v in research.links if t=="a" and k=="href"}
if not expected_pubs.issubset(research_hrefs):failures.append({"research_links_missing":sorted(expected_pubs-research_hrefs)})
if any(v.endswith(".pdf") for v in research_hrefs):failures.append({"direct_pdf_on_research_index":True})
if not any(v=="images/job-family-report-cover.jpg" for t,k,v in home.links if k=="src"):failures.append({"home_feature_missing":True})
if "research" not in about.ids:failures.append({"legacy_about_anchor_missing":True})
cover=(ROOT/"images/job-family-report-cover.jpg").read_bytes()
if hashlib.sha256(cover).hexdigest()!="3ec135b63b31f142666c907e76eff99d0f0822d3ef410ad76731529df6a0c813":failures.append({"cover_identity_mismatch":True})
locs=[x.text for x in ET.parse(ROOT/"sitemap.xml").iter() if x.tag.endswith("}loc")]
txt=(ROOT/"sitemap.txt").read_text().splitlines()
if txt!=locs or len(set(locs))!=len(locs):failures.append({"sitemap_parity":False})
if SITE+"/research.html" not in locs or SITE+"/"+SYNDICATED in locs:failures.append({"sitemap_canonical_ownership":False})
for url in locs:
 path=urllib.parse.urlsplit(url).path.lstrip("/") or "index.html"
 if path not in pages or pages[path].canon!=[url]:failures.append({"sitemap_target":url})
# Only the changed cross-site publication destinations are checked over the network, not every source citation.
external_results=[]
for url in sorted(external|{EPI+"/insights/",EPI+"/insights/research/"}):
 try:
  req=urllib.request.Request(url,headers={"User-Agent":"Personal website release verification/1.0"})
  with urllib.request.urlopen(req,timeout=20) as rr:
   result={"url":url,"status":rr.status,"final":rr.geturl()}
   if rr.status!=200 or "/blog/" in urllib.parse.urlsplit(rr.geturl()).path:failures.append({"external":result})
 except Exception as e:result={"url":url,"error":str(e)};failures.append({"external":result})
 external_results.append(result)
# Actual Chromium, local server of this exact checked-out draft. Never deploy preview publicly.
class Quiet(SimpleHTTPRequestHandler):
 def log_message(self,*a):pass
server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(ROOT)))
Thread(target=server.serve_forever,daemon=True).start()
origin=os.environ.get("PERSONAL_SITE_ORIGIN","http://127.0.0.1:"+str(server.server_port)).rstrip("/")
public=origin==SITE
hosted_results=[]
def public_get(path):
 req=urllib.request.Request(origin+path,headers={"User-Agent":"Personal website release verification/1.0","Cache-Control":"no-cache"})
 with urllib.request.urlopen(req,timeout=20) as rr:
  if rr.status!=200 or urllib.parse.urlsplit(rr.geturl()).netloc!=urllib.parse.urlsplit(origin).netloc:raise RuntimeError("Unexpected response: "+str(rr.status)+" "+rr.geturl())
  return rr.read()
if public:
 # Ensure GitHub Pages serves the merged revision, not a cached previous version.
 ready=False
 for attempt in range(24):
  try:
   if all(public_get("/"+p)==(ROOT/p).read_bytes() for p in ("research.html","index.html","css/style.css")):ready=True;break
  except Exception:pass
  if attempt<23:time.sleep(10)
 if not ready:raise RuntimeError("Merged personal website content not yet served; no cleanup permitted")
 for name,d in pages.items():
  path="/" if name=="index.html" else "/"+name
  try:
   body=public_get(path)
   actual=HTML(ROOT/name,body.decode("utf-8"))
   ok=actual.canon==d.canon and actual.links==d.links and actual.jsonld==d.jsonld and actual.ids==d.ids
   row={"path":path,"status":200,"canonical":actual.canon,"matches_release":ok}
  except Exception as e:row={"path":path,"error":str(e),"matches_release":False}
  hosted_results.append(row)
  if not row["matches_release"]:failures.append({"hosted_page":row})
 for p in ("sitemap.xml","sitemap.txt","robots.txt","images/job-family-report-cover.jpg"):
  try:ok=public_get("/"+p)==(ROOT/p).read_bytes()
  except Exception:ok=False
  hosted_results.append({"path":"/"+p,"matches_release":ok})
  if not ok:failures.append({"hosted_asset":p})

review=["index.html","about.html","articles.html","research.html","articles/ai-enterprise-organisational-design.html","articles/when-ai-changes-world-around-enterprise.html","articles/unfinished-ai-enterprise.html","articles/ai-assurance-halo-validation-passed.html",SYNDICATED]
renders=[]; navigation=[]; contrast=[]; panel=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(headless=True)
 for device,w,h in [("desktop",1440,1000),("mobile",390,844)]:
  ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1)
  for name in review:
   page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
   try:
    resp=page.goto(origin+"/"+name,wait_until="domcontentloaded",timeout=30000)
    page.evaluate("Promise.race([document.fonts.ready,new Promise(r=>setTimeout(r,3500))])")
    page.evaluate("Promise.race([Promise.all([...document.images].map(i=>{i.loading='eager';return i.decode().catch(()=>{})})),new Promise(r=>setTimeout(r,5000))])")
    data=page.evaluate("""()=>({width:document.documentElement.scrollWidth,viewport:innerWidth,images:[...document.images].filter(i=>!i.complete||!i.naturalWidth).map(i=>i.getAttribute('src')),h1:document.querySelector('h1')?.textContent?.trim()})""")
    row={"name":name,"device":device,"status":resp.status,"metrics":data,"page_errors":errors}
    renders.append(row)
    if resp.status!=200 or data["width"]>w+2 or data["images"] or errors:failures.append(row)
    # Computed-color check for actual dark-surface small text. Conservative
    # compositing includes the strongest navy hero glow and the panel background.
    checks=page.evaluate("""()=>{const rgb=s=>s.match(/[\\d.]+/g).map(Number), blend=(fg,bg,a)=>fg.slice(0,3).map((v,i)=>v*a+bg[i]*(1-a)),lum=c=>c.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
      const selectors=['.hero-eyebrow','.hero-inner>p:not(.hero-eyebrow)','.page-hero p','.page-hero .section-kicker','.home-insights-latest-top h2','.home-insights-latest-top>a','.home-insights-latest-item span','.home-insights-latest-item strong','.footer-sub','.footer-nav a','.footer-copy'];
      return selectors.flatMap(sel=>[...document.querySelectorAll(sel)].filter(el=>el.getClientRects().length).map(el=>{let s=getComputedStyle(el),fg=rgb(s.color),bg=[15,34,64];if(el.closest('.hero'))bg=blend([26,107,138],bg,.18);if(el.closest('.home-insights-latest'))bg=blend([255,255,255],bg,.06);let opacity=Number(s.opacity)*(fg[3]??1);fg=blend(fg,bg,opacity);const a=lum(fg),b=lum(bg);return {selector:sel,text:el.textContent.trim().slice(0,70),ratio:Math.round((Math.max(a,b)+.05)/(Math.min(a,b)+.05)*100)/100}}))}""")
    for ck in checks:
     contrast.append({"name":name,"device":device,**ck})
     if ck["ratio"]<4.5:failures.append({"contrast":ck,"name":name,"device":device})
    if name=="index.html":
     metrics=page.evaluate("""()=>{const p=document.querySelector('.home-insights-latest');return {height:Math.round(p.getBoundingClientRect().height),links:[...p.querySelectorAll('.home-insights-latest-item')].map(a=>({title:a.querySelector('strong').textContent,href:a.href,height:a.getBoundingClientRect().height})),explore:!!p.querySelector('.home-insights-latest-top>a')}}""")
     panel.append({"device":device,**metrics})
     if len(metrics["links"])!=3 or not metrics["explore"] or (device=="mobile" and (metrics["height"]>330 or any(x["height"]<44 for x in metrics["links"]))):failures.append({"homepage_panel":metrics,"device":device})
    fname=name.replace("/","-").replace(".html","")
    page.screenshot(path=str(OUT/(fname+"-"+device+".png")),full_page=name in review[:4],animations="disabled",timeout=30000)
    if name in ("index.html","about.html","articles.html"):
     if device=="mobile":
      toggle=page.locator(".nav-toggle")
      if toggle.count() and toggle.is_visible():toggle.click()
     nav=page.locator('.nav-links a[href="research.html"]').first
     if nav.count()==0:failures.append({"browser_research_nav_missing":name})
     else:
      nav.click();ok=urllib.parse.urlsplit(page.url).path=="/research.html"
      navigation.append({"from":name,"device":device,"to":page.url,"ok":ok})
      if not ok:failures.append({"browser_nav":name,"device":device})
    if name=="research.html":
     found=page.locator('main a[href^="'+EPI+'/insights/research/"]').evaluate_all("(a)=>[...new Set(a.map(x=>x.href))]")
     if not expected_pubs.issubset(set(found)):failures.append({"browser_publication_links":found})
   except Exception as e:failures.append({"page":name,"device":device,"error":str(e)})
   finally:page.close()
  ctx.close()
 browser.close()
server.shutdown()
result={"html_pages":len(pages),"local_link_checks":local_count,"canonical_sitemap_entries":len(locs),"cross_site_checks":external_results,"renders":renders,"navigation":navigation,"failures":failures,"observations":observations,"origin":origin,"hosted_checks":hosted_results,"contrast":contrast,"homepage_panel":panel}
(QA/"results.json").write_text(json.dumps(result,indent=2))
print(json.dumps({"html_pages":len(pages),"local_link_checks":local_count,"canonical_sitemap_entries":len(locs),"cross_site_checks":external_results,"renders":len(renders),"navigation":navigation,"hosted_checks":hosted_results,"contrast_checks":len(contrast),"minimum_contrast":min((x["ratio"] for x in contrast),default=None),"homepage_panel":panel,"failures":failures},indent=2))
raise SystemExit(bool(failures))
