/* SHL en SHLW animaties: hulpfuncties bij shl-animaties.css (optioneel, geen afhankelijkheden) */
window.SHLAnim={
  /* speelt een element opnieuw af: klasse weg, reflow, klasse terug */
  replay:function(el,cls){
    var c=cls||[].find.call(el.classList,function(x){return /^shl-/.test(x)});
    el.classList.remove(c);void el.offsetWidth;el.classList.add(c);
  },
  /* uitslagen: nummert de rijen (--i) en telt ze (--n), en speelt alles opnieuw af.
     Elke rij is een .shl-row; daarin .shl-row-in, .shl-row-icon, .shl-score en .shl-wipe. */
  results:function(list){
    var rows=list.querySelectorAll('.shl-row');
    list.style.setProperty('--n',rows.length);
    rows.forEach(function(r,i){r.style.setProperty('--i',i)});
    var els=list.querySelectorAll('.shl-row-in,.shl-row-icon,.shl-score,.shl-wipe');
    els.forEach(function(e){e.style.animation='none'});void list.offsetWidth;
    els.forEach(function(e){e.style.animation=''});
  },
  /* de duur van de hele uitslagen-animatie in ms voor n rijen (zoals de app hem rekent) */
  resultsMs:function(n){return Math.max(15000,(n-1)*150+300+500+(n-1)*500+Math.max(550,580))},
  /* het icoon klopt elke keer dat je dit aanroept, bijvoorbeeld bij een doelpunt */
  beat:function(el){el.classList.remove('shl-beat');void el.offsetWidth;el.classList.add('shl-beat')}
};
