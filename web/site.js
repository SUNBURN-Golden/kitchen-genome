(function(){
const root=document.documentElement;
function stored(){try{return localStorage.getItem('kg-theme')}catch(e){return null}}
function apply(theme){
 if(theme==='light'||theme==='dark')root.dataset.theme=theme;
 else delete root.dataset.theme;
 const dark=root.dataset.theme?root.dataset.theme==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
 document.querySelectorAll('[data-theme-toggle]').forEach(btn=>{
  btn.setAttribute('aria-pressed',dark?'true':'false');
  btn.textContent=dark?'라이트':'다크';
  if(document.documentElement.lang==='en')btn.textContent=dark?'Light':'Dark';
 });
}
apply(stored());
document.addEventListener('click',e=>{
 const btn=e.target.closest('[data-theme-toggle]');
 if(!btn)return;
 const dark=root.dataset.theme?root.dataset.theme==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
 const next=dark?'light':'dark';
 try{localStorage.setItem('kg-theme',next)}catch(err){}
 apply(next);
});
function markDock(){
 const dock=document.querySelector('.dock');
 if(!dock)return;
 const path=location.pathname;
 const hash=location.hash||'';
 dock.querySelectorAll('a').forEach(a=>{
  const href=a.getAttribute('href')||'';
  let on=false;
  if(href==='#/'||href==='/') on=(path==='/'||path==='/index.html')&&(!hash||hash==='#/'||hash.startsWith('#/k/')||hash==='#lineage');
  else if(href==='#/dir'||href==='/directory/') on=hash==='#/dir'||path.startsWith('/directory');
  else if(href==='#/rising'||href==='/#/rising') on=hash==='#/rising';
  else if(href==='#/saved'||href==='/#/saved') on=hash==='#/saved';
  a.classList.toggle('on',on);
  if(on)a.setAttribute('aria-current','page'); else a.removeAttribute('aria-current');
 });
}
markDock();
addEventListener('hashchange',markDock);
})();
