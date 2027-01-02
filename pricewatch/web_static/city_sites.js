document.querySelectorAll("form[data-city-filter]").forEach(form => {
  const city = form.querySelector("select[name=city]");
  const sites = form.querySelectorAll("select[data-sites]");
  if (!city) return;
  function filter() {
    sites.forEach(select => {
      for (const option of select.options) {
        const available = !option.dataset.city || option.dataset.city === city.value;
        option.hidden = !available; option.disabled = !available;
      }
      if (select.selectedOptions[0]?.disabled) select.value = "";
    });
  }
  city.addEventListener("change", filter);
  sites.forEach(select => select.addEventListener("change", () => {
    if (select.value === "__other__") {
      select.value = "";
      const link = form.querySelector("[data-other-link]");
      if (link) window.location.assign(link.href + "?city=" + encodeURIComponent(city.value));
    }
  }));
  if (!city.value) {
    for (const select of sites) {
      const current = select.selectedOptions[0]?.dataset.city;
      if (current) { city.value = current; break; }
    }
  }
  filter();
});
