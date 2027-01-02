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
  return "Salone Price Watch — Bo & Freetown | Observation date: "+copy.dataset.date+"\n"+url.href;
};
copy.addEventListener("click",async()=>{
  try{await navigator.clipboard.writeText(report());document.getElementById("share-status").textContent="Report link copied.";}
  catch{document.getElementById("share-status").textContent="Copy the page address from your browser to share.";}
});
share.addEventListener("click",()=>window.open("https://wa.me/?text="+encodeURIComponent(report()),"_blank","noopener,noreferrer"));



const weeklyCopy=document.getElementById("weekly-copy");
if(weeklyCopy){
  const weeklyLink=()=>{
    const url=new URL(location.pathname,location.origin);
    url.searchParams.set("week",document.getElementById("weekly-week").selectedOptions[0].value);
    url.hash="weekly-compare";
    return url.href;
  };
  const weeklyText=()=>{
    const selected=document.getElementById("weekly-week").selectedOptions[0].textContent.trim();
    const parts=["SALONE PRICE WATCH — BO vs FREETOWN","Week: "+selected,"Prices in New Leones (NLe). — means no quote."];
    const fieldHeading=document.querySelector(".weekly-report-heading p");
    if(fieldHeading && document.querySelector("[data-weekly-fuel]")) parts.push(fieldHeading.textContent.trim());
    for(const table of document.querySelectorAll("#weekly-compare table")){
      parts.push("\n"+table.getAttribute("aria-label"));
      for(const row of table.querySelectorAll(".weekly-share-row")){
        const cells=Array.from(row.cells).map(cell=>cell.innerText.trim().replace(/\n+/g," · "));
        parts.push(cells[0]+" | Bo: "+cells[1]+" | Freetown: "+cells[2]+" | "+cells[3]);
      }
    }
    parts.push("Compare like-for-like packages only. Field quotes and independently approved prices are separate.",weeklyLink());
    return parts.join("\n");
  };
  weeklyCopy.addEventListener("click",async()=>{
    try{await navigator.clipboard.writeText(weeklyText());document.getElementById("weekly-share-status").textContent="Weekly report copied.";}
    catch{document.getElementById("weekly-share-status").textContent="Clipboard unavailable. Use the WhatsApp or Facebook share button.";}
  });
  document.getElementById("weekly-whatsapp").addEventListener("click",()=>window.open("https://wa.me/?text="+encodeURIComponent(weeklyText()),"_blank","noopener,noreferrer"));
  document.getElementById("weekly-facebook").addEventListener("click",()=>window.open("https://www.facebook.com/sharer/sharer.php?u="+encodeURIComponent(weeklyLink()),"_blank","noopener,noreferrer"));
}
