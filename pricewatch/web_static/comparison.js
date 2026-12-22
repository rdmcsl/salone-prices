"use strict";
const search=document.getElementById("product-search");
search.addEventListener("input", ()=>{
  let count=0, term=search.value.trim().toLowerCase();
  for(const row of document.querySelectorAll(".product-row")){
    row.hidden=!row.querySelector("th").textContent.toLowerCase().includes(term);
    if(!row.hidden) count++;
  }
  document.getElementById("search-status").textContent=term?count+" matching products":"";
});
const copy=document.getElementById("copy-report");
const share=document.getElementById("whatsapp-report");
const report=()=>{
  const url=new URL(location.href);
  url.hash="";
  if(copy.dataset.date!=="No verified date") url.searchParams.set("date",copy.dataset.date);
  return "Salone Price Watch — Bo, Freetown & Kenema | Observation date: "+copy.dataset.date+"\n"+url.href;
};
copy.addEventListener("click",async()=>{
  try{await navigator.clipboard.writeText(report());document.getElementById("share-status").textContent="Report link copied.";}
  catch{document.getElementById("share-status").textContent="Copy the page address from your browser to share.";}
});
share.addEventListener("click",()=>window.open("https://wa.me/?text="+encodeURIComponent(report()),"_blank","noopener,noreferrer"));
