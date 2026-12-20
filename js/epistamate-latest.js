/* Read a narrow registry projection from Epistamate, retaining the static fallback on failure. */
(() => {
  const slots = [...document.querySelectorAll('[data-epistamate-latest]')];
  if (!slots.length) return;
  const preview = document.querySelector('meta[name="epistamate-preview-feed"]')?.content;
  const endpoint = preview || 'https://epistamate.com/insights/research/latest.json';
  const limit = 3;
  const label = (r) => new Intl.DateTimeFormat('en-GB', {month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(r.month+'-01T00:00:00Z')) + (r.pending ? ' · release pending' : '');
  const link = (r) => {
    const a = document.createElement('a');
    a.href = preview && r.preview_url ? r.preview_url : r.url;
    a.textContent = r.title;
    return a;
  };
  const valid = r => typeof r.title==='string' && r.title.length>0 && r.title.length<300 && /^https:\/\/epistamate\.com\/insights\/research\/[a-z0-9-]+\/$/.test(r.url) && /^\d{4}-(0[1-9]|1[0-2])$/.test(r.month) && (preview || (!r.pending && /^\d{4}-\d{2}-\d{2}$/.test(r.date)));
  fetch(endpoint,{credentials:'omit',cache:'no-cache',signal:AbortSignal.timeout(4500)})
    .then(r=>{if(!r.ok)throw Error('Feed unavailable');return r.json()})
    .then(data=>{
      if(data.schema_version!==1 || !Array.isArray(data.reports))throw Error('Unsupported feed');
      const rows=data.reports.filter(valid).slice(0,limit);
      if(rows.length!==limit || new Set(rows.map(r=>r.url)).size!==limit)throw Error('Incomplete feed');
      for(const slot of slots){
        const fragment=document.createDocumentFragment();
        for(const r of rows){
          const a=link(r), home=slot.dataset.epistamateLatest==='home';
          if(home){
            a.className='home-insights-latest-item';const span=document.createElement('span'),strong=document.createElement('strong');
            span.textContent=label(r);strong.textContent=r.title;a.replaceChildren(span,strong);fragment.append(a);
          }else{
            const article=document.createElement('article'),h=document.createElement('h3'),p=document.createElement('p');
            article.className='research-index-item';h.append(a);p.textContent=label(r)+' · Epistamate Research';article.append(h,p);fragment.append(article);
          }
        }
        slot.replaceChildren(fragment);
      }
    }).catch(()=>{/* Static, known-published research links remain available. */});
})();