/** Interface-only theme: never modify photograph pixels or renderer state. */
const button=document.getElementById('hTheme');
function apply(theme){
 document.documentElement.dataset.theme=theme;
 const dark=theme==='dark';button?.setAttribute('aria-pressed',String(dark));
 if(button){button.title=button.ariaLabel=dark?'Passer au mode clair':'Passer au mode sombre';button.querySelector('.lbl').textContent=dark?'Clair':'Sombre';}
}
apply(document.documentElement.dataset.theme||'light');
button?.addEventListener('click',()=>{const theme=document.documentElement.dataset.theme==='dark'?'light':'dark';apply(theme);try{localStorage.setItem('pp-interface-theme',theme);}catch{}});
